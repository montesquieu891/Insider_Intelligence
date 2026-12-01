"""Spike 01: reality check of SEC DERA Form 3/4/5 data sets and raw EDGAR filings.

Exploratory, throw-away-by-design code (Phase 1 / T1). It is NOT the Form 4 parser.

Steps:
1. Download (cache-first) the DERA insider-transactions zips for 2019Q2 and 2024Q2.
2. Extract TSVs to data/processed/dera/<quarter>/ (derived; the zip in data/raw is as-filed).
3. Inspect the real schemas with DuckDB and diff columns between quarters.
4. Compute aggregate counts and data-quality anomalies (no prices / returns involved).
5. Select a deterministic sample (~26 accessions) covering 6 edge cases.
6. Download the full .txt submissions to data/raw/filings/ and inspect the SGML header
   (ACCEPTANCE-DATETIME -> America/New_York and UTC) and the embedded ownership XML.
7. Write docs/spike_01_report.md and data/processed/spike_01/summary.json.

Note on the 2023+ holdout (CLAUDE.md §5): 2024Q2 is used only for structural inspection
(schema, aff10b5One encoding, counts). No returns, thresholds or features are computed.

Run:  python -m insider_intel.edgar.spike
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
from lxml import etree

from insider_intel.edgar.client import PROJECT_ROOT, SecClient

log = logging.getLogger("insider_intel.spike")

ET = ZoneInfo("America/New_York")
MARKET_CLOSE_ET = time(16, 0)
MARKET_OPEN_ET = time(9, 30)
RULE_13A4_CUTOFF_ET = time(22, 0)

DERA_BASE_URL = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/"
)
QUARTERS = ("2019q2", "2024q2")
TABLES = ("SUBMISSION", "REPORTINGOWNER", "NONDERIV_TRANS", "DERIV_TRANS", "FOOTNOTES")
VIEW_NAMES = {
    "SUBMISSION": "sub",
    "REPORTINGOWNER": "ro",
    "NONDERIV_TRANS": "nd",
    "DERIV_TRANS": "dt",
    "FOOTNOTES": "fn",
}
# Footnote columns that describe the transaction itself (not post-transaction holdings).
TRANSACTION_FN_COLUMNS = (
    "SECURITY_TITLE_FN",
    "TRANS_DATE_FN",
    "DEEMED_EXECUTION_DATE_FN",
    "EQUITY_SWAP_TRANS_CD_FN",
    "TRANS_TIMELINESS_FN",
    "TRANS_SHARES_FN",
    "TRANS_PRICEPERSHARE_FN",
    "TRANS_ACQUIRED_DISP_CD_FN",
)
FOOTNOTE_KEYWORDS = ("weighted average", "private", "placement", "10b5-1")
CANONICAL_RELATIONSHIP_RE = (
    r"^(Director|Officer|TenPercentOwner|Other)(,(Director|Officer|TenPercentOwner|Other))*$"
)

RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
REPORT_PATH = PROJECT_ROOT / "docs" / "spike_01_report.md"


# ----------------------------------------------------------------------------
# Data structures
# ----------------------------------------------------------------------------


@dataclass
class QualityEvent:
    quarter: str | None
    accession_number: str | None
    severity: str  # info | warning | error
    check: str
    detail: str
    count: int | None = None


@dataclass
class SampleItem:
    quarter: str
    case: str
    accession_number: str
    issuer_cik: str
    document_type: str
    dera_n_owners: int
    dera_relationships: str
    dera_aff10b5one: str | None
    note: str = ""


@dataclass
class FilingInspection:
    item: SampleItem
    url: str
    path: str
    size_bytes: int
    acceptance_raw: str | None = None
    acceptance_et: datetime | None = None
    acceptance_utc: datetime | None = None
    submission_type: str | None = None
    filed_as_of_date: str | None = None
    header_owner_blocks: int | None = None
    xml_ok: bool = False
    xml_document_type: str | None = None
    xml_owner_blocks: int | None = None
    aff10b5one_present: bool | None = None
    aff10b5one_raw: str | None = None
    xml_p_rows: int | None = None
    p_footnotes: list[dict[str, str]] = field(default_factory=list)
    raw_text: str = ""


# ----------------------------------------------------------------------------
# DERA download / extraction / views
# ----------------------------------------------------------------------------


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_dera(client: SecClient) -> dict[str, dict[str, Any]]:
    meta: dict[str, dict[str, Any]] = {}
    for q in QUARTERS:
        url = f"{DERA_BASE_URL}{q}_form345.zip"
        path = client.fetch(url, f"dera/{q}_form345.zip")
        with zipfile.ZipFile(path) as z:
            members = [(i.filename, i.file_size) for i in z.infolist()]
        meta[q] = {
            "url": url,
            "path": str(path.relative_to(PROJECT_ROOT)),
            "size_bytes": path.stat().st_size,
            "sha256": sha256(path),
            "members": members,
        }
    return meta


def extract_tsvs(q: str) -> Path:
    zip_path = RAW_DIR / "dera" / f"{q}_form345.zip"
    out = PROCESSED_DIR / "dera" / q
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if name.endswith(".tsv") and not (out / name).exists():
                z.extract(name, out)
    return out


def tsv_reader(path: Path) -> str:
    p = path.as_posix().replace("'", "''")
    # quote='' : DERA TSVs are unquoted; footnote text contains raw double quotes.
    return (
        f"read_csv('{p}', delim='\\t', header=true, all_varchar=true, "
        "quote='', escape='')"
    )


def register_views(con: duckdb.DuckDBPyConnection, q: str, events: list[QualityEvent]) -> None:
    tsv_dir = extract_tsvs(q)
    for table in TABLES:
        path = tsv_dir / f"{table}.tsv"
        view = f"{VIEW_NAMES[table]}_{q}"
        con.execute(f"create or replace view {view} as select * from {tsv_reader(path)}")
        n_rows = con.execute(f"select count(*) from {view}").fetchone()[0]
        with path.open("rb") as f:
            n_lines = sum(1 for _ in f) - 1
        if n_rows != n_lines:
            events.append(
                QualityEvent(q, None, "error", "tsv_row_count_mismatch",
                             f"{table}: duckdb rows={n_rows} vs file data lines={n_lines}")
            )
    # One row per accession with the union of role flags across all reporting owners.
    con.execute(
        f"""
        create or replace view owners_{q} as
        select ACCESSION_NUMBER,
               count(*) as n_owner_rows,
               count(distinct RPTOWNERCIK) as n_owners,
               bool_or(coalesce(RPTOWNER_RELATIONSHIP,'') like '%Director%') as any_dir,
               bool_or(coalesce(RPTOWNER_RELATIONSHIP,'') like '%Officer%') as any_off,
               bool_or(coalesce(RPTOWNER_RELATIONSHIP,'') like '%TenPercentOwner%') as any_ten,
               bool_or(coalesce(RPTOWNER_RELATIONSHIP,'') like '%Other%') as any_oth,
               string_agg(coalesce(RPTOWNER_RELATIONSHIP,'<NULL>'), ' | '
                          order by RPTOWNERCIK) as relationships,
               string_agg(coalesce(RPTOWNER_TITLE,''), ' | ' order by RPTOWNERCIK) as titles
        from ro_{q} group by 1
        """
    )
    fn_cols = ", ".join(TRANSACTION_FN_COLUMNS)
    con.execute(
        f"""
        create or replace view pfn_{q} as
        with p as (
            select ACCESSION_NUMBER, NONDERIV_TRANS_SK, {fn_cols}
            from nd_{q} where TRANS_CODE = 'P'
        ),
        u as (unpivot p on {fn_cols} into name field value fns),
        l as (
            select ACCESSION_NUMBER, NONDERIV_TRANS_SK, field,
                   trim(unnest(string_split(fns, ','))) as fid
            from u
        )
        select l.*, f.FOOTNOTE_TXT
        from l left join fn_{q} f
          on f.ACCESSION_NUMBER = l.ACCESSION_NUMBER and f.FOOTNOTE_ID = l.fid
        """
    )


def schema_diff(con: duckdb.DuckDBPyConnection) -> dict[str, dict[str, list[str]]]:
    a, b = QUARTERS
    out: dict[str, dict[str, list[str]]] = {}
    for table in TABLES:
        v = VIEW_NAMES[table]
        cols = {
            q: [r[0] for r in con.execute(f"describe select * from {v}_{q}").fetchall()]
            for q in QUARTERS
        }
        out[table] = {
            f"only_{a}": [c for c in cols[a] if c not in cols[b]],
            f"only_{b}": [c for c in cols[b] if c not in cols[a]],
            "common": [c for c in cols[a] if c in cols[b]],
            "order_changed": [] if [c for c in cols[a] if c in cols[b]]
            == [c for c in cols[b] if c in cols[a]] else ["yes"],
        }
    return out


# ----------------------------------------------------------------------------
# Aggregates and anomalies
# ----------------------------------------------------------------------------


def scalar(con: duckdb.DuckDBPyConnection, sql: str) -> Any:
    return con.execute(sql).fetchone()[0]


def aggregates(con: duckdb.DuckDBPyConnection, q: str) -> dict[str, Any]:
    f4 = f"(select * from sub_{q} where DOCUMENT_TYPE in ('4','4/A'))"
    agg: dict[str, Any] = {}
    agg["submissions_total"] = scalar(con, f"select count(*) from sub_{q}")
    agg["document_types"] = con.execute(
        f"select DOCUMENT_TYPE, count(*) from sub_{q} group by 1 order by 2 desc"
    ).fetchall()
    agg["filing_date_range"] = con.execute(
        f"select min(try_strptime(FILING_DATE,'%d-%b-%Y'))::date::varchar, "
        f"max(try_strptime(FILING_DATE,'%d-%b-%Y'))::date::varchar from sub_{q}"
    ).fetchone()
    agg["form4_filings"] = scalar(con, f"select count(*) from sub_{q} where DOCUMENT_TYPE='4'")
    agg["form4a_filings"] = scalar(con, f"select count(*) from sub_{q} where DOCUMENT_TYPE='4/A'")
    agg["p_rows_nonderiv_form4_4a"] = scalar(
        con, f"select count(*) from nd_{q} n join {f4} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P'"
    )
    agg["p_rows_nonderiv_form4"] = scalar(
        con, f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and s.DOCUMENT_TYPE='4'"
    )
    agg["p_rows_nonderiv_form4a"] = scalar(
        con, f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and s.DOCUMENT_TYPE='4/A'"
    )
    agg["p_rows_nonderiv_all_forms"] = scalar(
        con, f"select count(*) from nd_{q} where TRANS_CODE='P'"
    )
    agg["p_rows_deriv_all_forms"] = scalar(
        con, f"select count(*) from dt_{q} where TRANS_CODE='P'"
    )
    agg["p_filings_form4_4a"] = scalar(
        con, f"select count(distinct ACCESSION_NUMBER) from nd_{q} n join {f4} s "
        "using (ACCESSION_NUMBER) where n.TRANS_CODE='P'"
    )
    agg["nonderiv_trans_code_counts"] = con.execute(
        f"select TRANS_CODE, count(*) from nd_{q} group by 1 order by 2 desc"
    ).fetchall()
    row = con.execute(
        f"""
        select count(*),
               count(*) filter (where o.n_owners > 1),
               count(*) filter (where o.n_owners >= 3),
               count(*) filter (where o.ACCESSION_NUMBER is null)
        from {f4} s left join owners_{q} o using (ACCESSION_NUMBER)
        """
    ).fetchone()
    agg["form4_4a_filings_n"] = row[0]
    agg["form4_4a_multi_owner_n"] = row[1]
    agg["form4_4a_multi_owner_pct"] = pct(row[1], row[0])
    agg["form4_4a_3plus_owner_n"] = row[2]
    agg["form4_4a_without_owner_rows"] = row[3]
    agg["p_multi_owner_filings_n"] = scalar(
        con, f"select count(distinct n.ACCESSION_NUMBER) from nd_{q} n join {f4} s "
        f"using (ACCESSION_NUMBER) join owners_{q} o using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and o.n_owners > 1"
    )
    # Buyer role categories (mutually exclusive) at the filing level, union across owners.
    cat_sql = f"""
        select case
                 when (o.any_dir or o.any_off) and not o.any_ten then 'Officer/Director only'
                 when o.any_ten and not (o.any_dir or o.any_off) then '10% Owner only'
                 when o.any_ten and (o.any_dir or o.any_off) then '10% Owner + Officer/Director'
                 when o.any_oth then 'Other only'
                 else 'Unknown (no relationship)'
               end as buyer_role,
               count(*) as p_rows,
               count(distinct n.ACCESSION_NUMBER) as p_filings
        from nd_{q} n join {f4} s using (ACCESSION_NUMBER)
        left join owners_{q} o using (ACCESSION_NUMBER)
        where n.TRANS_CODE = 'P'
        group by 1 order by 2 desc
    """
    rows = con.execute(cat_sql).fetchall()
    total_rows = sum(r[1] for r in rows)
    total_filings = sum(r[2] for r in rows)
    agg["p_buyer_roles"] = [
        {
            "buyer_role": r[0],
            "p_rows": r[1],
            "p_rows_pct": pct(r[1], total_rows),
            "p_filings": r[2],
            "p_filings_pct": pct(r[2], total_filings),
        }
        for r in rows
    ]
    kw = {}
    for k in FOOTNOTE_KEYWORDS:
        kw[k] = con.execute(
            f"""select count(distinct (ACCESSION_NUMBER, NONDERIV_TRANS_SK)),
                       count(distinct ACCESSION_NUMBER)
                from pfn_{q} where lower(FOOTNOTE_TXT) like '%{k}%'"""
        ).fetchone()
    agg["p_footnote_keyword_hits"] = {k: {"p_rows": v[0], "filings": v[1]} for k, v in kw.items()}
    top = con.execute(
        f"""
        select s.ISSUERCIK, any_value(s.ISSUERNAME), count(*) as p_rows,
               count(distinct n.ACCESSION_NUMBER) as p_filings
        from nd_{q} n join {f4} s using (ACCESSION_NUMBER)
        where n.TRANS_CODE = 'P' group by 1 order by 3 desc, 1 limit 5
        """
    ).fetchall()
    agg["p_top_issuers"] = [
        {"issuer_cik": r[0], "issuer_name": r[1], "p_rows": r[2],
         "p_rows_pct": pct(r[2], agg["p_rows_nonderiv_form4_4a"]), "p_filings": r[3]}
        for r in top
    ]
    agg["p_rows_with_any_transaction_footnote"] = scalar(
        con, f"select count(distinct (ACCESSION_NUMBER, NONDERIV_TRANS_SK)) from pfn_{q}"
    )
    if q != QUARTERS[0]:
        agg["aff10b5one_values"] = con.execute(
            f"select AFF10B5ONE, count(*) from sub_{q} group by 1 order by 2 desc"
        ).fetchall()
        agg["aff10b5one_values_form4_with_p"] = con.execute(
            f"select s.AFF10B5ONE, count(distinct s.ACCESSION_NUMBER) from sub_{q} s "
            f"join nd_{q} n using (ACCESSION_NUMBER) "
            "where s.DOCUMENT_TYPE in ('4','4/A') and n.TRANS_CODE='P' group by 1 order by 2 desc"
        ).fetchall()
    return agg


def pct(num: int, den: int) -> float | None:
    return round(100.0 * num / den, 2) if den else None


def anomalies(con: duckdb.DuckDBPyConnection, q: str) -> list[QualityEvent]:
    ev: list[QualityEvent] = []

    def add(check: str, sql: str, severity: str, detail: str) -> None:
        n = scalar(con, sql)
        ev.append(QualityEvent(q, None, severity if n else "info", check, detail, n))

    add("relationship_null",
        f"select count(*) from ro_{q} where RPTOWNER_RELATIONSHIP is null",
        "warning", "REPORTINGOWNER rows with NULL RPTOWNER_RELATIONSHIP")
    add("relationship_non_canonical",
        f"select count(*) from ro_{q} where RPTOWNER_RELATIONSHIP is not null and "
        f"not regexp_full_match(RPTOWNER_RELATIONSHIP, '{CANONICAL_RELATIONSHIP_RE}')",
        "warning", "RPTOWNER_RELATIONSHIP not a comma list of the 4 flags (e.g. 'DirectorOther')")
    vals = con.execute(
        f"select RPTOWNER_RELATIONSHIP, count(*) from ro_{q} where RPTOWNER_RELATIONSHIP "
        f"is not null and not regexp_full_match(RPTOWNER_RELATIONSHIP, "
        f"'{CANONICAL_RELATIONSHIP_RE}') group by 1 order by 2 desc"
    ).fetchall()
    if vals:
        ev[-1].detail += f"; values: {vals}"
    add("officer_without_title",
        f"select count(*) from ro_{q} where RPTOWNER_RELATIONSHIP like '%Officer%' "
        "and RPTOWNER_TITLE is null",
        "warning", "Officer flag set but RPTOWNER_TITLE NULL")
    add("duplicate_owner_in_accession",
        f"select count(*) from (select ACCESSION_NUMBER, RPTOWNERCIK, count(*) c from ro_{q} "
        "group by 1,2 having c > 1)",
        "warning", "same RPTOWNERCIK repeated within one ACCESSION_NUMBER")
    add("submission_without_owner",
        f"select count(*) from sub_{q} s anti join ro_{q} r using (ACCESSION_NUMBER)",
        "error", "SUBMISSION rows with no REPORTINGOWNER row")
    add("owner_without_submission",
        f"select count(*) from ro_{q} r anti join sub_{q} s using (ACCESSION_NUMBER)",
        "error", "REPORTINGOWNER rows whose ACCESSION_NUMBER is absent from SUBMISSION")
    add("nonderiv_without_submission",
        f"select count(*) from nd_{q} n anti join sub_{q} s using (ACCESSION_NUMBER)",
        "error", "NONDERIV_TRANS rows whose ACCESSION_NUMBER is absent from SUBMISSION")
    add("filing_date_unparseable",
        f"select count(*) from sub_{q} where try_strptime(FILING_DATE,'%d-%b-%Y') is null",
        "error", "FILING_DATE not parseable as DD-MON-YYYY")
    add("trans_date_unparseable",
        f"select count(*) from nd_{q} where TRANS_DATE is not null and "
        "try_strptime(TRANS_DATE,'%d-%b-%Y') is null",
        "error", "NONDERIV TRANS_DATE not parseable as DD-MON-YYYY")
    add("p_trans_date_after_filing",
        f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and try_strptime(n.TRANS_DATE,'%d-%b-%Y') > "
        "try_strptime(s.FILING_DATE,'%d-%b-%Y')",
        "warning", "P rows with TRANS_DATE later than FILING_DATE (incoherent)")
    add("p_trans_date_gt_2y_before_filing",
        f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and try_strptime(s.FILING_DATE,'%d-%b-%Y') - "
        "try_strptime(n.TRANS_DATE,'%d-%b-%Y') > interval 730 days",
        "warning", "P rows with TRANS_DATE more than 2 years before FILING_DATE")
    add("p_price_null",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and TRANS_PRICEPERSHARE is null",
        "warning", "P rows with NULL TRANS_PRICEPERSHARE")
    add("p_price_null_with_footnote",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and TRANS_PRICEPERSHARE is null "
        "and TRANS_PRICEPERSHARE_FN is not null",
        "info", "P rows with NULL price but a price footnote (price may be in the footnote)")
    add("p_price_zero",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and "
        "try_cast(TRANS_PRICEPERSHARE as double) = 0",
        "warning", "P rows with TRANS_PRICEPERSHARE = 0")
    add("p_price_non_numeric",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and TRANS_PRICEPERSHARE is not null "
        "and try_cast(TRANS_PRICEPERSHARE as double) is null",
        "error", "P rows with non-numeric TRANS_PRICEPERSHARE")
    add("p_shares_null_or_zero",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and "
        "coalesce(try_cast(TRANS_SHARES as double), 0) = 0",
        "warning", "P rows with NULL / zero / non-numeric TRANS_SHARES")
    add("p_not_acquisition",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and "
        "coalesce(TRANS_ACQUIRED_DISP_CD,'') <> 'A'",
        "warning", "P rows whose TRANS_ACQUIRED_DISP_CD is not 'A'")
    add("p_shares_after_null",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and SHRS_OWND_FOLWNG_TRANS is null",
        "warning", "P rows with NULL SHRS_OWND_FOLWNG_TRANS (blocks shares_bought/shares_after)")
    add("p_shares_after_lt_bought",
        f"select count(*) from nd_{q} where TRANS_CODE='P' and "
        "try_cast(SHRS_OWND_FOLWNG_TRANS as double) < try_cast(TRANS_SHARES as double)",
        "warning", "P rows with shares owned after < shares bought")
    add("p_in_non_form4",
        f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and s.DOCUMENT_TYPE not in ('4','4/A')",
        "info", "P rows inside Forms 3/5 (excluded from Form 4 aggregates)")
    add("p_trans_form_type_mismatch",
        f"select count(*) from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER) "
        "where n.TRANS_CODE='P' and s.DOCUMENT_TYPE in ('4','4/A') and "
        "coalesce(n.TRANS_FORM_TYPE,'') <> '4'",
        "info", "P rows in Form 4/4A whose TRANS_FORM_TYPE is not '4'")
    add("p_dangling_footnote_ref",
        f"select count(*) from pfn_{q} where FOOTNOTE_TXT is null",
        "error", "footnote ids referenced by P rows that are missing in FOOTNOTES")
    add("footnote_html_entities",
        f"select count(*) from fn_{q} where "
        "regexp_matches(FOOTNOTE_TXT, '&(quot|amp|lt|gt|apos|#[0-9]+);')",
        "info", "FOOTNOTE_TXT rows containing escaped HTML/XML entities (e.g. &quot;)")
    add("footnote_empty",
        f"select count(*) from fn_{q} where FOOTNOTE_TXT is null or trim(FOOTNOTE_TXT) = ''",
        "warning", "FOOTNOTES rows with empty text")
    if q != QUARTERS[0]:
        add("aff10b5one_null",
            f"select count(*) from sub_{q} where DOCUMENT_TYPE in ('4','4/A') "
            "and AFF10B5ONE is null",
            "warning", "Form 4/4A with NULL AFF10B5ONE in a post-2023-04-01 quarter")
        add("aff10b5one_mixed_encoding",
            f"select count(distinct AFF10B5ONE) from sub_{q} where AFF10B5ONE is not null",
            "warning", "distinct non-null AFF10B5ONE encodings (expected 2 for a boolean)")
    return ev


# ----------------------------------------------------------------------------
# Deterministic sample
# ----------------------------------------------------------------------------


def _pick(
    con: duckdb.DuckDBPyConnection,
    q: str,
    case: str,
    where: str,
    n: int,
    chosen: set[str],
    extra_from: str = "",
    note: str = "",
) -> list[SampleItem]:
    """Pick n accessions ordered by md5(accession) (deterministic, not filer-agent biased)."""
    excl = ",".join(f"'{a}'" for a in chosen) or "''"
    aff = "s.AFF10B5ONE" if q != QUARTERS[0] else "null"
    rows = con.execute(
        f"""
        select distinct s.ACCESSION_NUMBER, s.ISSUERCIK, s.DOCUMENT_TYPE, o.n_owners,
               o.relationships, {aff} as aff, md5(s.ACCESSION_NUMBER) as h
        from sub_{q} s join owners_{q} o using (ACCESSION_NUMBER) {extra_from}
        where {where} and s.ACCESSION_NUMBER not in ({excl})
        order by h limit {n}
        """
    ).fetchall()
    items = [
        SampleItem(q, case, r[0], r[1], r[2], r[3], r[4], r[5], note) for r in rows
    ]
    chosen.update(i.accession_number for i in items)
    return items


def select_sample(con: duckdb.DuckDBPyConnection, events: list[QualityEvent]) -> list[SampleItem]:
    chosen: set[str] = set()
    out: list[SampleItem] = []
    has_p = "exists (select 1 from nd_{q} n where n.ACCESSION_NUMBER = s.ACCESSION_NUMBER " \
            "and n.TRANS_CODE = 'P')"

    def want(items: list[SampleItem], n: int, q: str, case: str) -> None:
        out.extend(items)
        if len(items) < n:
            events.append(QualityEvent(q, None, "warning", "sample_case_short",
                                       f"case {case}: wanted {n}, found {len(items)}"))

    for q in QUARTERS:
        hp = has_p.format(q=q)
        # a) single officer (CEO/CFO), standard: only P rows, no derivative rows, price > 0
        want(_pick(con, q, "a) P single Officer CEO/CFO", f"""
            s.DOCUMENT_TYPE = '4' and o.n_owner_rows = 1 and o.relationships = 'Officer'
            and regexp_matches(upper(o.titles),
                '(CHIEF EXECUTIVE|CHIEF FINANCIAL|\\bCEO\\b|\\bCFO\\b)')
            and {hp}
            and not exists (select 1 from nd_{q} n where n.ACCESSION_NUMBER = s.ACCESSION_NUMBER
                            and (n.TRANS_CODE <> 'P'
                                 or coalesce(try_cast(n.TRANS_PRICEPERSHARE as double),0) <= 0))
            and not exists (select 1 from dt_{q} d where d.ACCESSION_NUMBER = s.ACCESSION_NUMBER)
            """, 2, chosen), 2, q, "a")
        # b) joint filings with >= 3 distinct reporting owners and P
        want(_pick(con, q, "b) joint filing >=3 owners + P",
                   f"s.DOCUMENT_TYPE = '4' and o.n_owners >= 3 and {hp}", 2, chosen), 2, q, "b")
        # c) 4/A amendments with P
        want(_pick(con, q, "c) Form 4/A with P",
                   f"s.DOCUMENT_TYPE = '4/A' and {hp}", 2, chosen), 2, q, "c")
        # d) P with transaction/price footnotes containing keywords
        for kw, like in (
            ("weighted average", "%weighted average%"),
            ("private placement", "%private placement%"),
            ("10b5-1", "%10b5-1%"),
        ):
            want(_pick(con, q, f"d) P footnote '{kw}'", f"""
                s.DOCUMENT_TYPE = '4' and exists (
                    select 1 from pfn_{q} f where f.ACCESSION_NUMBER = s.ACCESSION_NUMBER
                    and lower(f.FOOTNOTE_TXT) like '{like}')
                """, 1, chosen), 1, q, f"d/{kw}")
        # f) only 10% owner (no Officer/Director/Other flags), single owner, P
        want(_pick(con, q, "f) P by 10% Owner only", f"""
            s.DOCUMENT_TYPE = '4' and o.n_owners = 1 and o.any_ten
            and not (o.any_dir or o.any_off or o.any_oth) and {hp}
            """, 2, chosen), 2, q, "f")

    # e) 2024Q2 only: one per raw AFF10B5ONE encoding; prefer filings with P.
    q = QUARTERS[1]
    hp = has_p.format(q=q)
    for raw in ("true", "1", "false", "0"):
        label = "on" if raw in ("true", "1") else "off"
        items = _pick(con, q, f"e) 10b5-1 flag {label} (raw '{raw}')",
                      f"s.DOCUMENT_TYPE = '4' and s.AFF10B5ONE = '{raw}' and {hp}", 1, chosen,
                      note="has P")
        if not items:
            items = _pick(con, q, f"e) 10b5-1 flag {label} (raw '{raw}')",
                          f"s.DOCUMENT_TYPE = '4' and s.AFF10B5ONE = '{raw}'", 1, chosen,
                          note="no P available with this encoding; non-P Form 4")
        want(items, 1, q, f"e/{raw}")
    return out


# ----------------------------------------------------------------------------
# Raw filing download + SGML header + embedded XML inspection
# ----------------------------------------------------------------------------

_HDR_PATTERNS = {
    "acceptance": re.compile(r"<ACCEPTANCE-DATETIME>\s*(\d{14})"),
    "submission_type": re.compile(r"^CONFORMED SUBMISSION TYPE:\s*(\S+)", re.M),
    "filed_as_of": re.compile(r"^FILED AS OF DATE:\s*(\d{8})", re.M),
}
_XML_BLOCK = re.compile(r"<XML>\s*(.*?)\s*</XML>", re.S | re.I)
_OWNER_BLOCK = re.compile(r"<reportingOwner>.*?</reportingOwner>", re.S)


def filing_url(issuer_cik: str, accession: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(issuer_cik)}/"
        f"{accession.replace('-', '')}/{accession}.txt"
    )


def parse_acceptance(raw: str) -> tuple[datetime, datetime]:
    """EDGAR ACCEPTANCE-DATETIME is YYYYMMDDHHMMSS in Eastern time (EDGAR server clock)."""
    naive = datetime.strptime(raw, "%Y%m%d%H%M%S")
    et = naive.replace(tzinfo=ET)
    return et, et.astimezone(UTC)


def element_text(el: etree._Element | None) -> str | None:
    if el is None:
        return None
    return "".join(el.itertext()).strip()


def inspect_filing(
    client: SecClient, item: SampleItem, events: list[QualityEvent]
) -> FilingInspection:
    url = filing_url(item.issuer_cik, item.accession_number)
    rel = f"filings/{int(item.issuer_cik):010d}/{item.accession_number}.txt"
    path = client.fetch(url, rel)
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    fi = FilingInspection(item, url, str(path.relative_to(PROJECT_ROOT)), len(raw), raw_text=text)
    acc = item.accession_number
    header = text.split("</SEC-HEADER>", 1)[0]

    m = _HDR_PATTERNS["acceptance"].search(header)
    if m:
        fi.acceptance_raw = m.group(1)
        fi.acceptance_et, fi.acceptance_utc = parse_acceptance(m.group(1))
    else:
        events.append(QualityEvent(item.quarter, acc, "error", "sgml_missing_acceptance",
                                   "ACCEPTANCE-DATETIME not found in SGML header"))
    if m := _HDR_PATTERNS["submission_type"].search(header):
        fi.submission_type = m.group(1)
    if m := _HDR_PATTERNS["filed_as_of"].search(header):
        fi.filed_as_of_date = m.group(1)
    fi.header_owner_blocks = len(re.findall(r"^REPORTING-OWNER:", header, re.M))

    if fi.submission_type and fi.submission_type != item.document_type:
        events.append(QualityEvent(item.quarter, acc, "warning", "type_mismatch_sgml_vs_dera",
                                   f"SGML={fi.submission_type} DERA={item.document_type}"))

    xm = _XML_BLOCK.search(text)
    if not xm:
        events.append(QualityEvent(item.quarter, acc, "error", "xml_block_missing",
                                   "no <XML>...</XML> block in submission"))
        return fi
    try:
        root = etree.fromstring(xm.group(1).encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        events.append(QualityEvent(item.quarter, acc, "error", "xml_syntax_error", str(exc)))
        return fi
    fi.xml_ok = True
    fi.xml_document_type = element_text(root.find("documentType"))
    fi.xml_owner_blocks = len(root.findall("reportingOwner"))
    aff = root.find("aff10b5One")
    fi.aff10b5one_present = aff is not None
    fi.aff10b5one_raw = element_text(aff) if aff is not None else None

    footnotes = {
        f.get("id"): element_text(f) for f in root.findall("footnotes/footnote")
    }
    p_rows = 0
    for tx in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = element_text(tx.find("transactionCoding/transactionCode"))
        if code != "P":
            continue
        p_rows += 1
        for ref in tx.iter("footnoteId"):
            fid = ref.get("id")
            parent = ref.getparent()
            fi.p_footnotes.append({
                "accession_number": acc,
                "footnote_id": fid or "",
                "referenced_from": parent.tag if parent is not None else "",
                "text": footnotes.get(fid) or "",
            })
            if fid not in footnotes:
                events.append(QualityEvent(item.quarter, acc, "error", "xml_dangling_footnote",
                                           f"footnoteId {fid} not defined in <footnotes>"))
    fi.xml_p_rows = p_rows

    if fi.xml_owner_blocks != item.dera_n_owners:
        events.append(QualityEvent(item.quarter, acc, "warning", "owner_count_xml_vs_dera",
                                   f"XML reportingOwner={fi.xml_owner_blocks} "
                                   f"DERA distinct owners={item.dera_n_owners}"))
    if item.quarter == QUARTERS[1] and not fi.aff10b5one_present:
        events.append(QualityEvent(item.quarter, acc, "warning", "aff10b5one_absent_2024",
                                   "post-2023-04-01 Form without <aff10b5One> element"))
    return fi


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        return ("" if v is None else str(v)).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)


def fence(text: str, lang: str = "") -> str:
    return f"```{lang}\n{text.rstrip()}\n```"


def head_lines(text: str, n: int) -> str:
    lines = text.splitlines()
    out = "\n".join(lines[:n])
    if len(lines) > n:
        out += f"\n[... TRUNCADO por el reporte: {len(lines) - n} líneas más en el archivo ...]"
    return out


def render_report(
    dera_meta: dict[str, dict[str, Any]],
    diff: dict[str, dict[str, list[str]]],
    aggs: dict[str, dict[str, Any]],
    events: list[QualityEvent],
    inspections: list[FilingInspection],
    stats: dict[str, Any],
) -> str:
    a, b = QUARTERS
    s: list[str] = []
    s.append("# Spike 01 — Realidad de SEC DERA Form 3/4/5 y filings EDGAR crudos\n")
    s.append(
        f"Generado automáticamente por `python -m insider_intel.edgar.spike` el "
        f"{stats['generated_at_utc']} (UTC). Todo número de este documento sale de los "
        "archivos descargados; nada fue editado a mano.\n"
    )
    s.append(
        "> **Holdout (CLAUDE.md §5):** 2024Q2 pertenece al período bloqueado 2023-2026. "
        "Aquí sólo se usa para inspección estructural (esquema, codificación de "
        "`aff10b5One`, conteos de filings). No se calcularon retornos, umbrales ni features.\n"
    )

    # 0. Sources
    s.append("## 0. Fuentes y reproducibilidad\n")
    s.append(md_table(
        ["Trimestre", "URL", "Bytes", "SHA-256"],
        [[q, m["url"], m["size_bytes"], m["sha256"]] for q, m in dera_meta.items()],
    ))
    s.append(
        "\n\nNota: la URL inicialmente indicada (`.../form-345-data-sets/<q>_form345.zip`) "
        "devolvió **HTTP 404** para ambos trimestres; la ruta vigente publicada en la página "
        "índice oficial es `.../insider-transactions-data-sets/`.\n"
    )
    s.append(
        f"Requests de red en esta ejecución: **{stats['network_requests']}**; "
        f"cache hits: **{stats['cache_hits']}** (rate limit 8 req/s).\n"
    )
    s.append("Contenido de los zips (archivo, bytes descomprimidos):\n")
    for q, m in dera_meta.items():
        s.append(f"- **{q}**: " + ", ".join(f"`{n}` ({sz:,})" for n, sz in m["members"]))
    s.append(
        "\nDiferencia a nivel de archivos: los metadatos/readme cambiaron de nombre "
        "(`insider_transactions_metadata.json` / `insider_transactions_readme.htm` en 2019Q2 vs "
        "`FORM_345_metadata.json` / `FORM_345_readme.htm` en 2024Q2). Los 8 TSV son los mismos.\n"
    )

    # 1. Schema diff
    s.append("## 1. Diff exacto de columnas DERA 2019Q2 vs 2024Q2\n")
    rows = []
    for t, d in diff.items():
        rows.append([t, len(d["common"]), ", ".join(d[f"only_{a}"]) or "—",
                     ", ".join(d[f"only_{b}"]) or "—", "sí" if d["order_changed"] else "no"])
    s.append(md_table(["Tabla", "Columnas comunes", f"Sólo {a}", f"Sólo {b}",
                       "Cambió el orden"], rows))
    s.append("\nColumnas completas (idénticas salvo lo indicado):\n")
    for t, d in diff.items():
        cols = d["common"] + d[f"only_{b}"]
        s.append(f"- `{t}`: " + ", ".join(f"`{c}`" for c in cols))
    s.append("")

    # 2. Aggregates
    s.append("## 2. Conteos agregados\n")
    s.append(
        "Definiciones: *compras P* = filas de `NONDERIV_TRANS` con `TRANS_CODE='P'` dentro de "
        "submissions `4` o `4/A` (las `P` de `DERIV_TRANS` se reportan aparte y nunca se suman). "
        "*Owners* = `RPTOWNERCIK` distintos por `ACCESSION_NUMBER`. Rol del comprador = unión "
        "de flags de **todos** los reporting owners del filing (categorías mutuamente "
        "excluyentes).\n"
    )
    keys = [
        ("Rango FILING_DATE", "filing_date_range"),
        ("Submissions totales (3/4/5 y enmiendas)", "submissions_total"),
        ("Filings Form 4", "form4_filings"),
        ("Filings Form 4/A", "form4a_filings"),
        ("Filas P no-derivadas (4 + 4/A)", "p_rows_nonderiv_form4_4a"),
        ("  · de ellas en Form 4", "p_rows_nonderiv_form4"),
        ("  · de ellas en Form 4/A", "p_rows_nonderiv_form4a"),
        ("Filas P no-derivadas (todas las formas)", "p_rows_nonderiv_all_forms"),
        ("Filas P derivadas (DERIV_TRANS, todas las formas)", "p_rows_deriv_all_forms"),
        ("Filings 4/4A con ≥1 P no-derivada", "p_filings_form4_4a"),
        ("Filings 4/4A con >1 reportingOwner", "form4_4a_multi_owner_n"),
        ("% filings 4/4A con >1 reportingOwner", "form4_4a_multi_owner_pct"),
        ("Filings 4/4A con ≥3 reportingOwners", "form4_4a_3plus_owner_n"),
        ("Filings 4/4A con P y >1 owner", "p_multi_owner_filings_n"),
        ("Filas P con ≥1 footnote de transacción/precio", "p_rows_with_any_transaction_footnote"),
    ]
    s.append(md_table(["Métrica", a, b], [[k, aggs[a][v], aggs[b][v]] for k, v in keys]))
    s.append("\n### 2.1 Rol del comprador en compras P (Form 4 + 4/A)\n")
    for q in QUARTERS:
        s.append(f"**{q}**\n")
        s.append(md_table(
            ["Rol", "Filas P", "% filas", "Filings", "% filings"],
            [[r["buyer_role"], r["p_rows"], r["p_rows_pct"], r["p_filings"], r["p_filings_pct"]]
             for r in aggs[q]["p_buyer_roles"]],
        ))
        s.append("")
    s.append("### 2.2 Footnotes de transacción/precio en compras P con palabras clave\n")
    s.append(md_table(
        ["Palabra clave", f"{a} filas P", f"{a} filings", f"{b} filas P", f"{b} filings"],
        [[k, aggs[a]["p_footnote_keyword_hits"][k]["p_rows"],
          aggs[a]["p_footnote_keyword_hits"][k]["filings"],
          aggs[b]["p_footnote_keyword_hits"][k]["p_rows"],
          aggs[b]["p_footnote_keyword_hits"][k]["filings"]] for k in FOOTNOTE_KEYWORDS],
    ))
    s.append("\n### 2.3 Concentración: top 5 emisores por filas P (Form 4 + 4/A)\n")
    for q in QUARTERS:
        s.append(f"**{q}**\n")
        s.append(md_table(
            ["ISSUERCIK", "Emisor", "Filas P", "% de filas P", "Filings"],
            [[r["issuer_cik"], r["issuer_name"], r["p_rows"], r["p_rows_pct"], r["p_filings"]]
             for r in aggs[q]["p_top_issuers"]],
        ))
        s.append("")
    s.append("\n### 2.4 Distribución de tipos de documento y códigos de transacción\n")
    for q in QUARTERS:
        s.append(f"- **{q}** DOCUMENT_TYPE: {aggs[q]['document_types']}")
        s.append(f"- **{q}** NONDERIV TRANS_CODE: {aggs[q]['nonderiv_trans_code_counts']}")
    s.append(f"- **{b}** `AFF10B5ONE` (todas las submissions): {aggs[b]['aff10b5one_values']}")
    s.append(f"- **{b}** `AFF10B5ONE` (filings 4/4A con P): "
             f"{aggs[b]['aff10b5one_values_form4_with_p']}\n")

    # 3. Data quality
    s.append("## 3. Anomalías y eventos de calidad (sin filtrar)\n")
    agg_ev = [e for e in events if e.accession_number is None]
    s.append(md_table(
        ["Trimestre", "Severidad", "Check", "Conteo", "Detalle"],
        [[e.quarter, e.severity, e.check, e.count, e.detail] for e in agg_ev],
    ))
    filing_ev = [e for e in events if e.accession_number is not None]
    s.append("\nEventos a nivel filing (muestra descargada):\n")
    if filing_ev:
        s.append(md_table(
            ["Trimestre", "Accession", "Severidad", "Check", "Detalle"],
            [[e.quarter, e.accession_number, e.severity, e.check, e.detail] for e in filing_ev],
        ))
    else:
        s.append("Ninguno.")
    s.append("")

    # 4. Sample table
    s.append("## 4. Muestra determinística descargada\n")
    s.append(
        "Selección: por caso, `ORDER BY md5(ACCESSION_NUMBER)` sin repetir accessions. "
        "Archivos completos `.txt` (SGML + XML) en `data/raw/filings/<issuer_cik>/`. "
        "`ACCEPTANCE-DATETIME` se interpreta como hora del Este (reloj de EDGAR) y se convierte "
        "con `zoneinfo('America/New_York')` → UTC.\n"
    )
    rows = []
    for fi in inspections:
        it = fi.item
        rows.append([
            it.accession_number, it.quarter, fi.submission_type, fi.filed_as_of_date,
            fi.acceptance_et.strftime("%Y-%m-%d %H:%M:%S %Z") if fi.acceptance_et else "N/A",
            fi.acceptance_utc.strftime("%Y-%m-%d %H:%M:%S") if fi.acceptance_utc else "N/A",
            f"{fi.xml_owner_blocks} (DERA {it.dera_n_owners}, SGML {fi.header_owner_blocks})",
            fi.xml_p_rows, it.case + (f" — {it.note}" if it.note else ""),
        ])
    s.append(md_table(
        ["Accession", "Q", "Tipo (SGML)", "FILED AS OF", "ACCEPTANCE (ET)", "ACCEPTANCE (UTC)",
         "Owners XML", "Filas P (XML)", "Caso borde"], rows,
    ))
    s.append("")

    # 5. Timing
    s.append("## 5. Reloj de observabilidad (τ = 0) sobre la muestra\n")
    timed = [fi for fi in inspections if fi.acceptance_et]
    n = len(timed)
    post_close = [fi for fi in timed if fi.acceptance_et.time() >= MARKET_CLOSE_ET]
    pre_open = [fi for fi in timed if fi.acceptance_et.time() < MARKET_OPEN_ET]
    post_22 = [fi for fi in timed if fi.acceptance_et.time() >= RULE_13A4_CUTOFF_ET]
    date_mismatch = [
        fi for fi in timed
        if fi.filed_as_of_date and fi.acceptance_et.strftime("%Y%m%d") != fi.filed_as_of_date
    ]
    s.append(md_table(["Medida", "Filings", "%"], [
        ["Con ACCEPTANCE-DATETIME", n, pct(n, len(inspections))],
        ["Aceptados ≥ 16:00 ET (post-cierre)", len(post_close), pct(len(post_close), n)],
        ["Aceptados < 09:30 ET (pre-apertura)", len(pre_open), pct(len(pre_open), n)],
        ["Aceptados ≥ 22:00 ET", len(post_22), pct(len(post_22), n)],
        ["FILED AS OF DATE ≠ fecha ET de aceptación", len(date_mismatch),
         pct(len(date_mismatch), n)],
    ]))
    for q in QUARTERS:
        tq = [fi for fi in timed if fi.item.quarter == q]
        pc = [fi for fi in tq if fi.acceptance_et.time() >= MARKET_CLOSE_ET]
        s.append(f"\n- {q}: {len(pc)}/{len(tq)} post-cierre ({pct(len(pc), len(tq))}%).")
    if date_mismatch:
        s.append("\nFilings cuya fecha de aceptación ET difiere de FILED AS OF DATE:\n")
        s.append(md_table(["Accession", "ACCEPTANCE (ET)", "FILED AS OF"], [
            [fi.item.accession_number, fi.acceptance_et.isoformat(), fi.filed_as_of_date]
            for fi in date_mismatch
        ]))
    s.append("")

    # 6. aff10b5One
    s.append("## 6. `<aff10b5One>` en el XML: 2024Q2 vs 2019Q2\n")
    rows = [[fi.item.quarter, fi.item.accession_number, fi.item.case,
             "presente" if fi.aff10b5one_present else "AUSENTE",
             repr(fi.aff10b5one_raw), repr(fi.item.dera_aff10b5one)]
            for fi in inspections if fi.xml_ok]
    s.append(md_table(["Q", "Accession", "Caso", "Tag", "Valor XML crudo", "DERA AFF10B5ONE"],
                      rows))
    for q in QUARTERS:
        xs = [fi for fi in inspections if fi.xml_ok and fi.item.quarter == q]
        pres = sum(1 for fi in xs if fi.aff10b5one_present)
        s.append(f"\n- {q}: tag presente en {pres}/{len(xs)} XML.")
    e_items = [fi for fi in inspections if fi.item.case.startswith("e)") and fi.xml_ok]
    if e_items:
        fi = e_items[0]
        m = re.search(r".{0,200}<aff10b5One>.*?</aff10b5One>.{0,120}", _XML_BLOCK.search(
            fi.raw_text).group(1), re.S)
        if m:
            s.append(f"\nExtracto crudo ({fi.item.accession_number}):\n")
            s.append(fence(m.group(0), "xml"))
    s.append("")

    # 7. Joint filing
    s.append("## 7. Estructura de `<reportingOwner>` en un joint filing (extracto crudo)\n")
    joint = [fi for fi in inspections if fi.item.case.startswith("b)") and fi.xml_ok]
    if joint:
        fi = max(joint, key=lambda f: f.xml_owner_blocks or 0)
        blocks = _OWNER_BLOCK.findall(fi.raw_text)
        s.append(
            f"Accession `{fi.item.accession_number}` ({fi.item.quarter}), "
            f"{len(blocks)} bloques `<reportingOwner>` en el XML; DERA relationships: "
            f"`{fi.item.dera_relationships}`. URL: {fi.url}\n"
        )
        s.append(fence("\n".join(blocks), "xml"))
        hdr = fi.raw_text.split("</SEC-HEADER>", 1)[0]
        s.append("\nMismo filing, encabezado SGML (crudo):\n")
        s.append(fence(head_lines(hdr, 120)))
    s.append("")

    # 8. 4/A
    s.append("## 8. Extracto crudo de un Form 4/A\n")
    amend = [fi for fi in inspections if fi.item.case.startswith("c)") and fi.xml_ok]
    if amend:
        fi = amend[0]
        s.append(f"Accession `{fi.item.accession_number}` ({fi.item.quarter}). URL: {fi.url}\n")
        hdr = fi.raw_text.split("</SEC-HEADER>", 1)[0]
        s.append("Encabezado SGML:\n")
        s.append(fence(head_lines(hdr, 60)))
        s.append("\nXML embebido:\n")
        s.append(fence(head_lines(_XML_BLOCK.search(fi.raw_text).group(1), 140), "xml"))
    s.append("")

    # 9. Footnotes
    s.append("## 9. Texto literal de 5 footnotes reales de compras P\n")
    s.append(
        "Tomados del XML de la muestra (footnotes referenciados desde un "
        "`<nonDerivativeTransaction>` con `transactionCode` = P), priorizando los filings del "
        "caso d); texto completo vía `itertext()`, sin edición.\n"
    )
    picked: list[dict[str, str]] = []
    seen: set[str] = set()
    ordered = sorted(inspections, key=lambda f: (not f.item.case.startswith("d)"),))
    per_filing: set[str] = set()
    for fi in ordered:
        for fn in fi.p_footnotes:
            if len(picked) >= 5:
                break
            if fn["text"] and fn["text"] not in seen and fn["accession_number"] not in per_filing:
                picked.append(fn)
                seen.add(fn["text"])
                per_filing.add(fn["accession_number"])
    for i, fn in enumerate(picked, 1):
        s.append(f"**{i}. `{fn['accession_number']}` — footnote `{fn['footnote_id']}` "
                 f"(referenciado desde `<{fn['referenced_from']}>`)**\n")
        s.append(fence(fn["text"]))
        s.append("")
    if len(picked) < 5:
        s.append(f"Sólo se encontraron {len(picked)} footnotes distintos de compras P.\n")
    return "\n".join(s) + "\n"


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------


def jsonable(o: Any) -> Any:
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, tuple):
        return list(o)
    raise TypeError(type(o))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    events: list[QualityEvent] = []
    con = duckdb.connect()
    with SecClient() as client:
        log.info("== 1. DERA download (cache-first)")
        dera_meta = download_dera(client)
        log.info("== 2. Extract + register DuckDB views")
        for q in QUARTERS:
            register_views(con, q, events)
        log.info("== 3. Schema diff")
        diff = schema_diff(con)
        for t, d in diff.items():
            log.info("%-15s only %s=%s only %s=%s", t, QUARTERS[0], d[f"only_{QUARTERS[0]}"],
                     QUARTERS[1], d[f"only_{QUARTERS[1]}"])
        log.info("== 4. Aggregates + anomalies")
        aggs = {q: aggregates(con, q) for q in QUARTERS}
        for q in QUARTERS:
            events.extend(anomalies(con, q))
        log.info("== 5. Deterministic sample")
        sample = select_sample(con, events)
        for it in sample:
            log.info("sample %s %s %s owners=%s", it.quarter, it.accession_number, it.case,
                     it.dera_n_owners)
        log.info("== 6. Raw filings: download + SGML/XML inspection (%d filings)", len(sample))
        inspections = [inspect_filing(client, it, events) for it in sample]
        stats = {
            "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
            "network_requests": client.network_requests,
            "cache_hits": client.cache_hits,
        }

    log.info("== 7. Report")
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        render_report(dera_meta, diff, aggs, events, inspections, stats), encoding="utf-8"
    )
    out_dir = PROCESSED_DIR / "spike_01"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "stats": stats,
        "dera": dera_meta,
        "schema_diff": diff,
        "aggregates": aggs,
        "quality_events": [asdict(e) for e in events],
        "sample": [
            {k: v for k, v in asdict(fi).items() if k not in ("raw_text",)}
            for fi in inspections
        ],
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, default=jsonable, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    n_err = sum(1 for e in events if e.severity == "error" and (e.count is None or e.count))
    n_warn = sum(1 for e in events if e.severity == "warning")
    log.info("report: %s | summary: %s", REPORT_PATH, out_dir / "summary.json")
    log.info("quality events: %d errors, %d warnings, %d total", n_err, n_warn, len(events))
    log.info("network requests=%d cache hits=%d", stats["network_requests"], stats["cache_hits"])


if __name__ == "__main__":
    main()
