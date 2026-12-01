"""Reconcile the Form 4 parser against SEC DERA TSVs on the Golden Set.

Steps:
1. Refresh ``data/golden/dera_rows.json``: verbatim DERA rows (SUBMISSION, REPORTINGOWNER,
   NONDERIV_TRANS, DERIV_TRANS, FOOTNOTES) for every golden accession, read from the TSVs
   extracted from ``data/raw/dera/*.zip``. If the TSVs/zips are absent, the versioned
   extract is used as-is (so tests and audits run offline).
2. Parse every ``data/golden/filings/*.txt`` with ``sgml.py`` + ``form4.py``.
3. Compare field by field. Status per comparison:
     exact       identical after DERA's canonical type parsing (dates DD-MON-YYYY, CIKs)
     normalized  equal only after normalisation (numeric repr, whitespace, html entities,
                 boolean literal, non-canonical RPTOWNER_RELATIONSHIP)
     both_null   absent on both sides
     mismatch    different values
4. Write ``data/golden/golden_manifest.json`` and ``docs/parser_01_audit.md``.

Run:  python -m insider_intel.quality.reconcile_golden
"""

from __future__ import annotations

import html
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb

from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.parsers.footnote_flags import ALL_FLAGS
from insider_intel.parsers.form4 import (
    DerivTransaction,
    Form4Filing,
    NonDerivTransaction,
    normalize_bool,
    parse_submission,
)

log = logging.getLogger("insider_intel.reconcile_golden")

GOLDEN_DIR = PROJECT_ROOT / "data" / "golden"
CASES_PATH = GOLDEN_DIR / "golden_cases.json"
DERA_ROWS_PATH = GOLDEN_DIR / "dera_rows.json"
MANIFEST_PATH = GOLDEN_DIR / "golden_manifest.json"
AUDIT_PATH = PROJECT_ROOT / "docs" / "parser_01_audit.md"
DERA_TSV_DIR = PROJECT_ROOT / "data" / "processed" / "dera"
DERA_ZIP_DIR = PROJECT_ROOT / "data" / "raw" / "dera"
TABLES = ("SUBMISSION", "REPORTINGOWNER", "NONDERIV_TRANS", "DERIV_TRANS", "FOOTNOTES")
SK_COLUMN = {"NONDERIV_TRANS": "NONDERIV_TRANS_SK", "DERIV_TRANS": "DERIV_TRANS_SK"}
REL_FLAGS = ("Director", "Officer", "TenPercentOwner", "Other")

# ----------------------------------------------------------------------------
# Inputs
# ----------------------------------------------------------------------------


def load_cases() -> list[dict[str, Any]]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def golden_text(case: dict[str, Any]) -> str:
    return (PROJECT_ROOT / case["golden_file"]).read_bytes().decode("utf-8", errors="replace")


def parse_case(case: dict[str, Any]) -> Form4Filing:
    return parse_submission(golden_text(case), source=case["source_url"])


def _tsv_dir(quarter: str) -> Path | None:
    d = DERA_TSV_DIR / quarter
    if all((d / f"{t}.tsv").is_file() for t in TABLES):
        return d
    zip_path = DERA_ZIP_DIR / f"{quarter}_form345.zip"
    if zip_path.is_file():
        import zipfile

        d.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            for t in TABLES:
                if not (d / f"{t}.tsv").exists():
                    z.extract(f"{t}.tsv", d)
        return d
    return None


