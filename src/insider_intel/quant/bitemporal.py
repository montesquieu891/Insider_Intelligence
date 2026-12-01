"""As-of resolution of Form 4/A amendments (bitemporal, no look-ahead).

Every P row becomes visible at the ``acceptance_datetime_utc`` of its own filing. A Form 4/A
supersedes rows of the filing it amends from the 4/A's acceptance instant on, never before:

1. Candidate originals: filings of the same issuer, accepted strictly before the 4/A, sharing
   at least one reporting owner (``owner_cik``).
2. Match by date: candidate ``filed_as_of_date`` == 4/A ``date_of_original_submission``
   (latest accepted candidate wins). Fallback: a candidate with a row of the same
   ``(transaction_date, shares)`` as a 4/A row.
3. Rows of the matched original whose ``transaction_date`` is restated by the 4/A get
   ``superseded_at = acceptance of the 4/A``; the 4/A rows replace them (Ambac
   0000874501-19-000094 -> -000095: same 3 rows, one price corrected). Original rows on other
   dates stay visible.

A row is visible at instant t iff ``available_at <= t`` and (``superseded_at`` is None or
``superseded_at > t``). Events already triggered before the 4/A are therefore never modified.
Unmatched 4/A (original outside the ingested quarters, e.g. late 2018 / 2021) are counted and
their rows simply add to the record from their own acceptance on.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class FilingInfo:
    accession: str
    issuer_cik: str
    document_type: str | None
    owner_ciks: frozenset[str]
    filed_as_of_date: date | None
    date_of_original_submission: date | None
    acceptance_utc: datetime


@dataclass(frozen=True)
class RowInfo:
    accession: str
    line: int
    transaction_date: date | None
    shares: str | None


@dataclass
class AmendmentAudit:
    n_amendments: int = 0
    matched_by_original_date: int = 0
    matched_by_rows: int = 0
    unmatched: int = 0
    unmatched_reasons: Counter[str] = field(default_factory=Counter)
    rows_superseded: int = 0
    pairs: list[tuple[str, str]] = field(default_factory=list)  # (original, amendment)

    @property
    def matched(self) -> int:
        return self.matched_by_original_date + self.matched_by_rows


def norm_decimal(x: str | None) -> str | None:
    if x is None:
        return None
    try:
        return format(Decimal(str(x)).normalize(), "f")
    except (InvalidOperation, ValueError):
        return str(x)


def is_amendment(doc: str | None) -> bool:
    return (doc or "").strip().upper().endswith("/A")


def resolve_amendments(filings: Iterable[FilingInfo], rows: Iterable[RowInfo],
                       windows: Sequence[tuple[date, date]] = ()
                       ) -> tuple[dict[tuple[str, int], datetime], dict[str, str], AmendmentAudit]:
    """-> (superseded_at by (accession, line), amendment -> original accession, audit).

    ``windows`` (ingested filing-date ranges, e.g. 2019 and 2022) only label why a 4/A stays
    unmatched.
    """
    fl = {f.accession: f for f in filings}
    rows_by_acc: dict[str, list[RowInfo]] = defaultdict(list)
    for r in rows:
        rows_by_acc[r.accession].append(r)
    by_issuer: dict[str, list[FilingInfo]] = defaultdict(list)
    for f in fl.values():
        by_issuer[f.issuer_cik].append(f)
    audit = AmendmentAudit()
    superseded: dict[tuple[str, int], datetime] = {}
    original_of: dict[str, str] = {}
    amendments = sorted((f for f in fl.values() if is_amendment(f.document_type)),
                        key=lambda f: (f.acceptance_utc, f.accession))
    for a in amendments:
        audit.n_amendments += 1
        cands = [f for f in by_issuer[a.issuer_cik]
                 if f.accession != a.accession and f.acceptance_utc < a.acceptance_utc
                 and f.owner_ciks & a.owner_ciks]
        a_rows = rows_by_acc.get(a.accession, [])
        match = None
        by_date = [f for f in cands if a.date_of_original_submission is not None
                   and f.filed_as_of_date == a.date_of_original_submission]
        if by_date:
            match = max(by_date, key=lambda f: (f.acceptance_utc, f.accession))
            audit.matched_by_original_date += 1
        else:
            keys = {(r.transaction_date, norm_decimal(r.shares)) for r in a_rows}
            by_rows = [f for f in cands if any(
                (r.transaction_date, norm_decimal(r.shares)) in keys
                for r in rows_by_acc.get(f.accession, []))]
            if by_rows:
                match = max(by_rows, key=lambda f: (f.acceptance_utc, f.accession))
                audit.matched_by_rows += 1
        if match is None:
            audit.unmatched += 1
            dos = a.date_of_original_submission
            if dos is None:
                reason = "no_date_of_original_submission"
            elif windows and not any(lo <= dos <= hi for lo, hi in windows):
                reason = "original_outside_ingested_window"
            else:
                reason = "original_not_found_in_window"
            audit.unmatched_reasons[reason] += 1
            continue
        original_of[a.accession] = match.accession
        audit.pairs.append((match.accession, a.accession))
        restated = {r.transaction_date for r in a_rows}
        for r in rows_by_acc.get(match.accession, []):
            if r.transaction_date in restated:
                key = (r.accession, r.line)
                if key not in superseded or a.acceptance_utc < superseded[key]:
                    if key not in superseded:
                        audit.rows_superseded += 1
                    superseded[key] = a.acceptance_utc
    return superseded, original_of, audit


def is_visible(available_at: datetime, superseded_at: datetime | None, t: datetime) -> bool:
    return available_at <= t and (superseded_at is None or superseded_at > t)

