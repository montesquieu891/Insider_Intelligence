"""SGML envelope parser for full EDGAR submission files (``<accession>.txt``).

Extracts the observability clock (ACCEPTANCE-DATETIME, CLAUDE.md §4.2), header metadata,
SEC file numbers (to flag investment companies / BDCs) and the embedded ownership XML.
Never raises on malformed input: problems are returned as QualityEvents.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from insider_intel.parsers.quality import QualityEvent, Severity

ET = ZoneInfo("America/New_York")
MARKET_CLOSE_ET = time(16, 0, 0)
INVESTMENT_COMPANY_FILE_PREFIXES = ("811-", "814-")

_ACCEPTANCE_RE = re.compile(r"<ACCEPTANCE-DATETIME>\s*(\S+)")
_KV_RE = re.compile(r"^(?P<indent>\t*)(?P<key>[A-Z][A-Z0-9 \-/]*?):[ \t]*(?P<value>.*?)\s*$")
_OWNERSHIP_DOC_RE = re.compile(r"<ownershipDocument\b.*?</ownershipDocument>", re.S)
_TOP_LEVEL_SECTIONS = frozenset(
    {"REPORTING-OWNER", "ISSUER", "FILER", "SUBJECT-COMPANY", "FILED-BY"}
)


@dataclass
class SgmlSubmission:
    accession_number: str | None = None
    conformed_submission_type: str | None = None
    filed_as_of_date: date | None = None
    conformed_period_of_report: date | None = None
    acceptance_datetime_raw: str | None = None
    acceptance_datetime_et: datetime | None = None
    acceptance_datetime_utc: datetime | None = None
    is_after_market_close_et: bool | None = None
    sec_file_numbers: list[str] = field(default_factory=list)
    sec_file_numbers_by_section: list[tuple[str, str]] = field(default_factory=list)
    is_investment_company_or_bdc: bool = False
    header_reporting_owner_count: int = 0
    xml_text: str | None = None
    quality_events: list[QualityEvent] = field(default_factory=list)


def _parse_yyyymmdd(raw: str | None) -> date | None:
    if not raw or not re.fullmatch(r"\d{8}", raw):
        return None
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        return None


def parse_acceptance(raw: str) -> tuple[datetime, datetime, str | None]:
    """Interpret EDGAR ACCEPTANCE-DATETIME (YYYYMMDDHHMMSS, Eastern clock).

    Returns (aware ET, aware UTC, dst_problem). ``dst_problem`` is set when the wall time
    is ambiguous (fall-back hour) or non-existent (spring-forward gap); fold=0 is used.
    """
    naive = datetime.strptime(raw, "%Y%m%d%H%M%S")
    et0 = naive.replace(tzinfo=ET, fold=0)
    et1 = naive.replace(tzinfo=ET, fold=1)
    problem = None
    if et0.utcoffset() != et1.utcoffset():
        problem = "ambiguous_or_nonexistent_et_wall_time"
    # Round-trip check catches the spring-forward gap (non-existent wall time).
    if et0.astimezone(UTC).astimezone(ET).replace(tzinfo=None) != naive:
        problem = "nonexistent_et_wall_time"
    return et0, et0.astimezone(UTC), problem


def parse_sgml(text: str) -> SgmlSubmission:
    out = SgmlSubmission()
    ev = out.quality_events

    def add(severity: Severity, code: str, fld: str | None, msg: str) -> None:
        ev.append(QualityEvent(out.accession_number, severity, code, fld, msg))

    if "</SEC-HEADER>" not in text and "<SEC-HEADER>" not in text:
        add("error", "sgml_header_missing", None, "no <SEC-HEADER> block found")
        header = ""
    else:
        header = text.split("</SEC-HEADER>", 1)[0]

    section: str | None = None
    for line in header.splitlines():
        m = _KV_RE.match(line)
        if not m:
            continue
        key, value, indent = m.group("key").strip(), m.group("value"), m.group("indent")
        if not indent and key in _TOP_LEVEL_SECTIONS:
            section = key
            if key == "REPORTING-OWNER":
                out.header_reporting_owner_count += 1
            continue
        if not indent:
            section = None
        if key == "ACCESSION NUMBER" and out.accession_number is None:
            out.accession_number = value or None
        elif key == "CONFORMED SUBMISSION TYPE" and out.conformed_submission_type is None:
            out.conformed_submission_type = value or None
        elif key == "FILED AS OF DATE" and out.filed_as_of_date is None:
            out.filed_as_of_date = _parse_yyyymmdd(value)
            if out.filed_as_of_date is None:
                add("error", "sgml_bad_date", "filed_as_of_date", f"unparseable: {value!r}")
        elif key == "CONFORMED PERIOD OF REPORT" and out.conformed_period_of_report is None:
            out.conformed_period_of_report = _parse_yyyymmdd(value)
            if out.conformed_period_of_report is None:
                add("warning", "sgml_bad_date", "conformed_period_of_report",
                    f"unparseable: {value!r}")
        elif key == "SEC FILE NUMBER" and value:
            out.sec_file_numbers_by_section.append((section or "UNKNOWN", value))
            if value not in out.sec_file_numbers:
                out.sec_file_numbers.append(value)

    out.is_investment_company_or_bdc = any(
        n.startswith(INVESTMENT_COMPANY_FILE_PREFIXES) for n in out.sec_file_numbers
    )

    for fld, val in (
        ("accession_number", out.accession_number),
        ("conformed_submission_type", out.conformed_submission_type),
        ("filed_as_of_date", out.filed_as_of_date),
    ):
        if val is None:
            add("error", "sgml_field_missing", fld, f"{fld} not found in SGML header")

    m = _ACCEPTANCE_RE.search(header)
    if not m:
        add("error", "sgml_acceptance_missing", "acceptance_datetime",
            "ACCEPTANCE-DATETIME not found: tau=0 unknown for this filing")
    else:
        out.acceptance_datetime_raw = m.group(1)
        try:
            et, utc, problem = parse_acceptance(m.group(1))
        except ValueError:
            add("error", "sgml_acceptance_unparseable", "acceptance_datetime",
                f"unparseable ACCEPTANCE-DATETIME {m.group(1)!r}")
        else:
            out.acceptance_datetime_et, out.acceptance_datetime_utc = et, utc
            out.is_after_market_close_et = et.time() >= MARKET_CLOSE_ET
            if problem:
                add("warning", problem, "acceptance_datetime",
                    f"{m.group(1)} falls in a DST transition; fold=0 used")
            if out.filed_as_of_date and et.date() > out.filed_as_of_date:
                add("info", "accepted_after_filed_as_of_date", "acceptance_datetime",
                    f"accepted {et.isoformat()} but FILED AS OF {out.filed_as_of_date} "
                    "(Rule 13(a)(4) 22:00 ET cutoff or next-business-day dating)")

    if out.header_reporting_owner_count == 0:
        add("warning", "sgml_no_reporting_owner", None, "no REPORTING-OWNER block in header")

    docs = _OWNERSHIP_DOC_RE.findall(text)
    if not docs:
        add("error", "xml_missing", "ownershipDocument",
            "no <ownershipDocument> found in submission")
    else:
        out.xml_text = docs[0]
        if len(docs) > 1:
            add("warning", "xml_multiple_documents", "ownershipDocument",
                f"{len(docs)} <ownershipDocument> blocks; using the first")
    return out
