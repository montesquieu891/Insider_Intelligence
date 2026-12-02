"""T5 tests: live discovery parsers, incremental sync end-to-end and the read-only API.

100 % offline: real EDGAR excerpts in ``tests/fixtures/live/`` (daily ``master.idx`` /
``form.idx`` and ``getcurrent`` Atom, captured 2026-12-02), real Golden Set filings, and
synthetic Form 4s built with the same SGML + ownership-XML structure for multi-insider
clusters (the Golden Set has none). Every HTTP call goes to an ``httpx.MockTransport`` and the
whole sync runs under the socket guard.
"""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from insider_intel.edgar.client import PROJECT_ROOT, RateLimiter, SecClient
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.live import IsolationError, check_live_root, rules, sync
from insider_intel.live import discovery as disc

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from insider_intel.api.app import create_app

FIX = Path(__file__).parent / "fixtures" / "live"
GOLDEN_CASES = PROJECT_ROOT / "data" / "golden" / "golden_cases.json"
UA = "Test Runner test@example.com"


# ----------------------------------------------------------------------------
# Discovery parsers (real excerpts)
# ----------------------------------------------------------------------------


def test_parse_master_idx_real_excerpt() -> None:
    text = (FIX / "master.20261201.idx").read_text(encoding="latin-1")
    entries, total, bad = disc.parse_master_idx(text)
    assert (total, bad) == (10, 0)
    assert len(entries) == 8  # 4 accessions x (issuer + reporting owner); 2 x 424B2 dropped
    assert {e.form_type for e in entries} == {"4", "4/A"}
    e = next(x for x in entries if x.cik == "0001000177")
    assert (e.accession, e.date_filed, e.company_name) == (
        "0000919574-26-008314", date(2026, 12, 1), "NORDIC AMERICAN TANKERS Ltd")
    filings = disc.group_filings(entries)
    assert len(filings) == 4
    amend = next(f for f in filings if f.form_type == "4/A")
    assert amend.accession == "0001072627-26-000064"
    assert set(amend.ciks) == {"0001072627", "0001584349"}
    urls = amend.candidate_urls()
    assert urls[0] == f"https://www.sec.gov/Archives/edgar/data/{int(amend.ciks[0])}/" \
                      "0001072627-26-000064.txt"
    assert any("/000107262726000064/" in u for u in urls)
    all_forms, _, _ = disc.parse_master_idx(text, forms=None)
    assert {e.form_type for e in all_forms} == {"4", "4/A", "424B2"}


def test_parse_form_idx_matches_master() -> None:
    m, _, _ = disc.parse_master_idx((FIX / "master.20261201.idx").read_text(encoding="latin-1"))
    f, total, bad = disc.parse_form_idx((FIX / "form.20261201.idx").read_text(encoding="latin-1"))
    assert (total, bad) == (10, 0)
    key = lambda e: (e.form_type, e.cik, e.accession, e.date_filed)  # noqa: E731
    assert sorted(map(key, f)) == sorted(map(key, m))


def test_master_idx_malformed_lines_are_counted_not_guessed() -> None:
    text = (FIX / "master.20261201.idx").read_text(encoding="latin-1")
    text += "123|BROKEN LINE|4|2026120|edgar/data/123/0000000123-26-000001.txt\n"
    text += "not a pipe line at all\n"
    entries, total, bad = disc.parse_master_idx(text)
    assert (len(entries), total, bad) == (8, 12, 2)
    assert disc.parse_master_idx("no separator here\n1|X|4|20261201|edgar/data/1/a.txt") == (
        [], 0, 0)


def test_parse_atom_real_excerpt() -> None:
    entries, n, updated = disc.parse_atom((FIX / "atom_getcurrent.xml").read_bytes())
    assert (n, updated) == (6, "2026-12-02T12:47:59-05:00")
    assert [e.form_type for e in entries] == ["4", "4", "4", "4", "4/A", "4/A"]
    first = entries[0]
    assert (first.accession, first.cik, first.role, first.date_filed) == (
        "0001982520-26-000008", "0001982520", "Reporting", date(2026, 12, 2))
    filings = disc.group_filings(entries)
    chemung = next(f for f in filings if f.accession == "0001982520-26-000008")
    assert chemung.issuer_cik_hint == "0000763563"  # "(Issuer)" entry
    assert chemung.candidate_urls()[0].startswith(
        "https://www.sec.gov/Archives/edgar/data/763563/")
    amend = next(f for f in filings if f.form_type == "4/A")
    assert amend.date_filed == date(2026, 12, 1)


def test_parse_atom_rejects_unexpected_formats() -> None:
    with pytest.raises(disc.AtomFormatError, match="not XML"):
        disc.parse_atom(b"<html><body>Rate exceeded</body")
    with pytest.raises(disc.AtomFormatError, match="expected Atom"):
        disc.parse_atom(b"<?xml version='1.0'?><rss><channel/></rss>")
    broken = (FIX / "atom_getcurrent.xml").read_bytes().replace(b"AccNo:", b"Acc:").replace(
        b"accession-number=", b"acc=")
    with pytest.raises(disc.AtomFormatError, match="unexpected shape"):
        disc.parse_atom(broken)


def test_window_dates_and_index_urls() -> None:
    ds = disc.window_dates(date(2026, 12, 2), 7)
    assert (ds[0], ds[-1], len(ds)) == (date(2026, 11, 26), date(2026, 12, 2), 7)
    assert disc.daily_index_url(date(2026, 12, 1)) == (
        "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/master.20261201.idx")
    assert disc.daily_index_url(date(2026, 3, 31), "form").endswith("/QTR1/form.20260331.idx")
    with pytest.raises(ValueError):
        disc.window_dates(date(2026, 12, 2), 0)


# ----------------------------------------------------------------------------
# Client, isolation, rules
# ----------------------------------------------------------------------------


