"""Definitive Form 4 / 4/A parser: SGML envelope + ownership XML -> typed collections.

Output (``Form4Filing``): ``filing`` metadata, ``owners``, ``nonderiv_transactions``,
``deriv_transactions`` (strictly separate, never summed together) and ``quality_events``.

Design rules (CLAUDE.md §4.3-§4.5, §5, §6):
- Values are kept as-filed (Decimal for amounts, raw strings for codes); hygiene
  conditions become explicit flags, never row deletions or zero-filling.
- Booleans are normalised strictly: {'1','true'} -> True, {'0','false'} -> False,
  empty/absent -> None, anything else -> None + ``unexpected_boolean`` event.
- Every transaction carries the ordered union of all footnoteIds referenced anywhere inside
  it, their ``html.unescape``d texts, and deterministic footnote flags (v0).
- The parser never raises on bad data; problems surface as QualityEvents.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from lxml import etree

from insider_intel.parsers.footnote_flags import FootnoteFlags, compute_flags
from insider_intel.parsers.quality import QualityEvent, Severity
from insider_intel.parsers.sgml import SgmlSubmission, parse_sgml

PARSER_VERSION = "form4-0.1.0"
REGIME_CUTOFF = date(2023, 4, 1)  # aff10b5One checkbox mandatory from this filing date
LATE_FILING_DAYS = 365
SUPPORTED_DOCUMENT_TYPES = frozenset({"4", "4/A"})
OFFICIAL_TRANSACTION_CODES = frozenset("PSVADFIMCEHOXGLWZJKU")

RoleBucket = Literal[
    "officer_director", "ten_percent_and_insider", "ten_percent_only", "other_only", "unknown"
]
_TRUE = frozenset({"1", "true"})
_FALSE = frozenset({"0", "false"})
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(.*)$")


# ----------------------------------------------------------------------------
# Data model
# ----------------------------------------------------------------------------


@dataclass
class FilingMeta:
    accession_number: str | None
    source: str | None
    parser_version: str
    schema_version: str | None
    document_type: str | None
    period_of_report: date | None
    date_of_original_submission: date | None
    issuer_cik: str | None
    issuer_name: str | None
    issuer_trading_symbol: str | None
    not_subject_sec16: bool | None
    aff_10b5_one: bool | None
    aff_10b5_one_raw: str | None
    aff_10b5_one_present: bool
    regulatory_regime: Literal["pre_2023_04", "post_2023_04"] | None
    remarks: str | None
    # SGML envelope
    conformed_submission_type: str | None
    filed_as_of_date: date | None
    conformed_period_of_report: date | None
    acceptance_datetime_raw: str | None
    acceptance_datetime_et: object | None
    acceptance_datetime_utc: object | None
    is_after_market_close_et: bool | None
    sec_file_numbers: list[str]
    is_investment_company_or_bdc: bool
    # derived
    filing_reference_date: date | None
    filing_role_bucket: RoleBucket
    n_owners: int
    n_nonderiv_holdings: int
    n_deriv_holdings: int
    footnotes: dict[str, str]

    @property
    def filing_aff_10b5_one(self) -> bool | None:
        """Filing-level <aff10b5One> checkbox (tri-state), NOT a footnote mention."""
        return self.aff_10b5_one


@dataclass
class Owner:
    accession_number: str | None
    owner_index: int
    owner_cik: str | None
    owner_name: str | None
    is_director: bool | None
    is_officer: bool | None
    is_ten_percent_owner: bool | None
    is_other: bool | None
    officer_title: str | None
    other_text: str | None
    owner_role_bucket: RoleBucket


@dataclass
class _TxBase:
    accession_number: str | None
    line_number: int
    security_title: str | None
    transaction_date: date | None
    deemed_execution_date: date | None
    transaction_form_type: str | None
    transaction_code: str | None
    equity_swap_involved: bool | None
    timeliness: str | None
    shares: Decimal | None
    price_per_share: Decimal | None
    acquired_disposed_code: str | None
    shares_owned_following: Decimal | None
    value_owned_following: Decimal | None
    direct_or_indirect: str | None
    nature_of_ownership: str | None
    footnote_ids: list[str]  # union (transaction + post-holding), kept for compatibility
    footnote_refs: list[tuple[str, str]]  # (referencing element tag, footnote id)
    footnote_texts: list[str]
    transaction_footnote_ids: list[str]  # refs outside <postTransactionAmounts>
    transaction_footnote_texts: list[str]
    post_holding_footnote_ids: list[str]  # refs inside <postTransactionAmounts>
    post_holding_footnote_texts: list[str]


@dataclass
class NonDerivTransaction(_TxBase):
    is_acquisition: bool | None = None
    has_valid_positive_price: bool = False
    has_valid_positive_shares: bool = False
    filing_lag_days: int | None = None
    is_late_filing_gt_365d: bool | None = None
    is_investment_company_or_bdc: bool = False
    filing_role_bucket: RoleBucket = "unknown"
    shares_ratio_post: float | None = None
    is_initial_position: bool | None = None
    is_fractional_shares: bool | None = None
    flags: FootnoteFlags = field(default_factory=FootnoteFlags)

    @property
    def tx_fn_mentions_10b5_1(self) -> bool:
        """10b5-1 mentioned in this transaction's footnotes (NOT the filing checkbox)."""
        return self.flags.fn_mentions_10b5_1


