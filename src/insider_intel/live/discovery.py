"""Incremental discovery of current Form 4 / 4/A filings from official SEC sources (T5).

Two sources, both read through ``SecClient`` (Fair Access User-Agent, global rate limit):

1. **Daily mode (complete, no gaps):** the nightly daily indexes
   ``https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{q}/{master|form}.{YYYYMMDD}.idx``.
   Observed on 2026-12-02 (see ``tests/fixtures/live/``):
   - ``master.idx`` is pipe-delimited ``CIK|Company Name|Form Type|Date Filed|File Name`` with
     ``Date Filed`` as ``YYYYMMDD``; ``form.idx`` is fixed-width with the same fields.
   - Every filer of a submission gets its own line (issuer AND each reporting owner), so a
     Form 4 accession appears >= 2 times; lines are grouped by accession here.
   - A day without an index (weekend, federal holiday such as 2026-11-26, or the current day
     before the nightly publication) answers **HTTP 403** (not 404). Weekends are skipped
     without any request; 403/404 on a weekday is recorded as ``not_published_or_holiday``
     and never aborts the run. Published daily indexes are final, so they are cached
     immutably in ``data/live/indexes/daily/`` (re-runs are idempotent).

2. **Intraday mode (optional):** the ``getcurrent`` Atom feed
   ``https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&owner=only&count=100
   &start=N&output=atom``. Observed: ISO-8859-1 Atom; ``type=4`` also returns ``4/A``; one
   ``<entry>`` per filer with ``<title>FORM - NAME (CIK) (Reporting|Issuer)</title>``,
   ``<category term="FORM">``, ``<id>urn:tag:sec.gov,2008:accession-number=ACC</id>`` and an
   HTML ``<summary>`` with ``Filed: YYYY-MM-DD AccNo: ACC``; pages of 100 entries, newest
   first, reaching back ~2 days by ``start=1000`` and empty beyond. The feed is volatile, so
   it bypasses the immutable cache and each page is stored as a timestamped snapshot under
   ``data/live/indexes/atom/``. Any page that is not an Atom feed raises ``AtomFormatError``
   (reported, never guessed around).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from lxml import etree

from insider_intel.edgar.client import RetryPolicy, SecClient, SecHttpError

log = logging.getLogger("insider_intel.live.discovery")

FORM_TYPES = frozenset({"4", "4/A"})
DAILY_INDEX_URL = ("https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{q}/"
                   "{kind}.{ymd}.idx")
INDEX_KINDS = ("master", "form")
ATOM_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&owner=only"
            "&count={count}&start={start}&output=atom")
ATOM_PAGE_SIZE = 100
ATOM_MAX_PAGES = 40
INDEX_MISSING_STATUS = frozenset({403, 404})
# Index days: 403/404 must fail immediately (expected for holidays / unpublished days);
# throttling (429/503) keeps the long Fair Access backoff.
INDEX_POLICY = RetryPolicy(fast_delays=(0.5, 1.5), fast_statuses=frozenset({500, 502, 504}))

_ACC_IN_FILENAME = re.compile(r"(\d{10}-\d{2}-\d{6})\.txt$")
_FORM_IDX_LINE = re.compile(
    r"^(?P<form>\S+(?: \S+)*?)\s{2,}(?P<company>.+?)\s+(?P<cik>\d{1,10})\s+"
    r"(?P<date>\d{8})\s+(?P<file>edgar/data/\S+)\s*$")
_ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
_ATOM_TITLE = re.compile(
    r"^(?P<form>.+?) - (?P<name>.*) \((?P<cik>\d{1,10})\) \((?P<role>[^)]*)\)$")
_ATOM_FILED = re.compile(r"Filed:\s*(?:</b>)?\s*(\d{4}-\d{2}-\d{2})")
_ATOM_ACC = re.compile(r"accession-number=(\d{10}-\d{2}-\d{6})")


class AtomFormatError(RuntimeError):
    """The getcurrent response is not the Atom feed format observed on 2026-12-02."""


@dataclass(frozen=True)
class IndexEntry:
    form_type: str
    company_name: str
    cik: str  # 10 digits
    date_filed: date
    accession: str
    source: str  # "daily_index" | "atom"
    role: str | None = None  # Atom only: "Reporting" | "Issuer"
    updated: str | None = None  # Atom only: entry <updated> (ISO, ET offset)


@dataclass
class LiveFiling:
    """One submission (accession), with every filer CIK seen in the indexes."""

    accession: str
    form_type: str
    date_filed: date
    ciks: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    issuer_cik_hint: str | None = None  # Atom "(Issuer)" entries only

    def candidate_urls(self) -> list[str]:
        """Flat path under each filer CIK (issuer first when known), then the nested path."""
        ciks = list(dict.fromkeys([c for c in (self.issuer_cik_hint, *self.ciks) if c]))
        urls = [f"https://www.sec.gov/Archives/edgar/data/{int(c)}/{self.accession}.txt"
                for c in ciks]
        if ciks:
            urls.insert(1, f"https://www.sec.gov/Archives/edgar/data/{int(ciks[0])}/"
                           f"{self.accession.replace('-', '')}/{self.accession}.txt")
        return list(dict.fromkeys(urls))


@dataclass
class DayStatus:
    day: date
    status: str  # ok | weekend_skipped | not_published_or_holiday | error
    url: str | None = None
    http_status: int | None = None
    n_lines: int = 0
    n_form4_lines: int = 0
    n_form4_accessions: int = 0
    n_malformed_lines: int = 0
    message: str | None = None


@dataclass
class AtomStatus:
    enabled: bool = False
    status: str = "disabled"  # disabled | ok | error | format_error
    pages: int = 0
    entries: int = 0
    form4_entries: int = 0
    in_window_accessions: int = 0
    feed_updated: str | None = None
    oldest_entry_date: str | None = None
    snapshot_dir: str | None = None
    message: str | None = None


# ----------------------------------------------------------------------------
# Pure parsers
# ----------------------------------------------------------------------------


def _cik10(raw: str) -> str:
    return f"{int(raw):010d}"


def _yyyymmdd(raw: str) -> date | None:
    if not re.fullmatch(r"\d{8}", raw):  # strptime alone accepts "2026120"
        return None
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        return None


def _body_lines(text: str) -> list[str]:
    """Lines after the first all-dashes separator (index header excluded)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if len(s) >= 10 and set(s) == {"-"}:
            return lines[i + 1:]
    return []