def test_get_uncached_bypasses_cache_and_refuses_foreign_hosts(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(200, content=b"<feed/>")

    with no_network_guard() as guard:
        c = SecClient(UA, cache_root=tmp_path, transport=httpx.MockTransport(handler),
                      sleep=lambda s: None)
        assert c.get_uncached("https://www.sec.gov/cgi-bin/browse-edgar?x=1") == b"<feed/>"
        assert c.get_uncached("https://www.sec.gov/cgi-bin/browse-edgar?x=1") == b"<feed/>"
        with pytest.raises(ValueError, match="non-SEC"):
            c.get_uncached("https://example.com/feed")
    assert len(calls) == 2 and not any(tmp_path.iterdir()) and guard["attempts"] == 0


@pytest.mark.parametrize("rel", ["data/raw", "data/raw/live", "data/processed",
                                 "data/processed/lakehouse", "data/processed/quant/x",
                                 "data/golden", "data"])
def test_live_root_cannot_overlap_research_dirs(rel: str) -> None:
    with pytest.raises(IsolationError):
        check_live_root(PROJECT_ROOT / rel)


def test_live_root_default_and_tmp_are_allowed(tmp_path: Path) -> None:
    from insider_intel.live import LIVE_ROOT

    assert check_live_root(LIVE_ROOT) == LIVE_ROOT
    assert check_live_root(tmp_path / "live") == tmp_path / "live"


def test_entry_window_label() -> None:
    def et(*a: int) -> datetime:
        return datetime(*a, tzinfo=rules.ET)

    assert rules.entry_window_label(et(2026, 12, 1, 8, 59, 59)) == "Pre-market < 09:00 ET"
    assert rules.entry_window_label(et(2026, 12, 1, 9, 0)) == "Intraday"
    assert rules.entry_window_label(et(2026, 12, 1, 15, 59)) == "Intraday"
    assert rules.entry_window_label(et(2026, 12, 1, 16, 0)) == "Post-close"
    assert rules.entry_window_label(et(2026, 11, 28, 8, 0)) == "Post-close"  # Saturday


def test_funnel_step_is_cumulative() -> None:
    assert rules.funnel_step([]) == "current"
    assert rules.funnel_step(["10b5-1", "non_common_equity"]) == "L3"
    assert rules.funnel_step(["stale_gt_15d"]) == "common"
    assert rules.funnel_step(["not_acquisition", "fractional_shares"]) == "L0"
    assert set(rules.FLAG_REASON.values()) <= set(rules.REASONS)


# ----------------------------------------------------------------------------
# Synthetic Form 4 (same SGML + XML layout as the Golden Set filings)
# ----------------------------------------------------------------------------


@dataclass
class Own:
    cik: str
    name: str
    director: bool = False
    officer: bool = False
    ten: bool = False
    title: str = ""


@dataclass
class Tx:
    day: str
    shares: str
    price: str
    di: str = "D"
    fn: str | None = None
    post_fn: str | None = None  # footnote on <sharesOwnedFollowingTransaction>


def _fn_ref(fid: str | None) -> str:
    return f'<footnoteId id="{fid}"/>' if fid else ""


@dataclass
class Syn:
    acc: str
    issuer: str
    issuer_name: str
    ticker: str
    owners: list[Own]
    txs: list[Tx]
    accepted: str  # YYYYMMDDHHMMSS (ET wall clock)
    doc: str = "4"
    original: str | None = None  # dateOfOriginalSubmission for 4/A
    aff: str = "0"
    footnotes: dict[str, str] = field(default_factory=dict)

    @property
    def filed(self) -> date:
        return datetime.strptime(self.accepted[:8], "%Y%m%d").date()

    def text(self) -> str:
        b = lambda v: "1" if v else "0"  # noqa: E731
        hdr_owners = "".join(
            f"REPORTING-OWNER:\t\n\n\tOWNER DATA:\t\n\t\tCOMPANY CONFORMED NAME:\t\t\t{o.name}\n"
            f"\t\tCENTRAL INDEX KEY:\t\t\t{o.cik}\n\n\tFILING VALUES:\n\t\tFORM TYPE:\t\t"
            f"{self.doc}\n\t\tSEC ACT:\t\t1934 Act\n\t\tSEC FILE NUMBER:\t001-99999\n\n"
            for o in self.owners)
        xml_owners = "".join(
            f"<reportingOwner><reportingOwnerId><rptOwnerCik>{o.cik}</rptOwnerCik>"
            f"<rptOwnerName>{o.name}</rptOwnerName></reportingOwnerId>"
            f"<reportingOwnerRelationship><isDirector>{b(o.director)}</isDirector>"
            f"<isOfficer>{b(o.officer)}</isOfficer><isTenPercentOwner>{b(o.ten)}"
            f"</isTenPercentOwner><isOther>0</isOther><officerTitle>{o.title}</officerTitle>"
            f"</reportingOwnerRelationship></reportingOwner>" for o in self.owners)
        xml_txs = "".join(
            f"<nonDerivativeTransaction><securityTitle><value>Common Stock</value>"
            f"</securityTitle><transactionDate><value>{t.day}</value></transactionDate>"
            f"<transactionCoding><transactionFormType>4</transactionFormType>"
            f"<transactionCode>P</transactionCode><equitySwapInvolved>0</equitySwapInvolved>"
            f"</transactionCoding><transactionAmounts><transactionShares><value>{t.shares}"
            f"</value>{_fn_ref(t.fn)}</transactionShares>"
            f"<transactionPricePerShare><value>{t.price}</value></transactionPricePerShare>"
            f"<transactionAcquiredDisposedCode><value>A</value>"
            f"</transactionAcquiredDisposedCode></transactionAmounts><postTransactionAmounts>"
            f"<sharesOwnedFollowingTransaction><value>500000</value>{_fn_ref(t.post_fn)}"
            f"</sharesOwnedFollowingTransaction></postTransactionAmounts><ownershipNature>"
            f"<directOrIndirectOwnership><value>{t.di}</value></directOrIndirectOwnership>"
            f"</ownershipNature></nonDerivativeTransaction>" for t in self.txs)
        fns = "".join(f'<footnote id="{k}">{v}</footnote>' for k, v in self.footnotes.items())
        orig = f"<dateOfOriginalSubmission>{self.original}</dateOfOriginalSubmission>" \
            if self.original else ""
        return (
            f"<SEC-DOCUMENT>{self.acc}.txt : {self.filed:%Y%m%d}\n"
            f"<SEC-HEADER>{self.acc}.hdr.sgml : {self.filed:%Y%m%d}\n"
            f"<ACCEPTANCE-DATETIME>{self.accepted}\n"
            f"ACCESSION NUMBER:\t\t{self.acc}\nCONFORMED SUBMISSION TYPE:\t{self.doc}\n"
            f"PUBLIC DOCUMENT COUNT:\t\t1\nCONFORMED PERIOD OF REPORT:\t{self.txs[0].day}\n"
            f"FILED AS OF DATE:\t\t{self.filed:%Y%m%d}\n\n{hdr_owners}"
            f"ISSUER:\t\t\n\n\tCOMPANY DATA:\t\n\t\tCOMPANY CONFORMED NAME:\t\t\t"
            f"{self.issuer_name}\n\t\tCENTRAL INDEX KEY:\t\t\t{self.issuer}\n</SEC-HEADER>\n"
            f"<DOCUMENT>\n<TYPE>{self.doc}\n<SEQUENCE>1\n<TEXT>\n<XML>\n"
            f'<?xml version="1.0"?>\n<ownershipDocument><schemaVersion>X0508</schemaVersion>'
            f"<documentType>{self.doc}</documentType><periodOfReport>{self.txs[0].day}"
            f"</periodOfReport>{orig}<notSubjectToSection16>0</notSubjectToSection16>"
            f"<issuer><issuerCik>{self.issuer}</issuerCik><issuerName>{self.issuer_name}"
            f"</issuerName><issuerTradingSymbol>{self.ticker}</issuerTradingSymbol></issuer>"
            f"{xml_owners}<aff10b5One>{self.aff}</aff10b5One><nonDerivativeTable>{xml_txs}"
            f"</nonDerivativeTable><footnotes>{fns}</footnotes><remarks></remarks>"
            f"</ownershipDocument>\n</XML>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n")


A, B, C, D, E, F = (f"00090000{i:02d}" for i in range(1, 7))
SYNTHETIC = [
    # A: primary cluster (CEO + 2 directors >= $10k, + 1 small director), different prices
    Syn("0009100001-26-000001", A, "ALPHA DYNAMICS INC", "ALPH",
        [Own("0009200001", "DOE JANE", officer=True, title="Chief Executive Officer")],
        [Tx("2026-11-23", "2000", "10.10")], "20261124083000"),
    Syn("0009100002-26-000001", A, "ALPHA DYNAMICS INC", "ALPH",
        [Own("0009200002", "ROE RICHARD", director=True)],
        [Tx("2026-11-24", "1500", "10.25")], "20261124171500"),
    Syn("0009100003-26-000001", A, "ALPHA DYNAMICS INC", "ALPH",
        [Own("0009200003", "POE ANNA", director=True)],
        [Tx("2026-11-25", "3000", "10.40")], "20261125113000"),
    Syn("0009100004-26-000001", A, "ALPHA DYNAMICS INC", "ALPH",
        [Own("0009200004", "LOW LEO", director=True)],
        [Tx("2026-11-25", "100", "10.50")], "20261125180000"),
    # B: watch cluster: CFO + a joint filing (director + family trust) + the same indirect
    # vehicle reported again by another director (shared-vehicle duplicate)
    Syn("0009100011-26-000001", B, "BRAVO BANCORP", "BRVO",
        [Own("0009200011", "KIM ALEX", officer=True, title="CFO")],
        [Tx("2026-11-27", "1000", "20.00")], "20261127100000"),
    Syn("0009100012-26-000001", B, "BRAVO BANCORP", "BRVO",
        [Own("0009200012", "SMITH JOHN", director=True),
         Own("0009200013", "SMITH FAMILY TRUST", ten=True)],
        [Tx("2026-11-27", "2000", "20.50", di="I")], "20261130070000"),
    Syn("0009100014-26-000001", B, "BRAVO BANCORP", "BRVO",
        [Own("0009200014", "SMITH MARY", director=True)],
        [Tx("2026-11-27", "2000", "20.50", di="I")], "20261130073000"),
    # C: two directors at the exact same price -> flagged, never primary
    Syn("0009100021-26-000001", C, "CHARLIE ACQUISITION CORP", "CHRL",
        [Own("0009200021", "ONE DIR", director=True)],
        [Tx("2026-11-30", "1500", "10.00")], "20261130170000"),
    Syn("0009100022-26-000001", C, "CHARLIE ACQUISITION CORP", "CHRL",
        [Own("0009200022", "TWO DIR", director=True)],
        [Tx("2026-11-30", "2000", "10.0")], "20261130171000"),
    # D: large single buy, corrected by a 4/A (price 15.00 -> 15.50)
    Syn("0009100031-26-000001", D, "DELTA ENERGY CO", "DLTA",
        [Own("0009200031", "BIG BUYER", director=True)],
        [Tx("2026-11-30", "10000", "15.00")], "20261130163000"),
    Syn("0009100031-26-000002", D, "DELTA ENERGY CO", "DLTA",
        [Own("0009200031", "BIG BUYER", director=True)],
        [Tx("2026-11-30", "10000", "15.50")], "20261201090500", doc="4/A",
        original="2026-11-30"),
    # E: discarded purchases with literal reasons
    Syn("0009100041-26-000001", E, "ECHO TECH INC", "ECHO",
        [Own("0009200041", "PLAN BUYER", officer=True, title="VP Sales")],
        [Tx("2026-11-20", "1000", "30.00", fn="F1")], "20261201160000",
        footnotes={"F1": "Purchased pursuant to a Rule 10b5-1 trading plan adopted on "
                         "May 1, 2026."}),
    Syn("0009100042-26-000001", E, "ECHO TECH INC", "ECHO",
        [Own("0009200042", "FRACTION DIR", director=True)],
        [Tx("2026-11-28", "100.5", "30.00")], "20261201160500"),
    Syn("0009100043-26-000001", E, "ECHO TECH INC", "ECHO",
        [Own("0009200043", "LATE DIR", director=True)],
        [Tx("2026-11-05", "1000", "30.00")], "20261201161000"),
    # F: only in the intraday Atom feed (today, not yet in a daily index)
    Syn("0009100051-26-000001", F, "FOXTROT LABS INC", "FOXT",
        [Own("0009200051", "FOX DIRECTOR", director=True)],
        [Tx("2026-12-01", "5000", "25.00")], "20261202101500"),
]
ATOM_ONLY = {"0009100051-26-000001"}
TODAY = date(2026, 12, 2)
HOLIDAY = date(2026, 11, 26)
GOLDEN_DAY = date(2026, 11, 24)
SUBMISSIONS = {
    B: {"cik": "9000002", "name": "BRAVO BANCORP", "entityType": "operating", "sic": "6022",
        "sicDescription": "State Commercial Banks", "tickers": ["BRVO"],
        "exchanges": ["Nasdaq"],
        "filings": {"recent": {"form": ["10-K", "4"], "filingDate": ["2026-03-01",
                                                                     "2026-11-27"]}}},
    C: {"cik": "9000003", "name": "CHARLIE ACQUISITION CORP", "entityType": "operating",
        "sic": "6770", "sicDescription": "Blank Checks", "tickers": ["CHRL"],
        "exchanges": ["Nasdaq"], "filings": {"recent": {"form": ["10-K"],
                                                         "filingDate": ["2026-03-01"]}}},
}
RESEARCH_SUBMISSION_A = {
    "cik": "9000001", "name": "ALPHA DYNAMICS INC", "entityType": "operating", "sic": "3990",
    "sicDescription": "Misc Manufacturing Industries", "tickers": ["ALPH"],
    "exchanges": ["NYSE"], "filings": {"recent": {"form": ["10-K"], "filingDate": ["2026-02-01"]}}}


def _golden() -> list[dict[str, Any]]:
    return json.loads(GOLDEN_CASES.read_text(encoding="utf-8"))


def _master_idx(lines: list[tuple[str, str, str, date, str]]) -> str:
    head = ("Description:           Daily Index of EDGAR Dissemination Feed\n"
            "Last Data Received:    Dec 1, 2026\nComments:              webmaster@sec.gov\n"
            "Anonymous FTP:         ftp://ftp.sec.gov/edgar/\n \n"
            "CIK|Company Name|Form Type|Date Filed|File Name\n" + "-" * 80 + "\n")
    return head + "".join(f"{int(cik)}|{name}|{form}|{d:%Y%m%d}|edgar/data/{int(cik)}/{acc}.txt\n"
                          for cik, name, form, d, acc in lines)


def _atom(entries: list[tuple[str, str, str, str, str, str]]) -> str:
    out = ['<?xml version="1.0" encoding="ISO-8859-1" ?>\n<feed xmlns="http://www.w3.org/2005/'
           'Atom">\n<title>Latest Filings</title>\n<updated>2026-12-02T10:20:00-05:00</updated>']
    for form, name, cik, role, filed, acc in entries:
        out.append(
            f"<entry>\n<title>{form} - {name} ({cik}) ({role})</title>\n<link rel=\"alternate\" "
            f"type=\"text/html\" href=\"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{acc.replace('-', '')}/{acc}-index.htm\"/>\n<summary type=\"html\">\n "
            f"&lt;b&gt;Filed:&lt;/b&gt; {filed} &lt;b&gt;AccNo:&lt;/b&gt; {acc} "
            f"&lt;b&gt;Size:&lt;/b&gt; 5 KB\n</summary>\n<updated>{filed}T10:15:00-05:00"
            f"</updated>\n<category scheme=\"https://www.sec.gov/\" label=\"form type\" "
            f"term=\"{form}\"/>\n<id>urn:tag:sec.gov,2008:accession-number={acc}</id>\n</entry>")
    return "\n".join(out) + "\n</feed>\n"


class FakeEdgar:
    """Mock SEC: daily indexes, Atom, filings and submissions, with a request log."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.index_lines: dict[date, list[tuple[str, str, str, date, str]]] = {}
        for s in SYNTHETIC:
            self.files[s.acc] = s.text().encode()
            if s.acc in ATOM_ONLY:
                continue
            for cik, name in [(s.issuer, s.issuer_name), *[(o.cik, o.name) for o in s.owners]]:
                self.index_lines.setdefault(s.filed, []).append((cik, name, s.doc, s.filed,
                                                                 s.acc))
        for c in _golden():
            self.files[c["accession_number"]] = (PROJECT_ROOT / c["golden_file"]).read_bytes()
            self.index_lines.setdefault(GOLDEN_DAY, []).append(
                (c["issuer_cik"], f"GOLDEN {c['case'][:20]}", c["dera_document_type"],
                 GOLDEN_DAY, c["accession_number"]))
        f = next(s for s in SYNTHETIC if s.acc in ATOM_ONLY)
        d_amend = next(s for s in SYNTHETIC if s.doc == "4/A")
        self.atom = _atom([
            ("4", f.owners[0].name, f.owners[0].cik, "Reporting", "2026-12-02", f.acc),
            ("4", f.issuer_name, f.issuer, "Issuer", "2026-12-02", f.acc),
            ("4/A", d_amend.issuer_name, d_amend.issuer, "Issuer", "2026-12-01", d_amend.acc),
            ("4", "OLD FILER", "0001111111", "Reporting", "2026-11-20", "0001111111-26-000001"),
        ]).encode("latin-1")
        self.requests: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        self.requests.append(url)
        if m := re.search(r"/daily-index/\d{4}/QTR\d/master\.(\d{8})\.idx$", url):
            d = datetime.strptime(m.group(1), "%Y%m%d").date()
            assert d.weekday() < 5, f"weekend index requested: {url}"
            if d == HOLIDAY or d >= TODAY:
                return httpx.Response(403)
            return httpx.Response(200, content=_master_idx(self.index_lines.get(d, []))
                                  .encode("latin-1"))
        if "action=getcurrent" in url:
            start = int(re.search(r"start=(\d+)", url).group(1))  # type: ignore[union-attr]
            return httpx.Response(200, content=self.atom if start == 0 else _atom([]).encode())
        if m := re.search(r"/Archives/edgar/data/\d+/(?:\d{18}/)?(\d{10}-\d{2}-\d{6})\.txt$",
                          url):
            body = self.files.get(m.group(1))
            return httpx.Response(200, content=body) if body else httpx.Response(404)
        if m := re.search(r"data\.sec\.gov/submissions/CIK(\d{10})\.json$", url):
            sub = SUBMISSIONS.get(m.group(1))
            return httpx.Response(200, json=sub) if sub else httpx.Response(404)
        return httpx.Response(404)

    def client(self, live_root: Path) -> SecClient:
        return SecClient(UA, cache_root=live_root, rate_limiter=RateLimiter(max_calls=10**6),
                         transport=httpx.MockTransport(self.handler), sleep=lambda s: None)


def _run(fake: FakeEdgar, live_root: Path, research_dir: Path) -> dict[str, Any]:
    with no_network_guard() as guard:
        client = fake.client(live_root)
        try:
            meta = sync.run(days=11, intraday=True, workers=3, live_root=live_root,
                            end_date=TODAY, today=TODAY, client=client,
                            research_submissions_dir=research_dir)
        finally:
            client.close()
    assert guard["attempts"] == 0
    return meta


@pytest.fixture(scope="module")
def synced(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    base = tmp_path_factory.mktemp("t5")
    live_root, research = base / "live", base / "research_submissions"
    research.mkdir()
    (research / f"CIK{A}.json").write_text(json.dumps(RESEARCH_SUBMISSION_A), encoding="utf-8")
    fake = FakeEdgar()
    meta1 = _run(fake, live_root, research)
    first_requests = list(fake.requests)
    fake.requests.clear()
    meta2 = _run(fake, live_root, research)
    serving = live_root / "serving"
    return {"base": base, "live_root": live_root, "serving": serving, "meta": meta1,
            "meta2": meta2, "first_requests": first_requests,
            "second_requests": list(fake.requests),
            "tx": pl.read_parquet(serving / "transactions.parquet"),
            "clusters": pl.read_parquet(serving / "clusters.parquet"),
            "funnel": pl.read_parquet(serving / "funnel_stats.parquet")}


# ----------------------------------------------------------------------------
# Sync end-to-end
# ----------------------------------------------------------------------------


def test_sync_isolated_in_live_root(synced: dict[str, Any]) -> None:
    base, live_root = synced["base"], synced["live_root"]
    written = [p for p in base.rglob("*") if p.is_file()]
    assert all(p.is_relative_to(live_root) or p.parent.name == "research_submissions"
               for p in written)
    assert {p.name for p in (live_root / "serving").iterdir()} == {
        "clusters.parquet", "transactions.parquet", "issuers.parquet", "insiders.parquet",
        "funnel_stats.parquet", "sync_meta.json"}
    assert any((live_root / "raw" / "filings").rglob("*.txt"))
    assert any((live_root / "indexes" / "daily").rglob("master.*.idx"))
    assert any((live_root / "indexes" / "atom").rglob("page_000.xml"))
    assert (live_root / "submissions" / f"CIK{B}.json").is_file()
    assert not (live_root / "submissions" / f"CIK{A}.json").exists()  # research cache used
    assert synced["meta"]["submissions_sources"]["research_cache"] == 1
    with pytest.raises(IsolationError):
        sync.run(live_root=PROJECT_ROOT / "data" / "processed" / "quant" / "live")


def test_discovery_days_holiday_and_intraday(synced: dict[str, Any]) -> None:
    meta = synced["meta"]
    status = {d["date"]: d["status"] for d in meta["daily_index"]}
    assert status["2026-11-22"] == status["2026-11-29"] == "weekend_skipped"
    assert status["2026-11-26"] == "not_published_or_holiday"
    assert status["2026-12-02"] == "not_published_or_holiday"
    assert status["2026-11-24"] == status["2026-12-01"] == "ok"
    atom = meta["intraday_atom"]
    assert (atom["status"], atom["pages"]) == ("ok", 1)  # oldest entry < 2026-12-02: stop
    assert atom["in_window_accessions"] == 2  # FOXTROT (today) + DELTA 4/A; 11-20 is outside
    c = meta["counts"]
    assert c["discovered"] == len(SYNTHETIC) + len(_golden())
    assert c["from_atom_only"] == 1
    assert c["inspected"] == c["discovered"] and c["fetch_failed"] == 0
    assert c["with_p"] == c["inspected"]  # every fixture has a P row
    weekend = [u for u in synced["first_requests"] if re.search(r"\.2026112[29]\.idx", u)]
    assert weekend == []


def test_sync_is_idempotent_and_resumable(synced: dict[str, Any]) -> None:
    second = synced["second_requests"]
    assert not [u for u in second if "/Archives/edgar/data/" in u]  # every filing cached
    assert {re.search(r"\.(\d{8})\.idx", u).group(1) for u in second  # type: ignore[union-attr]
            if "daily-index" in u} == {"20261126", "20261202"}  # only unpublished days
    assert not [u for u in second if f"CIK{B}" in u]  # submissions cached in data/live
    assert synced["meta2"]["counts"] == synced["meta"]["counts"]


def _rows(tx: pl.DataFrame, acc: str) -> list[dict[str, Any]]:
    return tx.filter(pl.col("accession_number") == acc).sort("line_number").to_dicts()


def test_golden_exclusion_reasons(synced: dict[str, Any]) -> None:
    tx = synced["tx"]
    expect = {
        "0001127602-19-022696": {"other_only", "10b5-1"},  # Hyster-Yale
        "0001640334-19-000758": {"private_placement_or_offering"},  # Inmune Bio
        "0001638397-24-000006": {"bdc_or_fund", "units_or_nav", "fractional_shares"},
        "0001213900-19-011548": {"ten_percent_only"},  # OLB Group
        "0001628280-24-030380": {"10b5-1", "10b5-1_checkbox"},  # Postal Realty
        "0001209191-19-026088": {"not_acquisition"},  # Arch Coal
        "0001628280-24-014877": {"filing_lag_out_of_range"},  # Ares, 1486 days late
        "0001645873-19-000051": {"fractional_shares", "stale_gt_15d"},  # RW 4/A, lag 35
        "0000097216-19-000127": {"automated_plan"},  # Terex payroll plan
    }
    for acc, reasons in expect.items():
        rows = _rows(tx, acc)
        assert rows, acc
        assert set(rows[0]["exclusion_reasons"]) == reasons, acc
        assert rows[0]["passed_l5_clean"] is False
        assert len(rows[0]["exclusion_evidence"]) >= len(reasons)
    hy = _rows(tx, "0001127602-19-022696")[0]
    assert any("10b5-1" in e and "[transaction:" in e for e in hy["exclusion_evidence"])
    clean = _rows(tx, "0001209191-19-036114")[0]  # Sientra CEO/CFO, open-market
    assert clean["passed_l5_clean"] and clean["exclusion_reasons"] == []
    assert clean["funnel_step"] == "current"
    assert clean["sec_url"] == ("https://www.sec.gov/Archives/edgar/data/1551693/"
                                "000120919119036114/0001209191-19-036114.txt")
    assert clean["sec_index_url"].endswith("/0001209191-19-036114-index.htm")


def test_synthetic_reasons_bitemporal_and_stale(synced: dict[str, Any]) -> None:
    tx = synced["tx"]
    plan = _rows(tx, "0009100041-26-000001")[0]
    assert plan["exclusion_reasons"] == ["10b5-1"]
    assert "Rule 10b5-1 trading plan" in plan["exclusion_evidence"][0]
    assert "10b5-1" in plan["footnote_excerpt"]
    assert _rows(tx, "0009100042-26-000001")[0]["exclusion_reasons"] == ["fractional_shares"]
    late = _rows(tx, "0009100043-26-000001")[0]
    assert late["exclusion_reasons"] == ["stale_gt_15d"] and late["filing_lag_days"] == 26
    orig = _rows(tx, "0009100031-26-000001")[0]
    assert orig["exclusion_reasons"] == ["superseded_by_4a"]
    assert orig["superseded_by_accession"] == "0009100031-26-000002"
    amend = _rows(tx, "0009100031-26-000002")[0]
    assert amend["passed_l5_clean"] and amend["document_type"] == "4/A"
    assert amend["index_sources"] == ["daily_index", "atom"]


def _cluster(cl: pl.DataFrame, issuer: str) -> dict[str, Any]:
    rows = cl.filter(pl.col("issuer_cik") == issuer).to_dicts()
    assert len(rows) == 1, (issuer, rows)
    return rows[0]


def test_cluster_tiers(synced: dict[str, Any]) -> None:
    cl = synced["clusters"]
    a = _cluster(cl, A)
    assert a["tier"] == "primary_cluster"
    assert (a["n_units"], a["n_units_ge_10k"]) == (4, 3)
    assert a["all_buyers_identical_price"] is False
    assert a["has_c_level"] and a["c_level_titles"] == ["Chief Executive Officer"]
    # point-in-time trigger: the 3rd >= $10k buyer, accepted 11:30 ET (intraday)
    assert a["trigger_accession"] == "0009100003-26-000001"
    assert a["trigger_acceptance_et"] == "2026-11-25T11:30:00-05:00"
    assert a["entry_window_label"] == "Intraday"
    assert (a["first_tx_date"], a["last_tx_date"]) == (date(2026, 11, 23), date(2026, 11, 25))
    assert a["edgar_exchanges"] == ["NYSE"] and a["universe_flags"] == []
    assert a["sec_urls"][0] == ("https://www.sec.gov/Archives/edgar/data/9000001/"
                                "000910000126000001/0009100001-26-000001.txt")

    b = _cluster(cl, B)
    assert b["tier"] == "watch_cluster_2"
    assert b["n_units"] == 2 and b["n_shared_vehicle_dup_rows"] == 1
    assert b["total_usd"] == pytest.approx(20_000 + 41_000)  # duplicate vehicle counted once
    joint = next(u for u in b["buyers"] if u["is_joint_filing"])
    assert set(joint["owner_ciks"]) == {"0009200012", "0009200013", "0009200014"}
    assert b["entry_window_label"] == "Pre-market < 09:00 ET"
    assert b["c_level_titles"] == ["CFO"]

    c = _cluster(cl, C)
    assert c["tier"] == "flagged_identical_price" and c["all_buyers_identical_price"]
    assert c["distinct_prices"] == ["10"]  # "10.00" and "10.0" normalise to the same price
    assert c["only_directors"] and not c["has_c_level"]
    assert "spac_sic_6770" in c["universe_flags"]

    d = _cluster(cl, D)
    assert d["tier"] == "large_single_buy" and d["total_usd"] == pytest.approx(155_000)
    assert d["trigger_accession"] == "0009100031-26-000002"
    assert d["universe_flags"] == ["submissions_unavailable"]

    f = _cluster(cl, F)
    assert f["tier"] == "large_single_buy" and f["total_usd"] == pytest.approx(125_000)
    assert cl.filter(pl.col("issuer_cik") == E).is_empty()
    assert set(cl["tier"]) <= set(rules.TIERS)


def test_rows_annotated_with_cluster_and_units(synced: dict[str, Any]) -> None:
    tx = synced["tx"]
    dup = _rows(tx, "0009100014-26-000001")[0]
    assert dup["is_shared_vehicle_duplicate"] and dup["cluster_tier"] == "watch_cluster_2"
    assert dup["unit_id"] == _rows(tx, "0009100012-26-000001")[0]["unit_id"]
    small = _rows(tx, "0009100004-26-000001")[0]
    assert small["passed_l5_clean"] and small["cluster_tier"] == "primary_cluster"


def test_funnel_stats_consistency(synced: dict[str, Any]) -> None:
    f, tx, meta = synced["funnel"], synced["tx"], synced["meta"]
    p = {r["step"]: r["n_rows"] for r in f.filter(pl.col("section") == "p_rows").to_dicts()}
    assert p["L0"] == tx.height == meta["counts"]["p_rows"]
    seq = [p[s] for s in rules.FUNNEL_STEPS]
    assert seq == sorted(seq, reverse=True)
    assert p["current"] == tx["passed_l5_clean"].sum() == meta["counts"]["clean_rows"]
    reasons = {r["step"]: r["n_rows"]
               for r in f.filter(pl.col("section") == "exclusion_reason").to_dicts()}
    assert reasons["superseded_by_4a"] == 1 and reasons["stale_gt_15d"] >= 2
    tiers = {r["step"]: r["n_rows"] for r in f.filter(pl.col("section") == "clusters").to_dicts()}
    assert tiers["primary_cluster"] == 1 and tiers["watch_cluster_2"] == 1
    assert tiers["flagged_identical_price"] == 1
    filings = {r["step"]: r["n_filings"]
               for r in f.filter(pl.col("section") == "filings").to_dicts()}
    assert filings["inspected"] == filings["with_p"] + filings["without_p"]


# ----------------------------------------------------------------------------
# API
# ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def api(synced: dict[str, Any]) -> TestClient:
    return TestClient(create_app(synced["serving"]))


def test_api_health_and_funnel(api: TestClient, synced: dict[str, Any]) -> None:
    h = api.get("/health").json()
    assert h["status"] == "ok" and h["window"]["end"] == "2026-12-02"
    assert h["filings_inspected"] == synced["meta"]["counts"]["inspected"]
    assert h["clusters"]["primary_cluster"] == 1
    f = api.get("/api/stats/funnel").json()
    hl = f["headline"]
    assert hl["p_rows_raw"] == synced["tx"].height
    assert hl["p_rows_filtered"] == hl["p_rows_raw"] - hl["p_rows_clean"]
    assert {"filings", "p_rows", "exclusion_reason", "clusters"} <= set(f["sections"])
    assert "primary_cluster" in f["rules"]["tiers"]


def test_api_radar_clusters_filters(api: TestClient) -> None:
    r = api.get("/api/radar/clusters").json()
    assert {i["issuer_cik"] for i in r["items"]} >= {A, B, C}
    assert all(i["tier"] != "large_single_buy" for i in r["items"])
    prim = api.get("/api/radar/clusters", params={"tier": "primary_cluster"}).json()
    assert [i["issuer_cik"] for i in prim["items"]] == [A]
    two = api.get("/api/radar/clusters",
                  params=[("tier", "primary_cluster"), ("tier", "watch_cluster_2")]).json()
    assert {i["issuer_cik"] for i in two["items"]} == {A, B}
    clevel = api.get("/api/radar/clusters", params={"c_level_only": "true"}).json()
    assert C not in {i["issuer_cik"] for i in clevel["items"]}
    assert api.get("/api/radar/clusters", params={"q": "brvo"}).json()["items"][0][
        "issuer_cik"] == B
    assert api.get("/api/radar/clusters", params={"q": "9000003"}).json()["total"] == 1
    big = api.get("/api/radar/clusters", params={"min_usd": 60000}).json()
    assert {i["issuer_cik"] for i in big["items"]} == {A, B}
    recent = api.get("/api/radar/clusters", params={"days": 3}).json()  # trigger > 11-29
    assert {i["issuer_cik"] for i in recent["items"]} == {B, C}
    by_usd = api.get("/api/radar/clusters", params={"sort": "total_usd", "order": "asc"}).json()
    usd = [i["total_usd"] for i in by_usd["items"]]
    assert usd == sorted(usd)
    page = api.get("/api/radar/clusters", params={"limit": 1, "offset": 1}).json()
    assert page["limit"] == 1 and len(page["items"]) == 1 and page["total"] >= 3
    assert api.get("/api/radar/clusters", params={"tier": "large_single_buy"}).status_code == 422
    assert api.get("/api/radar/clusters", params={"sort": "score"}).status_code == 422


def test_api_singles(api: TestClient) -> None:
    r = api.get("/api/radar/singles", params={"q": "delta"}).json()
    assert r["total"] == 1 and r["items"][0]["total_usd"] == pytest.approx(155_000)
    r = api.get("/api/radar/singles", params={"min_usd": 150_000, "q": "fox"}).json()
    assert r["total"] == 0
    assert all(i["tier"] == "large_single_buy" for i in api.get("/api/radar/singles").json()[
        "items"])


def test_api_company_dossier(api: TestClient) -> None:
    d = api.get(f"/api/companies/{int(D)}").json()
    assert d["issuer"]["issuer_cik"] == D and d["issuer"]["ticker"] == "DLTA"
    assert [c["tier"] for c in d["clusters"]] == ["large_single_buy"]
    assert [p["accession_number"] for p in d["clean_purchases"]] == ["0009100031-26-000002"]
    ex = d["excluded_purchases"]
    assert ex[0]["exclusion_reasons"] == ["superseded_by_4a"]
    assert "0009100031-26-000002" in ex[0]["exclusion_evidence"][0]
    assert ex[0]["sec_url"].startswith("https://www.sec.gov/Archives/edgar/data/9000004/")
    assert d["sec_links"]["edgar_company_form4"].endswith(f"CIK={D}&type=4&dateb=&owner="
                                                         "include&count=40")
    e = api.get(f"/api/companies/{E}").json()
    assert e["clean_purchases"] == [] and len(e["excluded_purchases"]) == 3
    assert api.get("/api/companies/123").status_code == 404
    assert api.get("/api/companies/12a").status_code == 422


def test_api_insider_profile(api: TestClient) -> None:
    p = api.get("/api/insiders/9200013").json()  # family trust inside a joint filing
    assert p["insider"]["owner_name"] == "SMITH FAMILY TRUST"
    assert p["insider"]["issuer_ciks"] == [B]
    assert len(p["clean_purchases"]) == 1 and p["clean_purchases"][0]["is_joint_filing"]
    ceo = api.get("/api/insiders/0009200001").json()["insider"]
    assert ceo["is_c_level"] and ceo["officer_titles"] == ["Chief Executive Officer"]
    assert api.get("/api/insiders/0009999999").status_code == 404


def test_api_cors_and_read_only(api: TestClient) -> None:
    pre = api.options("/api/radar/clusters", headers={
        "Origin": "https://insider-intel-git-main.vercel.app",
        "Access-Control-Request-Method": "GET"})
    assert pre.headers["access-control-allow-origin"] == \
        "https://insider-intel-git-main.vercel.app"
    local = api.get("/health", headers={"Origin": "http://localhost:3000"})
    assert local.headers["access-control-allow-origin"] == "http://localhost:3000"
    evil = api.get("/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in evil.headers
    assert api.post("/api/radar/clusters").status_code == 405


def test_api_without_data(tmp_path: Path) -> None:
    c = TestClient(create_app(tmp_path / "empty"))
    assert c.get("/health").json()["status"] == "no_data"
    assert c.get("/api/radar/clusters").status_code == 503
    assert c.get("/api/stats/funnel").status_code == 503


# ----------------------------------------------------------------------------
# T6 product-layer adjustments (live/ only): public offering, TXSE, submissions TTL, FPI
# ----------------------------------------------------------------------------


def _parsed_rows(syn: Syn) -> list[tuple[Any, Any]]:
    from insider_intel.parsers.form4 import parse_submission

    p = parse_submission(syn.text(), source="synthetic")
    return [(tx, p.filing) for tx in p.nonderiv_transactions]


KYMR_FN = ('667, L.P. and Baker Brothers Life Sciences, L.P. purchased, respectively, 162,260 '
           'and 2,830,359 shares of common stock of Kymera Therapeutics, Inc. at a price to the '
           'public of $150.37 per share.')


def test_live_public_offering_override_kymr_style() -> None:
    syn = Syn("0009100061-26-000001", "0009000007", "KAPPA THERAPEUTICS", "KPPA",
              [Own("0009200061", "BIG FUND LP", director=True)],
              [Tx("2026-11-25", "2830359", "150.37", di="I", fn="F1"),
               Tx("2026-11-25", "1000", "150.37", post_fn="F2"),
               Tx("2026-11-25", "1000", "150.37", fn="F3")],
              "20261125183000",
              footnotes={"F1": KYMR_FN,
                         "F2": "Includes shares acquired pursuant to the Underwriting Agreement "
                               "dated November 24, 2026.",
                         "F3": "Purchased in the open market."})
    (tx1, m), (tx2, _), (tx3, _) = _parsed_rows(syn)
    r1, ev1 = rules.row_reasons(tx1, m)
    assert "public_offering_live" in r1 and rules.funnel_step(r1) == "L3"
    assert any("«price to the public»" in e and "[transaction:footnote]" in e for e in ev1)
    r2, ev2 = rules.row_reasons(tx2, m)  # post-holding footnote also counts (product rule)
    assert r2 == ["public_offering_live"]
    assert "[post_holding:footnote] «Underwriting Agreement»" in ev2[0]
    assert rules.row_reasons(tx3, m)[0] == []  # "open market" wording is not an offering
    hits = [rules.PUBLIC_OFFERING_RE.search(t) for t in (
        "sold in an underwritten offering", "in the Issuer's public offering",
        "underwritten public offering of 5,000,000 shares", "open market purchase")]
    assert [h.group(0) if h else None for h in hits] == [
        "underwritten offering", "public offering", "underwritten public offering", None]
    assert rules.REASONS["public_offering_live"][0] == "L4"


def test_live_major_exchanges_add_txse_without_touching_research_list() -> None:
    from insider_intel.market.edgar_master import MAJOR_US_EXCHANGE_NAMES, MAJOR_US_EXCHANGES

    assert "TXSE" not in MAJOR_US_EXCHANGES and "TXSE" not in MAJOR_US_EXCHANGE_NAMES
    assert MAJOR_US_EXCHANGES | {"TXSE"} == rules.LIVE_MAJOR_US_EXCHANGES
    assert rules.is_live_major_us_exchange(["TXSE", "TXSE"])
    assert rules.is_live_major_us_exchange([" nasdaq "])
    assert not rules.is_live_major_us_exchange(["OTC"])
    assert not rules.is_live_major_us_exchange([]) and not rules.is_live_major_us_exchange(None)


def _sub(name: str, exchanges: list[str], forms: list[str] | None = None) -> dict[str, Any]:
    forms = forms or ["10-K"]
    return {"cik": "1", "name": name, "entityType": "operating", "sic": "4922",
            "sicDescription": "Natural Gas Transmission", "tickers": ["XX"],
            "exchanges": exchanges,
            "filings": {"recent": {"form": forms, "filingDate": ["2026-03-01"] * len(forms)}}}


def _sub_client(tmp: Path, body: dict[str, Any] | None, calls: list[str]) -> SecClient:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(200, json=body) if body else httpx.Response(404)

    return SecClient(UA, cache_root=tmp, rate_limiter=RateLimiter(max_calls=10**6),
                     transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_issuer_metadata_txse_is_major_in_live(tmp_path: Path) -> None:
    research, live = tmp_path / "research", tmp_path / "live"
    research.mkdir()
    cik_et, cik_otc = "0001276187", "0009000099"
    (research / f"CIK{cik_et}.json").write_text(json.dumps(_sub("ENERGY TRANSFER LP",
                                                                ["TXSE", "TXSE"])))
    (research / f"CIK{cik_otc}.json").write_text(json.dumps(_sub("OTC CO", ["OTC"],
                                                                 ["20-F", "6-K"])))
    calls: list[str] = []
    with no_network_guard():
        c = _sub_client(live, None, calls)
        et = sync.issuer_metadata(c, cik_et, live, research)
        otc = sync.issuer_metadata(c, cik_otc, live, research)
    assert et["is_major_us_exchange_current"] is True and sync.universe_flags(et) == []
    assert otc["is_major_us_exchange_current"] is False
    assert sync.universe_flags(otc) == ["fpi_forms_20f_6k", "not_major_us_exchange"]
    assert calls == []


def test_submissions_ttl_refreshes_into_live_never_research(tmp_path: Path) -> None:
    import os
    import time

    research, live = tmp_path / "research", tmp_path / "live"
    research.mkdir()
    cik = "0001815442"
    rpath = research / f"CIK{cik}.json"
    rpath.write_text(json.dumps(_sub("OLD NAME", ["Nasdaq"])))
    now = time.time()
    old = now - 40 * 86400
    os.utime(rpath, (old, old))
    before = rpath.read_bytes()
    calls: list[str] = []
    with no_network_guard() as guard:
        c = _sub_client(live, _sub("KYMERA THERAPEUTICS", ["Nasdaq"]), calls)
        # fresh enough under a 60-day TTL: research cache, no request
        assert sync.resolve_submissions(c, cik, live, research, 60, now) == (rpath,
                                                                            "research_cache")
        assert calls == []
        # stale under the default 30 days: refreshed into data/live/submissions/ only
        meta = sync.issuer_metadata(c, cik, live, research, 30, now)
        assert meta["submissions_source"] == "network_refresh"
        assert meta["edgar_name"] == "KYMERA THERAPEUTICS"
        assert len(calls) == 1 and calls[0].endswith(f"/submissions/CIK{cik}.json")
        assert rpath.read_bytes() == before and rpath.stat().st_mtime == pytest.approx(old)
        lpath = live / "submissions" / f"CIK{cik}.json"
        assert json.loads(lpath.read_bytes())["name"] == "KYMERA THERAPEUTICS"
        # the refreshed live copy is now fresh: no new request
        assert sync.resolve_submissions(c, cik, live, research, 30, now) == (lpath, "live_cache")
        assert len(calls) == 1
        # stale live copy + failed refresh -> newest stale copy, labelled, never guessed
        os.utime(lpath, (old + 86400, old + 86400))
        c404 = _sub_client(live, None, calls)
        assert sync.resolve_submissions(c404, cik, live, research, 30, now) == (
            lpath, "stale_live_cache")
        assert sync.universe_flags({"submissions_source": "stale_live_cache",
                                    "edgar_exchanges": ["Nasdaq"],
                                    "is_major_us_exchange_current": True}) == []
        assert sync.resolve_submissions(c404, "0000000042", live, research, 30, now) == (
            None, "failed_http_404")
    assert guard["attempts"] == 0
    assert sync.build_parser().parse_args([]).submissions_max_age_days == 30
    assert sync.build_parser().parse_args(
        ["--submissions-max-age-days", "7"]).submissions_max_age_days == 7


def test_api_exclude_fpi(synced: dict[str, Any], tmp_path: Path) -> None:
    import shutil

    serving = tmp_path / "serving"
    shutil.copytree(synced["serving"], serving)
    cl = pl.read_parquet(serving / "clusters.parquet").with_columns(
        is_fpi=pl.when(pl.col("issuer_cik").is_in([B, D])).then(True)
        .otherwise(pl.col("is_fpi")))
    cl.write_parquet(serving / "clusters.parquet")
    c = TestClient(create_app(serving))
    allc = c.get("/api/radar/clusters").json()["items"]
    assert B in {i["issuer_cik"] for i in allc}
    assert all("is_fpi" in i for i in allc)
    assert next(i for i in allc if i["issuer_cik"] == B)["is_fpi"] is True
    no_fpi = c.get("/api/radar/clusters", params={"exclude_fpi": "true"}).json()["items"]
    assert {i["issuer_cik"] for i in allc} - {i["issuer_cik"] for i in no_fpi} == {B}
    assert c.get("/api/radar/singles", params={"q": "delta"}).json()["total"] == 1
    assert c.get("/api/radar/singles", params={"q": "delta", "exclude_fpi": "true"}).json()[
        "total"] == 0
    assert c.get("/api/radar/clusters", params={"exclude_fpi": "maybe"}).status_code == 422


# ----------------------------------------------------------------------------
# T6 web MVP served by FastAPI (/ + /static) next to /api/* and /health
# ----------------------------------------------------------------------------


def test_web_index_and_static_served_with_api(api: TestClient) -> None:
    r = api.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<script type="module" src="/static/app.js">' in r.text
    assert 'href="/static/styles.css"' in r.text
    js = api.get("/static/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert "/api/radar/clusters" in js.text and "exclude_fpi" in js.text
    css = api.get("/static/styles.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert "tabular-nums" in css.text
    assert api.get("/static/missing.js").status_code == 404
    # API routes are untouched by the static mount
    assert api.get("/health").headers["content-type"].startswith("application/json")
    assert api.get("/api/radar/clusters").json()["total"] >= 3
    assert api.get("/api/stats/funnel").status_code == 200
    assert api.post("/").status_code == 405


def test_web_js_never_links_outside_sec_or_uses_market_data() -> None:
    from insider_intel.api.app import DEFAULT_WEB_DIR

    js = (DEFAULT_WEB_DIR / "app.js").read_text(encoding="utf-8")
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", js))
    assert hosts <= {"www.sec.gov", "data.sec.gov"}, hosts
    assert "yfinance" not in js.lower() and "_score" not in js.lower()


def test_api_without_web_dir_keeps_api(tmp_path: Path, synced: dict[str, Any]) -> None:
    c = TestClient(create_app(synced["serving"], web_dir=tmp_path / "no_web"))
    assert c.get("/").status_code == 404
    assert c.get("/static/app.js").status_code == 404
    assert c.get("/health").json()["status"] == "ok"