@dataclass
class DerivTransaction(_TxBase):
    conversion_or_exercise_price: Decimal | None = None
    transaction_total_value: Decimal | None = None
    exercise_date: date | None = None
    expiration_date: date | None = None
    underlying_security_title: str | None = None
    underlying_security_shares: Decimal | None = None
    underlying_security_value: Decimal | None = None


@dataclass
class Form4Filing:
    filing: FilingMeta
    owners: list[Owner]
    nonderiv_transactions: list[NonDerivTransaction]
    deriv_transactions: list[DerivTransaction]
    quality_events: list[QualityEvent]
    xml_ok: bool


# ----------------------------------------------------------------------------
# Normalisation helpers
# ----------------------------------------------------------------------------


def normalize_bool(raw: str | None) -> tuple[bool | None, bool]:
    """Return (value, is_unexpected). Strict: only '1'/'true'/'0'/'false' (case-insensitive)."""
    if raw is None:
        return None, False
    s = raw.strip().lower()
    if s == "":
        return None, False
    if s in _TRUE:
        return True, False
    if s in _FALSE:
        return False, False
    return None, True


def normalize_cik(raw: str | None) -> str | None:
    if raw is None:
        return None
    s = raw.strip()
    if not s.isdigit() or len(s) > 10:
        return None
    return s.zfill(10)


def role_bucket(
    is_director: bool | None,
    is_officer: bool | None,
    is_ten: bool | None,
    is_other: bool | None,
) -> RoleBucket:
    insider = bool(is_director) or bool(is_officer)
    if insider and is_ten:
        return "ten_percent_and_insider"
    if insider:
        return "officer_director"
    if is_ten:
        return "ten_percent_only"  # 'Other' alongside 10% is subsumed by the 10% flag
    if is_other:
        return "other_only"
    return "unknown"


def _text(el: etree._Element | None) -> str | None:
    if el is None:
        return None
    t = "".join(el.itertext()).strip()
    return t or None


def _value(el: etree._Element | None) -> str | None:
    """Text of ``<value>`` child when present, else the element's own text."""
    if el is None:
        return None
    v = el.find("value")
    if v is not None:
        return _text(v)
    return (el.text or "").strip() or None


# ----------------------------------------------------------------------------
# Parser
# ----------------------------------------------------------------------------