def parse_master_idx(text: str, forms: Iterable[str] | None = FORM_TYPES
                     ) -> tuple[list[IndexEntry], int, int]:
    """-> (entries of the requested forms, total body lines, malformed lines)."""
    wanted = None if forms is None else frozenset(forms)
    out: list[IndexEntry] = []
    total = bad = 0
    for line in _body_lines(text):
        if not line.strip():
            continue
        total += 1
        parts = line.split("|")
        acc = _ACC_IN_FILENAME.search(parts[-1].strip()) if parts else None
        d = _yyyymmdd(parts[3].strip()) if len(parts) == 5 else None
        if len(parts) != 5 or not parts[0].strip().isdigit() or d is None or acc is None:
            bad += 1
            continue
        form = parts[2].strip()
        if wanted is not None and form not in wanted:
            continue
        out.append(IndexEntry(form, parts[1].strip(), _cik10(parts[0].strip()), d,
                              acc.group(1), "daily_index"))
    return out, total, bad


def parse_form_idx(text: str, forms: Iterable[str] | None = FORM_TYPES
                   ) -> tuple[list[IndexEntry], int, int]:
    """Fixed-width ``form.idx``. -> (entries, total body lines, malformed lines)."""
    wanted = None if forms is None else frozenset(forms)
    out: list[IndexEntry] = []
    total = bad = 0
    for line in _body_lines(text):
        if not line.strip():
            continue
        total += 1
        m = _FORM_IDX_LINE.match(line.rstrip())
        acc = _ACC_IN_FILENAME.search(m.group("file")) if m else None
        d = _yyyymmdd(m.group("date")) if m else None
        if m is None or acc is None or d is None:
            bad += 1
            continue
        form = m.group("form").strip()
        if wanted is not None and form not in wanted:
            continue
        out.append(IndexEntry(form, m.group("company").strip(), _cik10(m.group("cik")), d,
                              acc.group(1), "daily_index"))
    return out, total, bad