def refresh_dera_extract(cases: list[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    """Return ({accession: {table: [rows]}}, source description)."""
    by_q: dict[str, list[str]] = defaultdict(list)
    for c in cases:
        by_q[c["quarter"]].append(c["accession_number"])
    dirs = {q: _tsv_dir(q) for q in by_q}
    if any(d is None for d in dirs.values()):
        if not DERA_ROWS_PATH.is_file():
            raise FileNotFoundError("no DERA TSVs/zips and no versioned dera_rows.json")
        log.warning("DERA TSVs unavailable; using versioned %s", DERA_ROWS_PATH)
        return json.loads(DERA_ROWS_PATH.read_text(encoding="utf-8")), "versioned extract"
    con = duckdb.connect()
    out: dict[str, Any] = {c["accession_number"]: {t: [] for t in TABLES} for c in cases}
    for q, accs in by_q.items():
        in_list = ",".join(f"'{a}'" for a in accs)
        for t in TABLES:
            p = (dirs[q] / f"{t}.tsv").as_posix()  # type: ignore[union-attr]
            order = (f"try_cast({SK_COLUMN[t]} as bigint)" if t in SK_COLUMN
                     else "ACCESSION_NUMBER")
            cur = con.execute(
                f"select * from read_csv('{p}', delim='\\t', header=true, all_varchar=true, "
                f"quote='', escape='') where ACCESSION_NUMBER in ({in_list}) order by {order}"
            )
            cols = [d[0] for d in cur.description]
            for row in cur.fetchall():
                out[row[0]][t].append(dict(zip(cols, row, strict=True)))
    DERA_ROWS_PATH.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n",
                              encoding="utf-8")
    return out, "DERA TSVs " + ", ".join(sorted(str(d.relative_to(PROJECT_ROOT))
                                                for d in dirs.values() if d))


# ----------------------------------------------------------------------------
# Comparison primitives
# ----------------------------------------------------------------------------


@dataclass
class Comparison:
    accession_number: str
    table: str
    key: str
    field: str
    parser_value: str | None
    dera_value: str | None
    status: str  # exact | normalized | both_null | mismatch
    note: str = ""


def _s(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def dera_unquote(d: str) -> str:
    """DERA wraps some TSV text fields CSV-style: "...""..."" -> ..."..."."""
    if len(d) >= 2 and d[0] == '"' and d[-1] == '"':
        return d[1:-1].replace('""', '"')
    return d


def cmp_str(p: str | None, d: str | None) -> tuple[str, str]:
    if p is None and d is None:
        return "both_null", ""
    if p is None or d is None:
        return "mismatch", ""
    if p == d:
        return "exact", ""
    if _ws(p) == _ws(d):
        return "normalized", "equal after whitespace/html-entity normalisation"
    if _ws(p) == _ws(dera_unquote(d)):
        return "normalized", 'DERA CSV-style quoting ("..." with doubled "") inside a TSV'
    if _ws(p).casefold() == _ws(d).casefold():
        return "normalized", "equal ignoring case"
    return "mismatch", ""


def cmp_dec(p: Decimal | None, d: str | None) -> tuple[str, str]:
    if p is None and d is None:
        return "both_null", ""
    if p is None or d is None:
        return "mismatch", ""
    try:
        dd = Decimal(d)
    except InvalidOperation:
        return "mismatch", "DERA value not numeric"
    if dd != p:
        if p.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) == dd:
            return "dera_rounded", "DERA rounded the XML value to 2 decimals (half-up)"
        return "mismatch", ""
    return ("exact", "") if str(p) == d else ("normalized", "numerically equal, DERA float repr")


def dera_date(d: str | None) -> date | None:
    if d is None:
        return None
    return datetime.strptime(d, "%d-%b-%Y").date()


def cmp_date(p: date | None, d: str | None) -> tuple[str, str]:
    if p is None and d is None:
        return "both_null", ""
    if p is None or d is None:
        return "mismatch", ""
    try:
        dd = dera_date(d)
    except ValueError:
        return "mismatch", "DERA date unparseable"
    return ("exact", "") if dd == p else ("mismatch", "")


def cmp_bool(p: bool | None, d: str | None, p_raw: str | None = None) -> tuple[str, str]:
    dv, unexpected = normalize_bool(d)
    if unexpected:
        return "mismatch", f"unexpected DERA boolean literal {d!r}"
    if p is None and dv is None:
        return "both_null", ""
    if p != dv:
        return "mismatch", ""
    if p_raw is not None and d is not None and p_raw.strip() != d.strip():
        return "normalized", f"XML literal {p_raw!r} vs DERA literal {d!r}"
    return "exact", ""


def dera_relationship_flags(raw: str | None) -> dict[str, bool]:
    """Substring detection (never split on ','): robust to 'DirectorOther' DERA bug."""
    s = raw or ""
    return {f: f in s for f in REL_FLAGS}


def canonical_relationship(flags: dict[str, bool]) -> str:
    return ",".join(f for f in REL_FLAGS if flags[f])


def cmp_relationship(xml_flags: dict[str, bool], d: str | None) -> tuple[str, str]:
    dflags = dera_relationship_flags(d)
    if dflags != xml_flags:
        return "mismatch", f"DERA flags {dflags} vs XML flags {xml_flags}"
    if d == canonical_relationship(xml_flags):
        return "exact", ""
    return "normalized", (f"DERA string {d!r} is non-canonical (expected "
                          f"{canonical_relationship(xml_flags)!r}); flags agree by substring")


def dera_fn_ids(row: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for col, val in row.items():
        if col.endswith("_FN") and val:
            for fid in val.split(","):
                fid = fid.strip()
                if fid and fid not in ids:
                    ids.append(fid)
    return ids


def cmp_fnset(p: list[str], d: list[str]) -> tuple[str, str]:
    if not p and not d:
        return "both_null", ""
    if set(p) == set(d):
        return "exact", ""
    return "mismatch", f"only parser={sorted(set(p) - set(d))} only DERA={sorted(set(d) - set(p))}"


# ----------------------------------------------------------------------------
# Reconciliation
# ----------------------------------------------------------------------------

_NONDERIV_FIELDS: list[tuple[str, str, str]] = [
    ("SECURITY_TITLE", "security_title", "str"),
    ("TRANS_DATE", "transaction_date", "date"),
    ("DEEMED_EXECUTION_DATE", "deemed_execution_date", "date"),
    ("TRANS_FORM_TYPE", "transaction_form_type", "str"),
    ("TRANS_CODE", "transaction_code", "str"),
    ("EQUITY_SWAP_INVOLVED", "equity_swap_involved", "bool"),
    ("TRANS_TIMELINESS", "timeliness", "str"),
    ("TRANS_SHARES", "shares", "dec"),
    ("TRANS_PRICEPERSHARE", "price_per_share", "dec"),
    ("TRANS_ACQUIRED_DISP_CD", "acquired_disposed_code", "str"),
    ("SHRS_OWND_FOLWNG_TRANS", "shares_owned_following", "dec"),
    ("VALU_OWND_FOLWNG_TRANS", "value_owned_following", "dec"),
    ("DIRECT_INDIRECT_OWNERSHIP", "direct_or_indirect", "str"),
    ("NATURE_OF_OWNERSHIP", "nature_of_ownership", "str"),
]
_DERIV_FIELDS: list[tuple[str, str, str]] = [
    *_NONDERIV_FIELDS,
    ("CONV_EXERCISE_PRICE", "conversion_or_exercise_price", "dec"),
    ("TRANS_TOTAL_VALUE", "transaction_total_value", "dec"),
    ("EXCERCISE_DATE", "exercise_date", "date"),
    ("EXPIRATION_DATE", "expiration_date", "date"),
    ("UNDLYNG_SEC_TITLE", "underlying_security_title", "str"),
    ("UNDLYNG_SEC_SHARES", "underlying_security_shares", "dec"),
    ("UNDLYNG_SEC_VALUE", "underlying_security_value", "dec"),
]
_CMP: dict[str, Callable[[Any, str | None], tuple[str, str]]] = {
    "str": cmp_str, "dec": cmp_dec, "date": cmp_date, "bool": cmp_bool,
}


def _owner_flags(o: Any) -> dict[str, bool]:
    return {"Director": bool(o.is_director), "Officer": bool(o.is_officer),
            "TenPercentOwner": bool(o.is_ten_percent_owner), "Other": bool(o.is_other)}


def _shift_note(txs: list[Any], idx: int, getter: Callable[[Any], Any], dera_val: Any) -> str:
    """Annotate a mismatch when DERA's value equals the XML value of a neighbouring row."""
    if dera_val is None:
        later = [t for t in txs[idx + 1:] if getter(t) is not None]
        if getter(txs[idx]) is not None and not later and idx > 0:
            return " | DERA bug: value missing here, consistent with an upward positional shift"
        return ""
    for j in (idx + 1, idx - 1):
        if 0 <= j < len(txs) and _s(getter(txs[j])) == _s(dera_val):
            return (f" | DERA bug: DERA value equals XML line {txs[j].line_number} "
                    "(positional shift of a sparse optional element)")
    return ""


def _compaction_note(xml_vals: list[Any], dera_vals: list[Any], label: str) -> str:
    """DERA flattening bug: non-null values of a sparse optional element packed to the top.

    Returns a note when DERA's column equals the XML non-null sequence top-aligned (and the
    XML itself is not already top-aligned), else "".
    """
    xs = [_s(v) or None for v in xml_vals]
    ds = [_s(v) or None for v in dera_vals]
    packed = [v for v in xs if v is not None]
    packed += [None] * (len(xs) - len(packed))
    if packed == ds and packed != xs:
        return (f" | DERA bug: sparse <{label}> values compacted to the top rows "
                f"(XML by line {xs} -> DERA by row {ds})")
    return ""


def _nature_fn_ids(t: Any) -> str | None:
    return ",".join(sorted({fid for tag, fid in t.footnote_refs
                            if tag == "natureOfOwnership"})) or None


def _dera_nature_fn(row: dict[str, Any]) -> str | None:
    ids = sorted({x.strip() for x in (row.get("NATURE_OF_OWNERSHIP_FN") or "").split(",")
                  if x.strip()})
    return ",".join(ids) or None


def reconcile_filing(f: Form4Filing, dera: dict[str, list[dict[str, Any]]],
                     quarter: str) -> list[Comparison]:
    acc = f.filing.accession_number or "?"
    out: list[Comparison] = []

    def add(table: str, key: str, fld: str, pv: Any, dv: Any, res: tuple[str, str]) -> None:
        out.append(Comparison(acc, table, key, fld, _s(pv), _s(dv), res[0], res[1]))

    subs = dera["SUBMISSION"]
    add("SUBMISSION", "filing", "row_present", len(subs), 1,
        ("exact", "") if len(subs) == 1 else ("mismatch", f"{len(subs)} SUBMISSION rows"))
    if subs:
        s = subs[0]
        m = f.filing
        add("SUBMISSION", "filing", "DOCUMENT_TYPE", m.document_type, s["DOCUMENT_TYPE"],
            cmp_str(m.document_type, s["DOCUMENT_TYPE"]))
        add("SUBMISSION", "filing", "ISSUERCIK", m.issuer_cik, s["ISSUERCIK"],
            cmp_str(m.issuer_cik, s["ISSUERCIK"]))
        for col, val in (("ISSUERNAME", m.issuer_name),
                         ("ISSUERTRADINGSYMBOL", m.issuer_trading_symbol),
                         ("REMARKS", m.remarks)):
            add("SUBMISSION", "filing", col, val, s[col], cmp_str(val, s[col]))
        add("SUBMISSION", "filing", "PERIOD_OF_REPORT", m.period_of_report,
            s["PERIOD_OF_REPORT"], cmp_date(m.period_of_report, s["PERIOD_OF_REPORT"]))
        add("SUBMISSION", "filing", "DATE_OF_ORIG_SUB", m.date_of_original_submission,
            s["DATE_OF_ORIG_SUB"], cmp_date(m.date_of_original_submission, s["DATE_OF_ORIG_SUB"]))
        add("SUBMISSION", "filing", "FILING_DATE (vs SGML FILED AS OF)", m.filed_as_of_date,
            s["FILING_DATE"], cmp_date(m.filed_as_of_date, s["FILING_DATE"]))
        add("SUBMISSION", "filing", "NOT_SUBJECT_SEC16", m.not_subject_sec16,
            s["NOT_SUBJECT_SEC16"], cmp_bool(m.not_subject_sec16, s["NOT_SUBJECT_SEC16"]))
        if "AFF10B5ONE" in s:
            add("SUBMISSION", "filing", "AFF10B5ONE", m.aff_10b5_one, s["AFF10B5ONE"],
                cmp_bool(m.aff_10b5_one, s["AFF10B5ONE"], m.aff_10b5_one_raw))
        else:
            add("SUBMISSION", "filing", "AFF10B5ONE", m.aff_10b5_one, None,
                ("both_null", f"column absent in DERA {quarter}") if m.aff_10b5_one is None
                else ("mismatch", f"column absent in DERA {quarter} but XML has a value"))

    # counts
    for fld, pn, dn in (
        ("n_owners", len(f.owners), len(dera["REPORTINGOWNER"])),
        ("n_nonderiv_transactions", len(f.nonderiv_transactions), len(dera["NONDERIV_TRANS"])),
        ("n_deriv_transactions", len(f.deriv_transactions), len(dera["DERIV_TRANS"])),
        ("n_footnotes", len(f.filing.footnotes), len(dera["FOOTNOTES"])),
    ):
        add("COUNTS", "filing", fld, pn, dn, ("exact", "") if pn == dn else ("mismatch", ""))

    # owners by CIK
    dera_owners = {r["RPTOWNERCIK"]: r for r in dera["REPORTINGOWNER"]}
    for o in f.owners:
        key = f"owner {o.owner_cik}"
        r = dera_owners.pop(o.owner_cik or "", None)
        if r is None:
            add("REPORTINGOWNER", key, "row_present", o.owner_cik, None,
                ("mismatch", "owner in XML but not in DERA"))
            continue
        add("REPORTINGOWNER", key, "RPTOWNERNAME", o.owner_name, r["RPTOWNERNAME"],
            cmp_str(o.owner_name, r["RPTOWNERNAME"]))
        xml_flags = _owner_flags(o)
        res = cmp_relationship(xml_flags, r["RPTOWNER_RELATIONSHIP"])
        if res[0] == "mismatch" and len(f.owners) > 1:
            union = {k: any(_owner_flags(x)[k] for x in f.owners) for k in REL_FLAGS}
            dflags = dera_relationship_flags(r["RPTOWNER_RELATIONSHIP"])
            if dflags == union or not any(dflags.values()):
                res = ("mismatch", res[1] + " | DERA bug: relationship flags of the joint "
                       f"filing's owners merged/shifted (union of XML owners = {union})")
        add("REPORTINGOWNER", key, "RPTOWNER_RELATIONSHIP", canonical_relationship(xml_flags),
            r["RPTOWNER_RELATIONSHIP"], res)
        add("REPORTINGOWNER", key, "RPTOWNER_TITLE", o.officer_title, r["RPTOWNER_TITLE"],
            cmp_str(o.officer_title, r["RPTOWNER_TITLE"]))
        add("REPORTINGOWNER", key, "RPTOWNER_TXT", o.other_text, r["RPTOWNER_TXT"],
            cmp_str(o.other_text, r["RPTOWNER_TXT"]))
    for cik in dera_owners:
        add("REPORTINGOWNER", f"owner {cik}", "row_present", None, cik,
            ("mismatch", "owner in DERA but not in XML"))

    # transactions paired by ordinal (DERA ordered by surrogate key)
    for table, txs, rows, fields in (
        ("NONDERIV_TRANS", f.nonderiv_transactions, dera["NONDERIV_TRANS"], _NONDERIV_FIELDS),
        ("DERIV_TRANS", f.deriv_transactions, dera["DERIV_TRANS"], _DERIV_FIELDS),
    ):
        paired = list(zip(txs, rows, strict=False))
        compaction = {
            col: _compaction_note([getattr(t, attr) for t, _ in paired],
                                  [r.get(col) for _, r in paired], label)
            for col, attr, label in (
                ("NATURE_OF_OWNERSHIP", "nature_of_ownership", "natureOfOwnership"),
                ("DIRECT_INDIRECT_OWNERSHIP", "direct_or_indirect", "directOrIndirectOwnership"),
                ("DEEMED_EXECUTION_DATE", "deemed_execution_date", "deemedExecutionDate"),
                ("TRANS_TIMELINESS", "timeliness", "transactionTimeliness"),
            )
        }
        compaction["NATURE_OF_OWNERSHIP_FN"] = _compaction_note(
            [_nature_fn_ids(t) for t, _ in paired], [_dera_nature_fn(r) for _, r in paired],
            "natureOfOwnership/footnoteId")
        for idx, (tx, row) in enumerate(paired):
            key = f"line {tx.line_number} / SK {row[SK_COLUMN[table]]}"
            for col, attr, kind in fields:
                pv = getattr(tx, attr)
                res = _CMP[kind](pv, row.get(col))
                if res[0] == "mismatch":
                    res = (res[0], res[1] + (compaction.get(col) or _shift_note(
                        txs, idx, lambda t, a=attr: getattr(t, a), row.get(col))))
                add(table, key, col, pv, row.get(col), res)
            d_ids = dera_fn_ids(row)
            res = cmp_fnset(tx.footnote_ids, d_ids)
            if res[0] == "mismatch" and _nature_fn_ids(tx) != _dera_nature_fn(row):
                res = (res[0], res[1] + compaction["NATURE_OF_OWNERSHIP_FN"])
            add(table, key, "*_FN (union of footnote ids)", ",".join(tx.footnote_ids),
                ",".join(d_ids), res)

    # footnotes by id
    dera_fn = {r["FOOTNOTE_ID"]: r["FOOTNOTE_TXT"] for r in dera["FOOTNOTES"]}
    for fid, txt in f.filing.footnotes.items():
        d = dera_fn.pop(fid, None)
        if d is None:
            add("FOOTNOTES", f"footnote {fid}", "row_present", fid, None,
                ("mismatch", "footnote in XML but not in DERA"))
            continue
        add("FOOTNOTES", f"footnote {fid}", "FOOTNOTE_TXT", txt, d, cmp_str(txt, d))
    for fid in dera_fn:
        add("FOOTNOTES", f"footnote {fid}", "row_present", None, fid,
            ("mismatch", "footnote in DERA but not in XML"))
    return out


# ----------------------------------------------------------------------------
# Manifest + audit report
# ----------------------------------------------------------------------------


def to_jsonable(o: Any) -> Any:
    if is_dataclass(o) and not isinstance(o, type):
        return to_jsonable(asdict(o))
    if isinstance(o, dict):
        return {str(k): to_jsonable(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [to_jsonable(v) for v in o]
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, datetime | date):
        return o.isoformat()
    return o


def snapshot(case: dict[str, Any], f: Form4Filing) -> dict[str, Any]:
    m = f.filing

    def tx_snap(t: NonDerivTransaction | DerivTransaction) -> dict[str, Any]:
        base = {
            "line_number": t.line_number, "transaction_code": t.transaction_code,
            "transaction_date": t.transaction_date, "shares": t.shares,
            "price_per_share": t.price_per_share,
            "acquired_disposed_code": t.acquired_disposed_code,
            "shares_owned_following": t.shares_owned_following,
            "direct_or_indirect": t.direct_or_indirect, "footnote_ids": t.footnote_ids,
            "transaction_footnote_ids": t.transaction_footnote_ids,
            "post_holding_footnote_ids": t.post_holding_footnote_ids,
        }
        if isinstance(t, NonDerivTransaction):
            fl = t.flags
            base.update({
                "is_fractional_shares": t.is_fractional_shares,
                "fn_mentions_automated_plan": fl.fn_mentions_automated_plan,
                "fn_mentions_no_discretion": fl.fn_mentions_no_discretion,
                "fn_mentions_units_or_nav": fl.fn_mentions_units_or_nav,
                "fn_rules_version": fl.rules_version,
                "is_acquisition": t.is_acquisition,
                "has_valid_positive_price": t.has_valid_positive_price,
                "has_valid_positive_shares": t.has_valid_positive_shares,
                "filing_lag_days": t.filing_lag_days,
                "is_late_filing_gt_365d": t.is_late_filing_gt_365d,
                "is_investment_company_or_bdc": t.is_investment_company_or_bdc,
                "filing_role_bucket": t.filing_role_bucket,
                "shares_ratio_post": t.shares_ratio_post,
                "is_initial_position": t.is_initial_position,
                "fn_mentions_10b5_1": fl.fn_mentions_10b5_1,
                "fn_mentions_weighted_avg": fl.fn_mentions_weighted_avg,
                "price_range_low": fl.price_range_low, "price_range_high": fl.price_range_high,
                "fn_mentions_private_placement_or_offering":
                    fl.fn_mentions_private_placement_or_offering,
                "fn_mentions_amendment_reason": fl.fn_mentions_amendment_reason,
            })
        else:
            base.update({
                "security_title": t.security_title,
                "conversion_or_exercise_price": t.conversion_or_exercise_price,
                "exercise_date": t.exercise_date, "expiration_date": t.expiration_date,
                "underlying_security_title": t.underlying_security_title,
                "underlying_security_shares": t.underlying_security_shares,
            })
        return base

    return to_jsonable({
        "accession_number": case["accession_number"],
        "case": case["case"], "quarter": case["quarter"], "origin": case["origin"],
        "golden_file": case["golden_file"], "sha256": case["sha256"],
        "source_url": case["source_url"], "xml_ok": f.xml_ok,
        "filing": {
            k: getattr(m, k) for k in (
                "document_type", "schema_version", "period_of_report",
                "date_of_original_submission", "issuer_cik", "issuer_name",
                "issuer_trading_symbol", "not_subject_sec16", "aff_10b5_one",
                "aff_10b5_one_raw", "regulatory_regime", "remarks",
                "conformed_submission_type", "filed_as_of_date", "acceptance_datetime_raw",
                "acceptance_datetime_et", "acceptance_datetime_utc",
                "is_after_market_close_et", "sec_file_numbers",
                "is_investment_company_or_bdc", "filing_role_bucket", "n_owners",
                "n_nonderiv_holdings", "n_deriv_holdings",
            )
        },
        "owners": [
            {k: getattr(o, k) for k in ("owner_index", "owner_cik", "owner_name", "is_director",
                                         "is_officer", "is_ten_percent_owner", "is_other",
                                         "officer_title", "other_text", "owner_role_bucket")}
            for o in f.owners
        ],
        "nonderiv_transactions": [tx_snap(t) for t in f.nonderiv_transactions],
        "deriv_transactions": [tx_snap(t) for t in f.deriv_transactions],
        "quality_events": [asdict(e) for e in f.quality_events],
    })


def md_table(headers: list[str], rows: Iterable[list[Any]]) -> str:
    def cell(v: Any) -> str:
        s = "" if v is None else str(v)
        return s.replace("|", "\\|").replace("\n", " ").replace("\r", " ")

    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)


def fence(text: str, lang: str = "") -> str:
    return f"```{lang}\n{text.rstrip()}\n```"


_TX_BLOCK_RE = {
    "nonDerivativeTransaction": re.compile(
        r"<nonDerivativeTransaction>.*?</nonDerivativeTransaction>", re.S),
    "derivativeTransaction": re.compile(
        r"<derivativeTransaction>.*?</derivativeTransaction>", re.S),
}


def raw_tx_block(text: str, kind: str, line_number: int) -> str:
    blocks = _TX_BLOCK_RE[kind].findall(text)
    return blocks[line_number - 1] if 0 < line_number <= len(blocks) else "<not found>"


def _case_target(case: dict[str, Any], f: Form4Filing) -> list[tuple[str, Any]]:
    """Transactions that embody the edge case (for g-l)."""
    c = case["case"][:2]
    nd = f.nonderiv_transactions
    pick: list[tuple[str, Any]] = []
    if c == "g)":
        pick = [("nonDerivativeTransaction", t) for t in nd
                if t.transaction_code == "P" and t.price_per_share is None]
    elif c == "h)":
        pick = [("nonDerivativeTransaction", t) for t in nd
                if t.transaction_code == "P" and t.price_per_share == 0]
    elif c == "i)":
        pick = [("nonDerivativeTransaction", t) for t in nd
                if t.transaction_code == "P" and t.is_acquisition is not True]
    elif c == "j)":
        pick = [("nonDerivativeTransaction", t) for t in nd
                if t.transaction_code == "P" and (t.filing_lag_days or 0) > 730]
    elif c == "k)":
        pick = [("nonDerivativeTransaction", t) for t in nd if t.transaction_code == "P"][:1]
    elif c == "l)":
        pick = [("nonDerivativeTransaction", t) for t in nd if t.transaction_code == "P"][:1]
        pick += [("derivativeTransaction", t) for t in f.deriv_transactions]
    return pick


def render_audit(
    cases: list[dict[str, Any]],
    parsed: dict[str, Form4Filing],
    comps: list[Comparison],
    dera_source: str,
) -> str:
    s: list[str] = []
    n = len(cases)
    s.append("# Parser 01 — Auditoría del parser Form 4 / 4A sobre el Golden Set\n")
    s.append(
        "Generado automáticamente por `python -m insider_intel.quality.reconcile_golden` el "
        f"{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}. "
        f"Fuente DERA: {dera_source}. Todos los valores provienen de los archivos del Golden Set "
        "(`data/golden/filings/`) y del extracto DERA versionado (`data/golden/dera_rows.json`); "
        "nada fue editado a mano.\n"
    )
    s.append(
        "> **Holdout (CLAUDE.md §5):** los filings de 2024Q2 se usan sólo para validar el parser "
        "(estructura XML, `aff10b5One`). No se calcularon retornos ni features.\n"
    )

    # 1. Summary -------------------------------------------------------------
    s.append("## 1. Golden Set\n")
    nd_total = sum(len(f.nonderiv_transactions) for f in parsed.values())
    d_total = sum(len(f.deriv_transactions) for f in parsed.values())
    p_total = sum(1 for f in parsed.values() for t in f.nonderiv_transactions
                  if t.transaction_code == "P")
    s.append(
        f"{n} filings ({sum(c['origin'] == 'spike_01' for c in cases)} del Spike 01 + "
        f"{sum(c['origin'] == 'parser_01' for c in cases)} nuevos), "
        f"{sum(len(f.owners) for f in parsed.values())} reporting owners, {nd_total} "
        f"transacciones no-derivadas ({p_total} con código P), {d_total} transacciones "
        f"derivadas. XML parseado sin error: {sum(f.xml_ok for f in parsed.values())}/{n}.\n"
    )
    rows = []
    for c in cases:
        f = parsed[c["accession_number"]]
        m = f.filing
        rows.append([
            c["accession_number"], c["quarter"], c["case"], m.document_type,
            m.acceptance_datetime_et.strftime("%Y-%m-%d %H:%M:%S") if m.acceptance_datetime_et
            else "N/A",
            m.is_after_market_close_et, len(f.owners), m.filing_role_bucket,
            len(f.nonderiv_transactions),
            sum(t.transaction_code == "P" for t in f.nonderiv_transactions),
            len(f.deriv_transactions), repr(m.aff_10b5_one_raw), m.regulatory_regime,
            ", ".join(m.sec_file_numbers), m.is_investment_company_or_bdc,
            len(f.quality_events),
        ])
    s.append(md_table(
        ["Accession", "Q", "Caso", "Tipo", "Acceptance ET", "≥16:00", "Owners", "Rol filing",
         "ND", "P", "D", "aff10b5One crudo", "Régimen", "SEC FILE NUMBER", "BDC/IC", "Eventos"],
        rows))
    bdc = [c["accession_number"] for c in cases
           if parsed[c["accession_number"]].filing.is_investment_company_or_bdc]
    s.append(f"\nFilings con `SEC FILE NUMBER` `811-`/`814-` (inversión/BDC): {len(bdc)} → "
             + ", ".join(f"`{a}` ({', '.join(parsed[a].filing.sec_file_numbers)})" for a in bdc)
             + "\n")

    s.append("### 1.1 Casos nuevos g-l: contenido XML literal\n")
    for c in cases:
        if c["origin"] != "parser_01":
            continue
        f = parsed[c["accession_number"]]
        text = golden_text(c)
        s.append(f"#### {c['case']} — `{c['accession_number']}` ({c['quarter']})\n")
        s.append(f"URL: {c['source_url']} · emisor `{f.filing.issuer_cik}` "
                 f"{f.filing.issuer_name} · owners: "
                 + "; ".join(f"{o.owner_name} ({o.owner_role_bucket})" for o in f.owners) + "\n")
        for kind, t in _case_target(c, f):
            extra = ""
            if isinstance(t, NonDerivTransaction):
                extra = (f"is_acquisition={t.is_acquisition}, "
                         f"has_valid_positive_price={t.has_valid_positive_price}, "
                         f"has_valid_positive_shares={t.has_valid_positive_shares}, "
                         f"filing_lag_days={t.filing_lag_days}, "
                         f"is_late_filing_gt_365d={t.is_late_filing_gt_365d}, "
                         f"shares_ratio_post={t.shares_ratio_post}, "
                         f"is_initial_position={t.is_initial_position}, "
                         f"filing_role_bucket={t.filing_role_bucket}")
            s.append(f"`<{kind}>` #{t.line_number} — parser: {extra or 'derivative row'}\n")
            s.append(fence(raw_tx_block(text, kind, t.line_number), "xml"))
            for fid in t.footnote_ids:
                s.append(f"\n- footnote `{fid}`: " + f.filing.footnotes.get(fid, "<missing>"))
            s.append("")
        if f.filing.remarks:
            s.append(f"`<remarks>`: {f.filing.remarks}\n")

    # 2. Reconciliation -----------------------------------------------------
    s.append("## 2. Reconciliación Parser XML vs. DERA TSV\n")
    s.append(
        "Emparejamiento: filing por `ACCESSION_NUMBER`; owners por `RPTOWNERCIK`; transacciones "
        "por ordinal (XML en orden de documento vs DERA ordenado por `*_TRANS_SK`); footnotes "
        "por `FOOTNOTE_ID`. *Acuerdo* = exact + normalized + both_null.\n"
    )
    s.append(
        "`dera_rounded` = el XML trae más decimales y DERA publica el valor redondeado a 2 "
        "decimales (half-up): discrepancia atribuible a DERA, no se cuenta como acuerdo.\n"
    )
    st = Counter(c.status for c in comps)
    s.append(f"Total comparaciones: **{len(comps)}** — exact {st['exact']}, normalized "
             f"{st['normalized']}, both_null {st['both_null']}, dera_rounded "
             f"**{st['dera_rounded']}**, mismatch **{st['mismatch']}**.\n")
    by_field: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for c in comps:
        by_field[(c.table, c.field)][c.status] += 1
    rows = []
    for (table, fld), cnt in by_field.items():
        tot = sum(cnt.values())
        agree = cnt["exact"] + cnt["normalized"] + cnt["both_null"]
        rows.append([table, fld, tot, cnt["exact"], cnt["normalized"], cnt["both_null"],
                     cnt["dera_rounded"], cnt["mismatch"], f"{100 * agree / tot:.1f}%",
                     f"{100 * cnt['exact'] / tot:.1f}%"])
    s.append(md_table(["Tabla", "Campo", "N", "exact", "normalized", "both_null",
                       "dera_rounded", "mismatch", "% acuerdo", "% exact"], rows))

    s.append("\n### 2.1 Discrepancias (mismatch y dera_rounded), detalle literal\n")
    bad = sorted((c for c in comps if c.status in ("mismatch", "dera_rounded")),
                 key=lambda c: (c.status != "mismatch", c.table, c.field, c.accession_number))
    s.append(md_table(
        ["Status", "Accession", "Tabla", "Clave", "Campo", "Parser (XML)", "DERA", "Nota"],
        [[c.status, c.accession_number, c.table, c.key, c.field, repr(c.parser_value),
          repr(c.dera_value), c.note] for c in bad]) if bad else "Ninguna.")

    norm = [c for c in comps if c.status == "normalized"]
    s.append("\n### 2.2 Coincidencias sólo tras normalizar, detalle literal\n")
    s.append(md_table(["Nota", "Tabla", "Campo", "Cantidad"],
                      [[k[0], k[1], k[2], v] for k, v in Counter(
                          (c.note, c.table, c.field) for c in norm).most_common()]))
    s.append("")
    s.append(md_table(
        ["Accession", "Tabla", "Clave", "Campo", "Parser (XML)", "DERA", "Nota"],
        [[c.accession_number, c.table, c.key, c.field, repr(c.parser_value),
          repr(c.dera_value), c.note] for c in norm]) if norm else "Ninguna.")
    s.append("")

    # 3. Quality events -----------------------------------------------------
    s.append("## 3. `quality_events` disparados sobre el Golden Set\n")
    all_ev = [e for f in parsed.values() for e in f.quality_events]
    cnt = Counter((e.severity, e.code) for e in all_ev)
    s.append(md_table(["Severidad", "Código", "Cantidad"],
                      [[k[0], k[1], v] for k, v in sorted(cnt.items())]))
    s.append("\nListado completo:\n")
    s.append(md_table(["Accession", "Severidad", "Código", "Campo", "Mensaje"],
                      [[e.accession_number, e.severity, e.code, e.field, e.message]
                       for e in all_ev]))
    s.append("")

    # 4. Footnote flags -----------------------------------------------------
    s.append("## 4. Flags de footnotes v0 sobre las compras P\n")
    s.append(
        "Una fila por evidencia (flag disparado → fuente → texto literal que lo disparó). "
        "Debajo, las compras P sin ningún flag, con sus footnotes, para auditar falsos "
        "negativos.\n"
    )
    p_txs = [(a, t) for a, f in parsed.items() for t in f.nonderiv_transactions
             if t.transaction_code == "P"]
    flag_names = ALL_FLAGS
    s.append(md_table(["Flag", "Compras P con flag", "de"],
                      [[fl, sum(getattr(t.flags, fl) for _, t in p_txs), len(p_txs)]
                       for fl in flag_names]
                      + [["price_range extraído",
                          sum(t.flags.price_range_low is not None for _, t in p_txs),
                          len(p_txs)]]))
    s.append("")
    rows = []
    for a, t in p_txs:
        for ev in t.flags.evidence:
            rng = ""
            if ev.flag == "fn_mentions_weighted_avg":
                rng = f"{t.flags.price_range_low} to {t.flags.price_range_high}"
            rows.append([a, t.line_number, ev.flag, ev.scope, ev.source, ev.matched, rng,
                         ev.text])
    s.append(md_table(["Accession", "Línea", "Flag", "Scope", "Fuente", "Match", "Rango",
                       "Texto literal"], rows))
    s.append("\n### 4.1 Compras P sin ningún flag\n")
    rows = []
    for a, t in p_txs:
        if not t.flags.evidence:
            rows.append([a, t.line_number,
                         " ‖ ".join(f"[{fid}] {parsed[a].filing.footnotes.get(fid, '')}"
                                    for fid in t.footnote_ids) or "(sin footnotes)",
                         parsed[a].filing.remarks or ""])
    s.append(md_table(["Accession", "Línea", "Footnotes (literal)", "Remarks"], rows))
    return "\n".join(s) + "\n"


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------


def run() -> tuple[list[dict[str, Any]], dict[str, Form4Filing], list[Comparison], str]:
    cases = load_cases()
    dera, source = refresh_dera_extract(cases)
    parsed: dict[str, Form4Filing] = {}
    comps: list[Comparison] = []
    for c in cases:
        f = parse_case(c)
        parsed[c["accession_number"]] = f
        comps.extend(reconcile_filing(f, dera[c["accession_number"]], c["quarter"]))
    return cases, parsed, comps, source


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    cases, parsed, comps, source = run()
    MANIFEST_PATH.write_text(
        json.dumps([snapshot(c, parsed[c["accession_number"]]) for c in cases], indent=1,
                   ensure_ascii=False) + "\n", encoding="utf-8")
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    AUDIT_PATH.write_text(render_audit(cases, parsed, comps, source), encoding="utf-8")

    st = Counter(c.status for c in comps)
    ev = Counter(e.severity for f in parsed.values() for e in f.quality_events)
    log.info("DERA source: %s", source)
    log.info("filings parsed: %d (xml ok %d)", len(parsed), sum(f.xml_ok for f in parsed.values()))
    log.info("comparisons: %d | %s", len(comps), dict(st))

    def short(v: str | None) -> str:
        return repr(v if v is None or len(v) <= 90 else v[:90] + "...")

    for status in ("mismatch", "dera_rounded"):
        for c in comps:
            if c.status == status:
                log.info("%-12s %s %s [%s] %s: parser=%s dera=%s %s", status.upper(),
                         c.accession_number, c.table, c.key, c.field, short(c.parser_value),
                         short(c.dera_value), c.note)
    for (note, table, fld), n in Counter(
        (c.note, c.table, c.field) for c in comps if c.status == "normalized"
    ).most_common():
        log.info("NORMALIZED   x%-3d %s.%s (%s)", n, table, fld, note)
    log.info("quality events by severity: %s", dict(ev))
    log.info("manifest: %s", MANIFEST_PATH)
    log.info("audit: %s", AUDIT_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