class _Ctx:
    def __init__(self, accession: str | None) -> None:
        self.accession = accession
        self.events: list[QualityEvent] = []

    def add(self, severity: Severity, code: str, fld: str | None, msg: str) -> None:
        self.events.append(QualityEvent(self.accession, severity, code, fld, msg))

    def boolean(self, raw: str | None, fld: str) -> bool | None:
        val, unexpected = normalize_bool(raw)
        if unexpected:
            self.add("warning", "unexpected_boolean", fld, f"unexpected boolean literal {raw!r}")
        return val

    def decimal(self, raw: str | None, fld: str) -> Decimal | None:
        if raw is None:
            return None
        try:
            d = Decimal(raw.replace(",", "").strip())
        except InvalidOperation:
            self.add("error", "non_numeric", fld, f"non-numeric value {raw!r}")
            return None
        if not d.is_finite():
            self.add("error", "non_numeric", fld, f"non-finite value {raw!r}")
            return None
        return d

    def date_(self, raw: str | None, fld: str) -> date | None:
        if raw is None:
            return None
        m = _DATE_RE.match(raw.strip())
        if not m:
            self.add("error", "bad_date", fld, f"unparseable date {raw!r}")
            return None
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            self.add("error", "bad_date", fld, f"invalid calendar date {raw!r}")
            return None
        if m.group(2).strip():
            self.add("info", "date_with_suffix", fld,
                     f"date carries suffix {raw!r}; kept date part")
        return d


@dataclass
class _Refs:
    ids: list[str] = field(default_factory=list)
    refs: list[tuple[str, str]] = field(default_factory=list)
    transaction_ids: list[str] = field(default_factory=list)
    post_holding_ids: list[str] = field(default_factory=list)


def _footnote_refs(el: etree._Element) -> _Refs:
    """Ordered, de-duplicated footnote ids of a transaction, split by scope.

    Post-holding = referenced from inside <postTransactionAmounts>; everything else
    (securityTitle, dates, coding, timeliness, amounts, ownershipNature, derivative-specific
    elements) is transaction scope.
    """
    out = _Refs()
    for ref in el.iter("footnoteId"):
        fid = (ref.get("id") or "").strip()
        parent = ref.getparent()
        out.refs.append((parent.tag if parent is not None else "", fid))
        if not fid:
            continue
        in_post = any(a.tag == "postTransactionAmounts" for a in _ancestors_until(ref, el))
        bucket = out.post_holding_ids if in_post else out.transaction_ids
        if fid not in bucket:
            bucket.append(fid)
        if fid not in out.ids:
            out.ids.append(fid)
    return out


def _ancestors_until(node: etree._Element, stop: etree._Element) -> list[etree._Element]:
    out = []
    for a in node.iterancestors():
        if a is stop:
            break
        out.append(a)
    return out


def _parse_tx_common(
    ctx: _Ctx, tx: etree._Element, line: int, kind: str, footnotes: dict[str, str]
) -> dict:
    p = f"{kind}[{line}]"
    r = _footnote_refs(tx)
    ids = r.ids
    for fid in ids:
        if fid not in footnotes:
            ctx.add("error", "footnote_orphan_reference", f"{p}.footnoteId",
                    f"footnoteId {fid!r} referenced but not defined in <footnotes>")
    code = _value(tx.find("transactionCoding/transactionCode"))
    if code is None:
        ctx.add("error", "transaction_code_missing", f"{p}.transactionCode", "missing code")
    elif code not in OFFICIAL_TRANSACTION_CODES:
        ctx.add("error", "unknown_transaction_code", f"{p}.transactionCode",
                f"code {code!r} not among the 20 official SEC codes")
    tdate = ctx.date_(_value(tx.find("transactionDate")), f"{p}.transactionDate")
    if tdate is None:
        ctx.add("error", "transaction_date_missing", f"{p}.transactionDate",
                "transaction date missing or unparseable")
    return {
        "accession_number": ctx.accession,
        "line_number": line,
        "security_title": _value(tx.find("securityTitle")),
        "transaction_date": tdate,
        "deemed_execution_date": ctx.date_(
            _value(tx.find("deemedExecutionDate")), f"{p}.deemedExecutionDate"),
        "transaction_form_type": _value(tx.find("transactionCoding/transactionFormType")),
        "transaction_code": code,
        "equity_swap_involved": ctx.boolean(
            _value(tx.find("transactionCoding/equitySwapInvolved")), f"{p}.equitySwapInvolved"),
        "timeliness": _value(tx.find("transactionTimeliness")),
        "shares": ctx.decimal(
            _value(tx.find("transactionAmounts/transactionShares")), f"{p}.transactionShares"),
        "price_per_share": ctx.decimal(
            _value(tx.find("transactionAmounts/transactionPricePerShare")),
            f"{p}.transactionPricePerShare"),
        "acquired_disposed_code": _value(
            tx.find("transactionAmounts/transactionAcquiredDisposedCode")),
        "shares_owned_following": ctx.decimal(
            _value(tx.find("postTransactionAmounts/sharesOwnedFollowingTransaction")),
            f"{p}.sharesOwnedFollowingTransaction"),
        "value_owned_following": ctx.decimal(
            _value(tx.find("postTransactionAmounts/valueOwnedFollowingTransaction")),
            f"{p}.valueOwnedFollowingTransaction"),
        "direct_or_indirect": _value(tx.find("ownershipNature/directOrIndirectOwnership")),
        "nature_of_ownership": _value(tx.find("ownershipNature/natureOfOwnership")),
        "footnote_ids": ids,
        "footnote_refs": r.refs,
        "footnote_texts": [footnotes[f] for f in ids if f in footnotes],
        "transaction_footnote_ids": r.transaction_ids,
        "transaction_footnote_texts": [footnotes[f] for f in r.transaction_ids if f in footnotes],
        "post_holding_footnote_ids": r.post_holding_ids,
        "post_holding_footnote_texts": [
            footnotes[f] for f in r.post_holding_ids if f in footnotes],
    }