def parse_atom(content: bytes, forms: Iterable[str] | None = FORM_TYPES
               ) -> tuple[list[IndexEntry], int, str | None]:
    """-> (entries of the requested forms, total <entry> count, feed <updated>).

    Raises ``AtomFormatError`` if the document is not an Atom ``<feed>`` or an entry lacks the
    accession / filed date / form fields observed in the live feed.
    """
    wanted = None if forms is None else frozenset(forms)
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
        root = etree.fromstring(content, parser)
    except etree.XMLSyntaxError as exc:
        raise AtomFormatError(f"not XML: {exc}") from exc
    if root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise AtomFormatError(f"root element is {root.tag!r}, expected Atom <feed>")
    feed_updated = root.findtext("a:updated", namespaces=_ATOM_NS)
    out: list[IndexEntry] = []
    entries = root.findall("a:entry", namespaces=_ATOM_NS)
    for i, e in enumerate(entries):
        title = (e.findtext("a:title", namespaces=_ATOM_NS) or "").strip()
        summary = e.findtext("a:summary", namespaces=_ATOM_NS) or ""
        cat = e.find("a:category", namespaces=_ATOM_NS)
        form = (cat.get("term") if cat is not None else None) or ""
        tm = _ATOM_TITLE.match(title)
        acc = _ATOM_ACC.search(e.findtext("a:id", namespaces=_ATOM_NS) or "") or \
            re.search(r"AccNo:\s*(?:</b>)?\s*(\d{10}-\d{2}-\d{6})", summary)
        filed = _ATOM_FILED.search(summary)
        if tm is None or acc is None or filed is None or not form:
            raise AtomFormatError(f"entry {i} has an unexpected shape: title={title!r}")
        if wanted is not None and form.strip() not in wanted:
            continue
        out.append(IndexEntry(form.strip(), tm.group("name").strip(), _cik10(tm.group("cik")),
                              date.fromisoformat(filed.group(1)), acc.group(1), "atom",
                              tm.group("role").strip(),
                              e.findtext("a:updated", namespaces=_ATOM_NS)))
    return out, len(entries), feed_updated


def group_filings(entries: Iterable[IndexEntry]) -> list[LiveFiling]:
    """Group per-filer index lines into one ``LiveFiling`` per accession (stable order)."""
    by_acc: dict[str, LiveFiling] = {}
    for e in entries:
        f = by_acc.get(e.accession)
        if f is None:
            f = by_acc[e.accession] = LiveFiling(e.accession, e.form_type, e.date_filed)
        if e.cik not in f.ciks:
            f.ciks.append(e.cik)
            f.names.append(e.company_name)
        if e.source not in f.sources:
            f.sources.append(e.source)
        if e.role == "Issuer" and f.issuer_cik_hint is None:
            f.issuer_cik_hint = e.cik
        f.date_filed = min(f.date_filed, e.date_filed)
    return sorted(by_acc.values(), key=lambda f: (f.date_filed, f.accession))


# ----------------------------------------------------------------------------
# Network-facing discovery
# ----------------------------------------------------------------------------


def window_dates(end: date, days: int) -> list[date]:
    """The ``days`` calendar days ending at ``end`` (inclusive), oldest first."""
    if days < 1:
        raise ValueError("--days must be >= 1")
    return [end - timedelta(days=days - 1 - i) for i in range(days)]