def _hygiene(
    ctx: _Ctx, tx: NonDerivTransaction, meta: FilingMeta, base_doc_type: str | None
) -> None:
    p = f"nonDerivativeTransaction[{tx.line_number}]"
    tx.is_acquisition = (
        None if tx.acquired_disposed_code is None else tx.acquired_disposed_code == "A"
    )
    tx.has_valid_positive_price = tx.price_per_share is not None and tx.price_per_share > 0
    tx.has_valid_positive_shares = tx.shares is not None and tx.shares > 0
    # Fractional share counts are typical of plan/DRIP/payroll purchases (York Water, Isabella,
    # ACNB in docs/smoke_l4_inspection.md). Exact Decimal test: "100.0" -> False.
    tx.is_fractional_shares = (
        None if tx.shares is None else tx.shares != tx.shares.to_integral_value()
    )
    tx.is_investment_company_or_bdc = meta.is_investment_company_or_bdc
    tx.filing_role_bucket = meta.filing_role_bucket
    ref = meta.filing_reference_date
    if ref and tx.transaction_date:
        tx.filing_lag_days = (ref - tx.transaction_date).days
        tx.is_late_filing_gt_365d = tx.filing_lag_days > LATE_FILING_DAYS
        if tx.filing_lag_days < 0:
            ctx.add("warning", "transaction_date_after_filing", f"{p}.transactionDate",
                    f"transaction {tx.transaction_date} after filing reference date {ref}")
        elif tx.is_late_filing_gt_365d:
            ctx.add("warning", "late_filing_gt_365d", f"{p}.transactionDate",
                    f"transaction {tx.transaction_date} is {tx.filing_lag_days} days before "
                    f"filing {ref}")
    sof, sh = tx.shares_owned_following, tx.shares
    # Ratio and initial-position only describe acquisitions: for dispositions (e.g. code P
    # with D, 0001209191-19-026088) shares/shares_after has a different meaning.
    if tx.is_acquisition is False:
        tx.shares_ratio_post, tx.is_initial_position = None, False
    elif tx.is_acquisition is True and sof is not None and sh is not None:
        if sh > 0 and sof >= sh:
            tx.shares_ratio_post = float(sh / sof)
        tx.is_initial_position = sof == sh
    if (
        tx.transaction_form_type and base_doc_type
        and tx.transaction_form_type != base_doc_type
    ):
        ctx.add("info", "transaction_form_type_mismatch", f"{p}.transactionFormType",
                f"transactionFormType {tx.transaction_form_type!r} in a {base_doc_type} filing")

    if tx.transaction_code != "P":
        return
    if tx.price_per_share is None:
        has_fn = any(tag == "transactionPricePerShare" for tag, _ in tx.footnote_refs)
        ctx.add("warning", "p_price_null", f"{p}.transactionPricePerShare",
                "P transaction without price" + (" (price footnote present)" if has_fn else ""))
    elif tx.price_per_share == 0:
        ctx.add("warning", "p_price_zero", f"{p}.transactionPricePerShare",
                "P transaction with price 0")
    elif tx.price_per_share < 0:
        ctx.add("error", "p_price_negative", f"{p}.transactionPricePerShare",
                f"P transaction with negative price {tx.price_per_share}")
    if not tx.has_valid_positive_shares:
        ctx.add("warning", "p_shares_null_or_non_positive", f"{p}.transactionShares",
                f"P transaction shares={tx.shares}")
    if tx.is_acquisition is not True:
        ctx.add("warning", "p_not_acquisition", f"{p}.transactionAcquiredDisposedCode",
                f"P transaction with acquiredDisposedCode={tx.acquired_disposed_code!r}")
    if sof is None:
        ctx.add("warning", "p_shares_after_null", f"{p}.sharesOwnedFollowingTransaction",
                "P transaction without shares owned following (ratio undefined)")
    elif sh is not None and sh > 0 and sof < sh:
        ctx.add("warning", "shares_after_lt_shares", f"{p}.sharesOwnedFollowingTransaction",
                f"shares owned following {sof} < shares {sh} (ratio left undefined)")


def _empty_meta(sg: SgmlSubmission, source: str | None) -> FilingMeta:
    return FilingMeta(
        accession_number=sg.accession_number, source=source, parser_version=PARSER_VERSION,
        schema_version=None, document_type=None, period_of_report=None,
        date_of_original_submission=None, issuer_cik=None, issuer_name=None,
        issuer_trading_symbol=None, not_subject_sec16=None, aff_10b5_one=None,
        aff_10b5_one_raw=None, aff_10b5_one_present=False, regulatory_regime=None, remarks=None,
        conformed_submission_type=sg.conformed_submission_type,
        filed_as_of_date=sg.filed_as_of_date,
        conformed_period_of_report=sg.conformed_period_of_report,
        acceptance_datetime_raw=sg.acceptance_datetime_raw,
        acceptance_datetime_et=sg.acceptance_datetime_et,
        acceptance_datetime_utc=sg.acceptance_datetime_utc,
        is_after_market_close_et=sg.is_after_market_close_et,
        sec_file_numbers=list(sg.sec_file_numbers),
        is_investment_company_or_bdc=sg.is_investment_company_or_bdc,
        filing_reference_date=(
            sg.acceptance_datetime_et.date() if sg.acceptance_datetime_et else sg.filed_as_of_date
        ),
        filing_role_bucket="unknown", n_owners=0, n_nonderiv_holdings=0, n_deriv_holdings=0,
        footnotes={},
    )


def parse_submission(text: str, source: str | None = None) -> Form4Filing:
    """Parse a full EDGAR submission (.txt). Never raises on malformed filings."""
    sg = parse_sgml(text)
    ctx = _Ctx(sg.accession_number)
    ctx.events.extend(sg.quality_events)
    meta = _empty_meta(sg, source)
    result = Form4Filing(meta, [], [], [], ctx.events, xml_ok=False)
    if sg.xml_text is None:
        return result
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
        root = etree.fromstring(sg.xml_text.encode("utf-8"), parser)
    except etree.XMLSyntaxError as exc:
        ctx.add("error", "xml_syntax_error", "ownershipDocument", str(exc))
        return result
    result.xml_ok = True
    _fill(ctx, root, meta, result)
    return result