def daily_index_url(d: date, kind: str = "master") -> str:
    if kind not in INDEX_KINDS:
        raise ValueError(f"index kind must be one of {INDEX_KINDS}")
    return DAILY_INDEX_URL.format(year=d.year, q=(d.month - 1) // 3 + 1, kind=kind,
                                  ymd=d.strftime("%Y%m%d"))


def daily_index_relpath(d: date, kind: str = "master") -> str:
    return f"indexes/daily/{d.year}/QTR{(d.month - 1) // 3 + 1}/{kind}.{d:%Y%m%d}.idx"


def discover_daily(client: SecClient, dates: Sequence[date], kind: str = "master"
                   ) -> tuple[list[IndexEntry], list[DayStatus]]:
    parse = parse_master_idx if kind == "master" else parse_form_idx
    entries: list[IndexEntry] = []
    statuses: list[DayStatus] = []
    for d in dates:
        if d.weekday() >= 5:
            statuses.append(DayStatus(d, "weekend_skipped"))
            continue
        url = daily_index_url(d, kind)
        try:
            path = client.fetch(url, daily_index_relpath(d, kind), policy=INDEX_POLICY)
        except SecHttpError as exc:
            missing = exc.status_code in INDEX_MISSING_STATUS
            statuses.append(DayStatus(
                d, "not_published_or_holiday" if missing else "error", url,
                exc.status_code or None, message=str(exc)))
            log.log(logging.INFO if missing else logging.WARNING, "daily index %s: %s", d, exc)
            continue
        text = path.read_bytes().decode("latin-1")
        day_entries, total, bad = parse(text)
        statuses.append(DayStatus(d, "ok", url, 200, total, len(day_entries),
                                  len({e.accession for e in day_entries}), bad))
        entries.extend(day_entries)
    return entries, statuses


def discover_atom(client: SecClient, live_root: Path, *, since: date, need_from: date,
                  run_stamp: str, max_pages: int = ATOM_MAX_PAGES
                  ) -> tuple[list[IndexEntry], AtomStatus]:
    """Page the getcurrent feed until its oldest entry predates ``need_from``.

    Entries filed on or after ``since`` (the window start) are returned; each page is saved as
    an as-received snapshot under ``indexes/atom/<run_stamp>/``.
    """
    st = AtomStatus(enabled=True, status="ok")
    snap_rel = Path("indexes") / "atom" / run_stamp
    st.snapshot_dir = snap_rel.as_posix()
    out: list[IndexEntry] = []
    oldest: date | None = None
    for page in range(max_pages):
        url = ATOM_URL.format(count=ATOM_PAGE_SIZE, start=page * ATOM_PAGE_SIZE)
        try:
            content = client.get_uncached(url, policy=INDEX_POLICY)
        except SecHttpError as exc:
            st.status, st.message = "error", str(exc)
            break
        snap = live_root / snap_rel / f"page_{page:03d}.xml"
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_bytes(content)
        st.pages += 1
        try:
            entries, n_all, feed_updated = parse_atom(content, forms=None)
        except AtomFormatError as exc:
            st.status, st.message = "format_error", f"page {page}: {exc}"
            log.error("Atom feed format error (page %d): %s", page, exc)
            break
        st.feed_updated = st.feed_updated or feed_updated
        st.entries += n_all
        if not entries:
            break
        for e in entries:
            oldest = e.date_filed if oldest is None else min(oldest, e.date_filed)
            if e.form_type in FORM_TYPES:
                st.form4_entries += 1
                if e.date_filed >= since:
                    out.append(e)
        if oldest is not None and oldest < need_from:
            break
    else:
        st.message = f"stopped at max_pages={max_pages} before reaching {need_from}"
    st.oldest_entry_date = oldest.isoformat() if oldest else None
    st.in_window_accessions = len({e.accession for e in out})
    return out, st