def _fill(ctx: _Ctx, root: etree._Element, meta: FilingMeta, result: Form4Filing) -> None:
    meta.schema_version = _text(root.find("schemaVersion"))
    meta.document_type = _text(root.find("documentType"))
    if meta.document_type not in SUPPORTED_DOCUMENT_TYPES:
        ctx.add("warning", "unexpected_document_type", "documentType",
                f"documentType {meta.document_type!r} is not 4 or 4/A")
    if (
        meta.conformed_submission_type and meta.document_type
        and meta.conformed_submission_type != meta.document_type
    ):
        ctx.add("warning", "sgml_xml_type_mismatch", "documentType",
                f"SGML {meta.conformed_submission_type!r} vs XML {meta.document_type!r}")
    meta.period_of_report = ctx.date_(_text(root.find("periodOfReport")), "periodOfReport")
    meta.date_of_original_submission = ctx.date_(
        _text(root.find("dateOfOriginalSubmission")), "dateOfOriginalSubmission")
    if meta.document_type == "4/A" and meta.date_of_original_submission is None:
        ctx.add("warning", "amendment_missing_original_date", "dateOfOriginalSubmission",
                "4/A without dateOfOriginalSubmission")
    meta.not_subject_sec16 = ctx.boolean(
        _text(root.find("notSubjectToSection16")), "notSubjectToSection16")
    raw_issuer_cik = _text(root.find("issuer/issuerCik"))
    meta.issuer_cik = normalize_cik(raw_issuer_cik)
    if meta.issuer_cik is None:
        ctx.add("error", "issuer_cik_invalid", "issuer/issuerCik",
                f"missing or invalid issuerCik {raw_issuer_cik!r}")
    meta.issuer_name = _text(root.find("issuer/issuerName"))
    meta.issuer_trading_symbol = _text(root.find("issuer/issuerTradingSymbol"))
    raw_remarks = _text(root.find("remarks"))
    meta.remarks = html.unescape(raw_remarks) if raw_remarks else None

    aff_el = root.find("aff10b5One")
    meta.aff_10b5_one_present = aff_el is not None
    meta.aff_10b5_one_raw = _text(aff_el)
    meta.aff_10b5_one = ctx.boolean(meta.aff_10b5_one_raw, "aff10b5One")
    ref = meta.filing_reference_date
    if ref is None:
        ctx.add("warning", "regime_undetermined", "aff10b5One",
                "no filing date available to determine the 10b5-1 regime")
    else:
        meta.regulatory_regime = "post_2023_04" if ref >= REGIME_CUTOFF else "pre_2023_04"
        if meta.regulatory_regime == "post_2023_04" and meta.aff_10b5_one is None:
            ctx.add("warning", "aff10b5one_missing_post_regime", "aff10b5One",
                    f"filed {ref} (>= {REGIME_CUTOFF}) without a valid <aff10b5One> "
                    f"(raw={meta.aff_10b5_one_raw!r})")
        if meta.regulatory_regime == "pre_2023_04" and meta.aff_10b5_one_present:
            ctx.add("info", "aff10b5one_present_pre_regime", "aff10b5One",
                    f"<aff10b5One> present in a filing dated {ref}")

    # Footnotes (unescaped) -------------------------------------------------
    footnotes: dict[str, str] = {}
    for fn in root.findall("footnotes/footnote"):
        fid = (fn.get("id") or "").strip()
        raw = "".join(fn.itertext()).strip()
        txt = html.unescape(raw)
        if txt != raw:
            ctx.add("info", "html_entities_unescaped", f"footnote[{fid}]",
                    "footnote text contained HTML entities; html.unescape applied")
        if not fid:
            ctx.add("error", "footnote_without_id", "footnotes", f"footnote without id: {txt!r}")
            continue
        if fid in footnotes:
            ctx.add("warning", "footnote_duplicate_id", f"footnote[{fid}]",
                    "duplicate footnote id; first kept")
            continue
        if not txt:
            ctx.add("warning", "footnote_empty", f"footnote[{fid}]", "empty footnote text")
        footnotes[fid] = txt
    meta.footnotes = footnotes
    referenced = {(r.get("id") or "").strip() for r in root.iter("footnoteId")}
    for fid in footnotes:
        if fid not in referenced:
            ctx.add("info", "footnote_unreferenced", f"footnote[{fid}]",
                    "footnote defined but never referenced")

    # Owners -----------------------------------------------------------------
    seen_ciks: set[str] = set()
    for i, ro in enumerate(root.findall("reportingOwner"), 1):
        p = f"reportingOwner[{i}]"
        raw_cik = _text(ro.find("reportingOwnerId/rptOwnerCik"))
        cik = normalize_cik(raw_cik)
        if cik is None:
            ctx.add("error", "owner_cik_invalid", f"{p}.rptOwnerCik", f"invalid {raw_cik!r}")
        elif cik in seen_ciks:
            ctx.add("warning", "owner_duplicate_cik", f"{p}.rptOwnerCik", f"duplicate {cik}")
        else:
            seen_ciks.add(cik)
        rel = ro.find("reportingOwnerRelationship")
        flags = {
            tag: ctx.boolean(_text(rel.find(tag)) if rel is not None else None, f"{p}.{tag}")
            for tag in ("isDirector", "isOfficer", "isTenPercentOwner", "isOther")
        }
        owner = Owner(
            accession_number=ctx.accession, owner_index=i, owner_cik=cik,
            owner_name=_text(ro.find("reportingOwnerId/rptOwnerName")),
            is_director=flags["isDirector"], is_officer=flags["isOfficer"],
            is_ten_percent_owner=flags["isTenPercentOwner"], is_other=flags["isOther"],
            officer_title=_text(rel.find("officerTitle")) if rel is not None else None,
            other_text=_text(rel.find("otherText")) if rel is not None else None,
            owner_role_bucket=role_bucket(*flags.values()),
        )
        if owner.owner_role_bucket == "unknown":
            ctx.add("warning", "owner_no_role", f"{p}.reportingOwnerRelationship",
                    "no relationship flag is true")
        if owner.is_officer and not owner.officer_title:
            ctx.add("info", "officer_without_title", f"{p}.officerTitle",
                    "isOfficer true but officerTitle empty")
        result.owners.append(owner)
    meta.n_owners = len(result.owners)
    if not result.owners:
        ctx.add("error", "no_reporting_owner", "reportingOwner", "no <reportingOwner> in XML")
    meta.filing_role_bucket = role_bucket(
        any(o.is_director for o in result.owners),
        any(o.is_officer for o in result.owners),
        any(o.is_ten_percent_owner for o in result.owners),
        any(o.is_other for o in result.owners),
    )
    meta.n_nonderiv_holdings = len(root.findall("nonDerivativeTable/nonDerivativeHolding"))
    meta.n_deriv_holdings = len(root.findall("derivativeTable/derivativeHolding"))

    base_doc_type = (meta.document_type or "").split("/")[0] or None

    # Non-derivative transactions -------------------------------------------
    for i, tx_el in enumerate(root.findall("nonDerivativeTable/nonDerivativeTransaction"), 1):
        tx = NonDerivTransaction(
            **_parse_tx_common(ctx, tx_el, i, "nonDerivativeTransaction", footnotes)
        )
        _hygiene(ctx, tx, meta, base_doc_type)
        tx.flags = compute_flags(
            [(f, footnotes[f]) for f in tx.transaction_footnote_ids if f in footnotes],
            [(f, footnotes[f]) for f in tx.post_holding_footnote_ids if f in footnotes],
            meta.remarks, meta.document_type,
        )
        result.nonderiv_transactions.append(tx)

    # Derivative transactions (never mixed with non-derivative) -------------
    for i, tx_el in enumerate(root.findall("derivativeTable/derivativeTransaction"), 1):
        p = f"derivativeTransaction[{i}]"
        common = _parse_tx_common(ctx, tx_el, i, "derivativeTransaction", footnotes)
        dtx = DerivTransaction(
            **common,
            conversion_or_exercise_price=ctx.decimal(
                _value(tx_el.find("conversionOrExercisePrice")), f"{p}.conversionOrExercisePrice"),
            transaction_total_value=ctx.decimal(
                _value(tx_el.find("transactionAmounts/transactionTotalValue")),
                f"{p}.transactionTotalValue"),
            exercise_date=ctx.date_(_value(tx_el.find("exerciseDate")), f"{p}.exerciseDate"),
            expiration_date=ctx.date_(
                _value(tx_el.find("expirationDate")), f"{p}.expirationDate"),
            underlying_security_title=_value(
                tx_el.find("underlyingSecurity/underlyingSecurityTitle")),
            underlying_security_shares=ctx.decimal(
                _value(tx_el.find("underlyingSecurity/underlyingSecurityShares")),
                f"{p}.underlyingSecurityShares"),
            underlying_security_value=ctx.decimal(
                _value(tx_el.find("underlyingSecurity/underlyingSecurityValue")),
                f"{p}.underlyingSecurityValue"),
        )
        result.deriv_transactions.append(dtx)
