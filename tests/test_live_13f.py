"""Superinvestors (13F-HR) module: parsing, amendments, deltas, OpenFIGI mapping, serving,
API <-> static export parity and the Atom feed. Fully offline (socket guard on every test):
EDGAR is a synthetic ``httpx.MockTransport`` and OpenFIGI is mocked the same way.
"""

from __future__ import annotations

import json
import os
import shutil
import warnings
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from insider_intel.api.app import DEFAULT_WEB_DIR, create_app
from insider_intel.edgar.client import PROJECT_ROOT, RateLimiter, SecClient
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.live import export_static, feed
from insider_intel.live import superinvestors as si
from insider_intel.live import sync as live_sync
from insider_intel.live.superinvestors import (
    FilingDocs,
    InfoRow,
    Listed13F,
    ManagerResult,
    OpenFigi,
    PeriodHoldings,
    Position,
)
from test_live_t5 import A, B, D, synced  # noqa: F401  (module-scoped offline Radar sync)

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

UA = "Test Runner test@example.com"
NOW = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
NS = "http://www.sec.gov/edgar/document/thirteenf/informationtable"
M1, M2 = "0001067983", "0001112520"  # registry entries (Berkshire, Akre): real CIKs, fake data
ALPH, DLTA, BRVO, NEWC, ZULU = "00900A101", "00900D104", "00900B102", "65000N107", "G9999Z105"
XSS = "<script>alert(1)</script> NEW CO"


@pytest.fixture(autouse=True)
def offline() -> Iterator[None]:
    with no_network_guard() as guard:
        yield
    assert guard["attempts"] == 0


# ----------------------------------------------------------------------------
# Synthetic 13F documents
# ----------------------------------------------------------------------------

Row = tuple  # (name, title, cusip, value, shares[, type[, putCall]])


def info_xml(rows: list[Row], style: str = "default") -> bytes:
    """informationTable in the three shapes seen on EDGAR: default namespace, prefixed
    namespace (``ns1:``) and no namespace at all."""
    p = "ns1:" if style == "prefix" else ""
    decl = {"default": f' xmlns="{NS}"', "prefix": f' xmlns:ns1="{NS}"', "none": ""}[style]
    body = []
    for r in rows:
        name, title, cusip, value, shares = r[:5]
        typ = r[5] if len(r) > 5 else "SH"
        pc = f"<{p}putCall>{r[6]}</{p}putCall>" if len(r) > 6 and r[6] else ""
        body.append(
            f"<{p}infoTable><{p}nameOfIssuer>{_x(name)}</{p}nameOfIssuer>"
            f"<{p}titleOfClass>{title}</{p}titleOfClass><{p}cusip>{cusip}</{p}cusip>"
            f"<{p}value>{value}</{p}value><{p}shrsOrPrnAmt><{p}sshPrnamt>{shares}</{p}sshPrnamt>"
            f"<{p}sshPrnamtType>{typ}</{p}sshPrnamtType></{p}shrsOrPrnAmt>{pc}"
            f"<{p}investmentDiscretion>SOLE</{p}investmentDiscretion></{p}infoTable>")
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<{p}informationTable{decl}>'
            + "".join(body) + f"</{p}informationTable>").encode()


def _x(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def primary_xml(period: str, amend: str | None, n_rows: int, report_type: str =
                "13F HOLDINGS REPORT") -> bytes:
    y, m, d = period.split("-")
    am = (f"<isAmendment>true</isAmendment><amendmentInfo><amendmentType>{amend}"
          f"</amendmentType></amendmentInfo>" if amend else "<isAmendment>false</isAmendment>")
    return (f'<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler">'
            f"<formData><coverPage><reportCalendarOrQuarter>{m}-{d}-{y}</reportCalendarOrQuarter>"
            f"{am}<filingManager><name>FAKE MANAGER</name></filingManager>"
            f"<reportType>{report_type}</reportType></coverPage><summaryPage>"
            f"<tableEntryTotal>{n_rows}</tableEntryTotal></summaryPage></formData>"
            f"</edgarSubmission>").encode()


@dataclass
class F13:
    cik: str
    acc: str
    form: str
    filed: str
    period: str
    rows: list[Row]
    amend: str | None = None
    style: str = "default"

    @property
    def accepted(self) -> str:
        return f"{self.filed}T16:30:00.000Z"

    @property
    def base(self) -> str:
        acc = self.acc.replace("-", "")
        return f"https://www.sec.gov/Archives/edgar/data/{int(self.cik)}/{acc}/"


FILINGS = [
    # M1 (Berkshire, fake data). Q1 is older than the 2 periods used: never downloaded.
    F13(M1, "0000950123-26-000001", "13F-HR", "2026-05-15", "2026-03-31",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 9000, 900)]),
    F13(M1, "0000950123-26-000002", "13F-HR", "2026-08-14", "2026-06-30",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 10000, 1000),
         ("DELTA ENERGY CO", "COM", DLTA, 30000, 2000),
         ("ZULU PLC", "ORD", ZULU, 5000, 500)]),
    # Q3: prefixed namespace, duplicate CUSIP rows, a put, a PRN line and invalid rows
    F13(M1, "0000950123-26-000003", "13F-HR", "2026-11-14", "2026-09-30",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 12000, 1000),
         ("ALPHA DYNAMICS INC", "COM", ALPH, 6000, 500),
         ("DELTA ENERGY CO", "COM", DLTA, 32064, 2004),
         ("DELTA ENERGY CO", "PUT", DLTA, 1600, 100, "SH", "Put"),
         ("DELTA ENERGY CO", "NOTE 2030", "00900DAA4", 50000, 50000, "PRN"),
         (XSS, "COM", NEWC, 2000, 100),
         ("NO CUSIP CORP", "COM", "", 100, 10),
         ("ZERO SHARES CORP", "COM", "00900X100", 100, 0)], style="prefix"),
    # M2 (Akre, fake data): Q2 = original + NEW HOLDINGS amendment (adds BRVO)
    F13(M2, "0001112520-26-000001", "13F-HR", "2026-08-10", "2026-06-30",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 2000, 200)], style="none"),
    F13(M2, "0001112520-26-000002", "13F-HR/A", "2026-08-20", "2026-06-30",
        [("BRAVO BANCORP", "COM", BRVO, 1000, 50)], amend="NEW HOLDINGS", style="none"),
    # Q3 = original (ALPH 100) restated (ALPH 200): the RESTATEMENT replaces it
    F13(M2, "0001112520-26-000003", "13F-HR", "2026-11-10", "2026-09-30",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 1200, 100),
         ("DELTA ENERGY CO", "COM", DLTA, 160, 10)]),
    F13(M2, "0001112520-26-000004", "13F-HR/A", "2026-11-20", "2026-09-30",
        [("ALPHA DYNAMICS INC", "COM", ALPH, 2400, 200),
         ("DELTA ENERGY CO", "COM", DLTA, 160, 10)], amend="RESTATEMENT"),
]
EDGAR_NAMES = {M1: "BERKSHIRE HATHAWAY INC", M2: "AKRE CAPITAL MANAGEMENT LLC"}
COMPANY_TICKERS = {"0": {"cik_str": int(A), "ticker": "ALPH", "title": "ALPHA DYNAMICS INC"},
                   "1": {"cik_str": int(D), "ticker": "DLTA", "title": "DELTA ENERGY CO"},
                   "2": {"cik_str": int(B), "ticker": "BRVO", "title": "BRAVO BANCORP"}}


def submissions(cik: str) -> dict[str, Any]:
    fs = [f for f in FILINGS if f.cik == cik]
    extra = [("0000950123-26-000099", "SC 13G/A", "2026-11-20", "", "2026-11-20T10:00:00.000Z")]
    rows = [(f.acc, f.form, f.filed, f.period, f.accepted) for f in reversed(fs)] + extra
    keys = ("accessionNumber", "form", "filingDate", "reportDate", "acceptanceDateTime")
    return {"cik": str(int(cik)), "name": EDGAR_NAMES[cik],
            "filings": {"recent": {k: [r[i] for r in rows] for i, k in enumerate(keys)},
                        "files": []}}


class FakeEdgar:
    def __init__(self) -> None:
        self.requests: list[str] = []
        self.docs: dict[str, bytes] = {}
        for f in FILINGS:
            self.docs[f.base + "index.json"] = json.dumps({"directory": {"item": [
                {"name": f"{f.acc}-index.htm"}, {"name": "primary_doc.xml"},
                {"name": "infotable.xml"}]}}).encode()
            self.docs[f.base + "primary_doc.xml"] = primary_xml(f.period, f.amend, len(f.rows))
            self.docs[f.base + "infotable.xml"] = info_xml(f.rows, f.style)
        for cik in EDGAR_NAMES:
            self.docs[f"https://data.sec.gov/submissions/CIK{cik}.json"] = \
                json.dumps(submissions(cik)).encode()
        self.docs[si.COMPANY_TICKERS_URL] = json.dumps(COMPANY_TICKERS).encode()

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if url in self.docs:
            return httpx.Response(200, content=self.docs[url])
        return httpx.Response(404, content=b"not found")

    def client(self, live_root: Path) -> SecClient:
        return SecClient(UA, cache_root=live_root, rate_limiter=RateLimiter(max_calls=10**6),
                         transport=httpx.MockTransport(self.handler), sleep=lambda s: None)


FIGI_US = {ALPH: "ALPH", DLTA: "DLTA", BRVO: "BRVO"}
FIGI_ANY = {ZULU: ("ZULU", "LN")}


def figi_handler(log: list[list[dict[str, str]]],
                 special: Callable[[list[dict[str, str]]], httpx.Response | None] | None = None
                 ) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url == si.OPENFIGI_URL
        assert request.headers["user-agent"] == si.OPENFIGI_USER_AGENT  # generic, no PII
        jobs = json.loads(request.content)
        log.append(jobs)
        if special is not None and (r := special(jobs)) is not None:
            return r
        out = []
        for j in jobs:
            c = j["idValue"]
            if j.get("exchCode") == "US" and c in FIGI_US:
                out.append({"data": [{"figi": f"BBG{c}", "ticker": FIGI_US[c], "exchCode": "US",
                                      "name": FIGI_US[c], "marketSector": "Equity",
                                      "securityType": "Common Stock"}]})
            elif "exchCode" not in j and c in FIGI_ANY:
                t, ex = FIGI_ANY[c]
                out.append({"data": [{"figi": f"BBG{c}", "ticker": t, "exchCode": ex,
                                      "name": t, "marketSector": "Equity"}]})
            elif c == "BADBADBAD":
                out.append({"error": "Invalid idValue format."})
            else:
                out.append({"warning": "No identifier found."})
        return httpx.Response(200, json=out)
    return handle


def mk_figi(log: list[list[dict[str, str]]], special: Any = None, **kw: Any) -> OpenFigi:
    return OpenFigi(transport=httpx.MockTransport(figi_handler(log, special)),
                    sleep=kw.pop("sleep", lambda s: None), **kw)


# ----------------------------------------------------------------------------
# Parsing + consolidation
# ----------------------------------------------------------------------------


@pytest.mark.parametrize("style", ["default", "prefix", "none"])
def test_info_table_parser_is_namespace_agnostic(style: str) -> None:
    rows = [("ALPHA", "COM", "900a101", "1,234", "10"),  # leading zero dropped, lower case
            ("ALPHA", "CALL", ALPH, 500, 5, "SH", "call"), ("BOND", "NOTE", DLTA, 9, 9, "PRN")]
    content = info_xml(rows, style)
    assert si.is_information_table(content)
    got = si.parse_info_table(content)
    assert got[0] == InfoRow("ALPHA", "COM", "00900A101", 1234, 10, "SH", None)
    assert got[1].put_call == "Call" and got[2].shares_type == "PRN"
    assert not si.is_information_table(primary_xml("2026-09-30", None, 1))


def test_parser_never_expands_entities() -> None:
    evil = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
            b'<informationTable><infoTable><nameOfIssuer>&e;</nameOfIssuer>'
            b'<cusip>00900A101</cusip><value>1</value><shrsOrPrnAmt><sshPrnamt>1</sshPrnamt>'
            b'</shrsOrPrnAmt></infoTable></informationTable>')
    rows = si.parse_info_table(evil)
    assert len(rows) == 1 and "root:" not in rows[0].name_of_issuer


def test_consolidate_sums_duplicates_and_excludes_options_and_prn() -> None:
    rows = si.parse_info_table(info_xml(FILINGS[2].rows, "prefix"))
    c = si.consolidate([("acc", r) for r in rows], M1)
    assert set(c.positions) == {ALPH, DLTA, NEWC}
    a = c.positions[ALPH]
    assert (a.shares, a.value, a.n_rows) == (1500, 18000, 2)
    assert c.positions[DLTA].shares == 2004  # the put never adds shares
    assert c.options == {"n_rows": 1, "value_usd": 1600, "put_value_usd": 1600,
                         "call_value_usd": 0}
    assert c.principal == {"n_rows": 1, "value_usd": 50000}
    assert sorted(e["code"] for e in c.events) == ["missing_cusip", "non_positive_shares"]
    assert c.positions[NEWC].name == XSS  # stored literally; escaped only when rendered


def test_cusip_and_ticker_normalisation() -> None:
    assert si.norm_cusip("37833100") == "037833100"
    assert si.norm_cusip("0378-33100") is None and si.norm_cusip("1234567890") is None
    assert si.norm_ticker("brk/b") == "BRK-B" and si.norm_ticker("BF.B") == "BF-B"


# ----------------------------------------------------------------------------
# Amendments (13F-HR/A)
# ----------------------------------------------------------------------------


def _docs(*specs: tuple[str, str, str | None, list[Row]]) -> list[FilingDocs]:
    out = []
    for i, (acc, form, amend, rows) in enumerate(specs):
        lf = Listed13F(acc, form, "2026-11-01", "2026-09-30", f"2026-11-0{i + 1}T10:00:00.000Z")
        out.append(FilingDocs(lf, si.parse_primary_doc(primary_xml("2026-09-30", amend, len(rows))),
                              si.parse_info_table(info_xml(rows))))
    return out


def test_restatement_replaces_the_original() -> None:
    ph = si.resolve_period(M1, "2026-09-30", _docs(
        ("a-1", "13F-HR", None, [("X", "COM", ALPH, 100, 10), ("Y", "COM", DLTA, 100, 10)]),
        ("a-2", "13F-HR/A", "RESTATEMENT", [("X", "COM", ALPH, 300, 30)])))
    assert {c: p.shares for c, p in ph.positions.items()} == {ALPH: 30}
    assert [s["role"] for s in ph.sources] == ["superseded", "base"]
    assert ph.base is not None and ph.base.accession == "a-2"


def test_new_holdings_amendment_adds_rows() -> None:
    ph = si.resolve_period(M1, "2026-09-30", _docs(
        ("a-1", "13F-HR", None, [("X", "COM", ALPH, 100, 10), ("Y", "COM", DLTA, 100, 10)]),
        ("a-2", "13F-HR/A", "NEW HOLDINGS", [("Z", "COM", BRVO, 50, 5)])))
    assert {c: p.shares for c, p in ph.positions.items()} == {ALPH: 10, DLTA: 10, BRVO: 5}
    assert [s["role"] for s in ph.sources] == ["base", "added"]


def test_new_holdings_repeating_the_table_is_treated_as_restatement() -> None:
    full = [("X", "COM", ALPH, 100, 10), ("Y", "COM", DLTA, 100, 10), ("Z", "COM", BRVO, 1, 1)]
    ph = si.resolve_period(M1, "2026-09-30", _docs(
        ("a-1", "13F-HR", None, full[:2]),
        ("a-2", "13F-HR/A", "NEW HOLDINGS", full)))  # 2 of 3 CUSIPs already reported
    assert {c: p.shares for c, p in ph.positions.items()} == {ALPH: 10, DLTA: 10, BRVO: 1}
    assert ph.sources[1]["inferred_restatement"] is True
    assert [e["code"] for e in ph.events] == ["new_holdings_treated_as_restatement"]


def test_unknown_amendment_type_is_not_applied() -> None:
    ph = si.resolve_period(M1, "2026-09-30", _docs(
        ("a-1", "13F-HR", None, [("X", "COM", ALPH, 100, 10)]),
        ("a-2", "13F-HR/A", "SOMETHING", [("X", "COM", ALPH, 999, 99)])))
    assert ph.positions[ALPH].shares == 10
    assert "amendment_type_unknown" in [e["code"] for e in ph.events]


# ----------------------------------------------------------------------------
# Value units + deltas
# ----------------------------------------------------------------------------


def _ph(period: str, pos: dict[str, tuple[int, int]]) -> PeriodHoldings:
    return PeriodHoldings(period, {c: Position(c, c, "COM", s, v, 1) for c, (s, v) in pos.items()},
                          {"n_rows": 0, "value_usd": 0, "put_value_usd": 0, "call_value_usd": 0},
                          {"n_rows": 0, "value_usd": 0}, [], [], None, "")


def test_value_in_thousands_is_rescaled_only_with_cross_confirmation() -> None:
    reg = si.REGISTRY
    good = _ph("2026-09-30", {ALPH: (100, 1500), DLTA: (100, 3000), BRVO: (10, 400)})
    thousands = _ph("2026-09-30", {ALPH: (1000, 15), DLTA: (1000, 30), NEWC: (10, 1)})
    lonely = _ph("2026-09-30", {"11111A101": (1000, 5), "22222B202": (1000, 3),
                                "33333C303": (1000, 1)})
    res = [ManagerResult(reg[0], "ok", periods=[good]),
           ManagerResult(reg[1], "ok", periods=[thousands]),
           ManagerResult(reg[2], "ok", periods=[lonely])]
    si.reconcile_value_units(res)
    assert good.value_scale == 1 and good.positions[ALPH].value == 1500
    assert thousands.value_scale == 1000 and thousands.positions[ALPH].value == 15000
    assert [e["code"] for e in res[1].events] == ["value_in_thousands_rescaled"]
    assert lonely.value_scale == 1 and lonely.positions["11111A101"].value == 5
    assert [e["code"] for e in res[2].events] == ["value_possibly_in_thousands"]


@pytest.mark.parametrize(("prev", "curr", "action"), [
    (0, 10, "NEW"), (10, 0, "SOLD_OUT"), (1000, 1005, "HOLD"), (1000, 995, "HOLD"),
    (1000, 1006, "ADD"), (1000, 994, "REDUCE")])
def test_classify_uses_the_published_half_percent_threshold(prev: int, curr: int,
                                                            action: str) -> None:
    assert si.classify(prev, curr) == action


def test_compute_deltas_weights_and_actions() -> None:
    prev = _ph("2026-06-30", {ALPH: (1000, 10000), DLTA: (2000, 30000), ZULU: (500, 5000),
                              BRVO: (100, 1000)})
    curr = _ph("2026-09-30", {ALPH: (1500, 18000), DLTA: (2004, 32064), NEWC: (100, 2000),
                              BRVO: (200, 2000)})
    rows = {r["cusip"]: r for r in si.compute_deltas(curr, prev)}
    total = 18000 + 32064 + 2000 + 2000
    assert rows[ALPH]["action"] == "ADD" and rows[ALPH]["shares_change_pct"] == 50.0
    assert rows[ALPH]["weight_pct"] == round(100 * 18000 / total, 4)
    assert rows[DLTA]["action"] == "HOLD" and rows[NEWC]["action"] == "NEW"
    assert rows[NEWC]["shares_change_pct"] is None and rows[NEWC]["prev_shares"] == 0
    z = rows[ZULU]
    assert (z["action"], z["shares"], z["weight_pct"]) == ("SOLD_OUT", 0, 0.0)
    assert z["prev_weight_pct"] == round(100 * 5000 / 46000, 4)
    assert rows[BRVO]["possible_split"] is True  # exactly x2: flagged, never hidden
    assert abs(sum(r["weight_pct"] for r in rows.values()) - 100) < 0.001
    first = si.compute_deltas(curr, None)
    assert all(r["action"] is None for r in first)  # no Q_prev -> no invented action


# ----------------------------------------------------------------------------
# OpenFIGI mapping
# ----------------------------------------------------------------------------


def test_openfigi_us_pass_then_fallback_and_cache_semantics() -> None:
    log: list[list[dict[str, str]]] = []
    figi = mk_figi(log)
    cmap: dict[str, dict[str, Any]] = {}
    stats = si.resolve_cusips([ALPH, NEWC, ZULU, "BADBADBAD"], cmap, figi, NOW)
    assert [len(b) for b in log] == [4, 2]  # one US batch, one fallback batch for the misses
    assert all(j["exchCode"] == "US" for j in log[0]) and all("exchCode" not in j for j in log[1])
    assert cmap[ALPH]["ticker"] == "ALPH" and cmap[ALPH]["source"] == "openfigi_us"
    assert cmap[ZULU]["exch_code"] == "LN" and cmap[ZULU]["source"] == "openfigi_any"
    assert cmap[NEWC]["status"] == "not_found"
    assert "BADBADBAD" not in cmap  # job error: retried next run, never cached
    assert stats["job_errors"] == 1 and stats["pending"] == 0 and figi.status == "ok"
    assert si.security_ids(ZULU, cmap, {"ZULU": "0000000001"})["issuer_cik"] is None  # non-US
    assert si.security_ids(ALPH, cmap, {"ALPH": A}) == {"ticker": "ALPH", "issuer_cik": A,
                                                       "mapping": "mapped"}
    log.clear()  # mapped: never asked again; misses retried only after FIGI_RETRY_MISS_DAYS
    si.resolve_cusips([ALPH, NEWC], cmap, figi, NOW + timedelta(days=5))
    assert log == []
    si.resolve_cusips([ALPH, NEWC], cmap, figi, NOW + timedelta(days=si.FIGI_RETRY_MISS_DAYS + 1))
    assert [j["idValue"] for b in log for j in b] == [NEWC, NEWC]


def test_openfigi_respects_429_reset_header() -> None:
    log: list[list[dict[str, str]]] = []
    sleeps: list[float] = []
    hits = {"n": 0}

    def limited(jobs: list[dict[str, str]]) -> httpx.Response | None:
        hits["n"] += 1
        return httpx.Response(429, headers={"ratelimit-reset": "7"}) if hits["n"] == 1 else None

    figi = mk_figi(log, limited, sleep=sleeps.append)
    cmap: dict[str, dict[str, Any]] = {}
    si.resolve_cusips([ALPH], cmap, figi, NOW)
    assert 7.0 in sleeps and cmap[ALPH]["status"] == "mapped" and figi.requests == 2


def test_openfigi_free_tier_pacing_and_batch_size() -> None:
    figi = OpenFigi(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    assert (figi.batch_size, figi.interval) == (10, 2.5)  # 25 requests / minute
    keyed = OpenFigi("k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    assert (keyed.batch_size, keyed.interval) == (100, 0.25)


def test_openfigi_budget_exhaustion_leaves_the_rest_pending() -> None:
    log: list[list[dict[str, str]]] = []
    figi = mk_figi(log, max_requests=1)
    cmap: dict[str, dict[str, Any]] = {}
    cusips = [ALPH, NEWC] + [f"7777{i:04d}0" for i in range(12)]
    stats = si.resolve_cusips(cusips, cmap, figi, NOW)
    assert figi.status == "budget_exhausted" and figi.requests == 1
    assert set(cmap) == {ALPH}  # misses of the interrupted fallback are not cached
    assert stats["pending"] == len(cusips) - 1  # only ALPH resolved; nothing else cached


def test_openfigi_outage_degrades_without_raising() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    figi = OpenFigi(transport=httpx.MockTransport(down), sleep=lambda s: None)
    cmap: dict[str, dict[str, Any]] = {}
    stats = si.resolve_cusips([ALPH, DLTA], cmap, figi, NOW)
    assert figi.status.startswith("unavailable") and cmap == {} and stats["pending"] == 2
    assert si.resolve_cusips([ALPH], cmap, None, NOW)["pending"] == 1  # mapping disabled


def test_openfigi_request_level_error_is_bisected() -> None:
    log: list[list[dict[str, str]]] = []
    poison = "99999Z999"

    def flaky(jobs: list[dict[str, str]]) -> httpx.Response | None:
        if len(jobs) > 1 and any(j["idValue"] == poison for j in jobs):
            return httpx.Response(200, json=[{"error": "There was an error while processing "
                                                       "this request."}])
        if [j["idValue"] for j in jobs] == [poison]:
            return httpx.Response(200, json=[{"error": "There was an error while processing "
                                                       "this request."}])
        return None

    figi = mk_figi(log, flaky)
    cmap: dict[str, dict[str, Any]] = {}
    stats = si.resolve_cusips([ALPH, DLTA, poison, BRVO], cmap, figi, NOW)
    assert figi.status == "ok"
    assert {c for c, e in cmap.items() if e["status"] == "mapped"} == {ALPH, DLTA, BRVO}
    assert poison not in cmap and stats["job_errors"] == 1 and stats["pending"] == 0


# ----------------------------------------------------------------------------
# End-to-end run (synthetic EDGAR + mocked OpenFIGI) next to the offline Radar sync
# ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def run13f(synced: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    live_root = synced["live_root"]
    fake = FakeEdgar()
    figi_log: list[list[dict[str, str]]] = []
    registry = [si.REGISTRY_BY_CIK[M1], si.REGISTRY_BY_CIK[M2]]
    with no_network_guard() as guard:
        client = fake.client(live_root)
        figi = mk_figi(figi_log)
        try:
            p1 = si.run(live_root=live_root, client=client, figi=figi, now=NOW,
                        registry=registry, workers=2)
        finally:
            client.close()
            figi.close()
        first = list(fake.requests)
        fake.requests.clear()
        client = fake.client(live_root)
        try:  # second run: everything cached, OpenFIGI disabled
            p2 = si.run(live_root=live_root, client=client, use_figi=False, now=NOW,
                        registry=registry, workers=2)
        finally:
            client.close()
    assert guard["attempts"] == 0
    serving = live_root / "serving"
    return {"live_root": live_root, "serving": serving, "p1": p1, "p2": p2, "first": first,
            "second": list(fake.requests), "figi_log": figi_log,
            "m1": json.loads((serving / "managers" / f"{M1}.json").read_text(encoding="utf-8")),
            "m2": json.loads((serving / "managers" / f"{M2}.json").read_text(encoding="utf-8"))}


def _h(d: dict[str, Any], cusip: str) -> dict[str, Any]:
    return next(h for h in d["holdings"] if h["cusip"] == cusip)


def test_run_downloads_two_periods_and_is_incremental(run13f: dict[str, Any]) -> None:
    first = run13f["first"]
    assert not any("000095012326000001" in u for u in first)  # Q1: outside the 2 periods
    assert not any("000095012326000099" in u for u in first)  # SC 13G/A: never fetched
    assert sum(u.endswith("infotable.xml") for u in first) == 6
    assert run13f["second"] == []  # submissions < 24 h, filings + tickers cached
    raw = run13f["live_root"] / si.RAW_DIRNAME / M1 / "0000950123-26-000003" / "infotable.xml"
    assert raw.is_file()
    assert run13f["p2"]["consensus"] == run13f["p1"]["consensus"]
    cmap = json.loads((run13f["live_root"] / si.CUSIP_MAP_FILE).read_text(encoding="utf-8"))
    assert cmap["cusips"][ALPH]["ticker"] == "ALPH"
    assert cmap["cusips"][NEWC]["status"] == "not_found"


def test_run_manager_m1_deltas(run13f: dict[str, Any]) -> None:
    m1 = run13f["m1"]
    assert (m1["period"], m1["prev_period"], m1["periods_consecutive"]) == (
        "2026-09-30", "2026-06-30", True)
    assert m1["value_usd"] == 18000 + 32064 + 2000 and m1["n_positions"] == 3
    a = _h(m1, ALPH)
    assert (a["action"], a["shares"], a["prev_shares"], a["n_rows"]) == ("ADD", 1500, 1000, 2)
    assert (a["ticker"], a["issuer_cik"]) == ("ALPH", A)
    assert _h(m1, DLTA)["action"] == "HOLD"
    n = _h(m1, NEWC)
    assert (n["action"], n["ticker"], n["mapping"]) == ("NEW", None, "not_found")
    z = _h(m1, ZULU)
    assert (z["action"], z["mapping"], z["issuer_cik"]) == ("SOLD_OUT", "mapped_non_us", None)
    assert m1["counts"] == {"NEW": 1, "ADD": 1, "HOLD": 1, "REDUCE": 0, "SOLD_OUT": 1}
    assert m1["options"]["n_rows"] == 1 and m1["principal"]["n_rows"] == 1
    codes = sorted(e["code"] for e in m1["quality_events"])
    assert codes == ["missing_cusip", "non_positive_shares"]
    assert m1["sec_url"].startswith("https://www.sec.gov/Archives/edgar/data/1067983/")


def test_run_manager_m2_amendments(run13f: dict[str, Any]) -> None:
    m2 = run13f["m2"]
    assert m2["amendments_applied"] == 2
    assert m2["accession"] == "0001112520-26-000004"  # the RESTATEMENT is the base
    assert _h(m2, ALPH)["action"] == "HOLD"  # 200 (Q2) vs 200 restated (not 100)
    assert _h(m2, DLTA)["action"] == "NEW"
    assert _h(m2, BRVO)["action"] == "SOLD_OUT"  # added by the Q2 NEW HOLDINGS amendment
    roles = {s["accession"]: s["role"] for f in m2["filings"] for s in f["sources"]}
    assert roles == {"0001112520-26-000004": "base", "0001112520-26-000003": "superseded",
                     "0001112520-26-000002": "added", "0001112520-26-000001": "base"}


def test_run_consensus(run13f: dict[str, Any]) -> None:
    p = run13f["p1"]
    rows = {r["cusip"]: r for r in p["consensus"]}
    a = rows[ALPH]
    assert (a["n_holders"], a["value_usd"], a["n_add"], a["n_hold"]) == (2, 20400, 1, 1)
    assert a["net_buyers"] == 1 and a["issuer_cik"] == A
    assert rows[DLTA]["n_holders"] == 2 and rows[DLTA]["n_new"] == 1
    assert rows[ZULU]["n_holders"] == 0 and rows[ZULU]["n_sold_out"] == 1
    assert rows[BRVO]["n_holders"] == 0 and rows[BRVO]["net_buyers"] == -1
    assert p["n_securities"] == 3 and p["managers_ok"] == 2 and p["latest_period"] == "2026-09-30"
    assert [r["cusip"] for r in p["consensus"]][:2] == [DLTA, ALPH]  # by n_holders, then USD
    assert p["cusip_mapping"]["openfigi"]["requests"] == 2
    assert len(run13f["figi_log"]) == 2
    assert {f["accession"] for f in p["filings_recent"]} == {
        "0000950123-26-000003", "0001112520-26-000003", "0001112520-26-000004"}


def test_run_rejects_bad_arguments(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        si.run(live_root=tmp_path, rate=7, client=None)
    with pytest.raises(ValueError):
        si.run(live_root=tmp_path, figi_max_requests=-1)


def test_registry_is_curated_and_verified() -> None:
    assert 40 <= len(si.REGISTRY) <= 50
    assert len({m.cik for m in si.REGISTRY}) == len(si.REGISTRY)
    assert all(len(m.cik) == 10 and m.cik.isdigit() for m in si.REGISTRY)
    assert 3 <= sum(m.focus == "latam" for m in si.REGISTRY) <= 5


# ----------------------------------------------------------------------------
# Serving: API <-> static export, Radar cross, feed
# ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def served(run13f: dict[str, Any], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    serving = run13f["serving"]
    out = tmp_path_factory.mktemp("si_export") / "dist"
    out_url = tmp_path_factory.mktemp("si_export_url") / "dist"
    with no_network_guard() as guard:
        export_static.export(serving, DEFAULT_WEB_DIR, out, now=NOW)
        export_static.export(serving, DEFAULT_WEB_DIR, out_url, now=NOW,
                             app_url="https://insider.example.app")
    assert guard["attempts"] == 0
    empty = tmp_path_factory.mktemp("si_no_sync")
    api = TestClient(create_app(serving))
    old = os.environ.pop("PUBLIC_APP_URL", None)
    try:  # TestClient opens a loopback socketpair on Windows: collect answers outside the guard
        res = {
            "collection": api.get("/api/superinvestors"),
            "m1": api.get(f"/api/superinvestors/{M1}"),
            "m2": api.get(f"/api/superinvestors/{M2}"),
            "unknown": api.get("/api/superinvestors/0000000001"),
            "not_run": api.get("/api/superinvestors/0001061768"),  # registry, no data
            "feed": api.get("/feed.xml"),
            "clusters_all": api.get("/api/radar/clusters"),
            "clusters_si": api.get("/api/radar/clusters", params={"superinvestors_only": "true"}),
            "singles_si": api.get("/api/radar/singles", params={"superinvestors_only": "true"}),
            "no_data": TestClient(create_app(empty)).get("/api/superinvestors"),
        }
    finally:
        if old is not None:
            os.environ["PUBLIC_APP_URL"] = old
    return {"out": out, "out_url": out_url, **res}


def test_api_superinvestors_matches_static_export_byte_for_byte(served: dict[str, Any]) -> None:
    r = served["collection"]
    assert r.status_code == 200
    assert r.content == (served["out"] / "data" / "superinvestors.json").read_bytes()
    for k, cik in (("m1", M1), ("m2", M2)):
        assert served[k].status_code == 200
        assert served[k].content == (served["out"] / "data" / "managers" / f"{cik}.json"
                                     ).read_bytes()
    assert served["unknown"].status_code == 404 and served["not_run"].status_code == 404
    m = json.loads((served["out"] / "data" / "manifest.json").read_text(encoding="utf-8"))
    assert m["manager_ciks"] == [M1, M2]
    assert m["datasets"]["superinvestors"]["n_crosses"] == r.json()["n_crosses"]
    assert m["datasets"]["feed"] == {"file": "feed.xml", "format": "atom", "app_url": None}


def test_cross_13f_x_form4(served: dict[str, Any]) -> None:
    body = served["collection"].json()
    assert body["radar_synced"] is True
    crosses = body["crosses"]
    assert crosses[0]["issuer_cik"] == A and crosses[0]["radar"]["best_tier"] == "primary_cluster"
    assert {c["issuer_cik"] for c in crosses} <= {A, D}
    assert body["n_crosses"] == len(crosses)
    alpha = crosses[0]
    assert alpha["n_managers"] == 2 and alpha["radar"]["has_l5"] is True
    assert alpha["radar"]["buyers"]  # Form 4 buyer names from the clean (L5) rows
    rows = {r["cusip"]: r for r in body["consensus"]}
    assert rows[ALPH]["radar"]["issuer_cik"] == A
    assert rows[BRVO]["radar"]["has_l5"] is True  # B is in the Radar, but nobody holds it now
    assert B not in {c["issuer_cik"] for c in crosses}
    assert rows[ZULU]["radar"] is None
    h = {x["cusip"]: x for x in served["m1"].json()["holdings"]}
    assert h[ALPH]["radar"]["has_dossier"] is True and h[NEWC]["radar"] is None


def test_radar_superinvestors_only_filter(served: dict[str, Any]) -> None:
    all_ciks = {x["issuer_cik"] for x in served["clusters_all"].json()["items"]}
    si_ciks = {x["issuer_cik"] for x in served["clusters_si"].json()["items"]}
    assert B in all_ciks and A in all_ciks
    assert A in si_ciks and B not in si_ciks and si_ciks <= {A, D}
    assert {x["issuer_cik"] for x in served["singles_si"].json()["items"]} <= {A, D}


def test_api_degrades_before_the_first_13f_run(served: dict[str, Any]) -> None:
    r = served["no_data"]
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_data" and body["consensus"] == [] and body["crosses"] == []
    assert len(body["managers"]) == len(si.REGISTRY) == body["managers_monitored"]


def test_export_without_13f_run_writes_no_data(synced: dict[str, Any],  # noqa: F811
                                               tmp_path: Path) -> None:
    serving = tmp_path / "serving"
    shutil.copytree(synced["serving"], serving,
                    ignore=shutil.ignore_patterns(si.SERVING_FILE, si.MANAGERS_DIRNAME))
    out = tmp_path / "dist"
    export_static.export(serving, DEFAULT_WEB_DIR, out, now=NOW)
    data = json.loads((out / "data" / "superinvestors.json").read_text(encoding="utf-8"))
    assert data["status"] == "no_data" and not (out / "data" / "managers").exists()
    ET.fromstring((out / "feed.xml").read_bytes())  # still a valid feed (clusters only)


ATOM = "{http://www.w3.org/2005/Atom}"


def _feed(content: bytes) -> ET.Element:
    root = ET.fromstring(content)
    assert root.tag == f"{ATOM}feed"
    for tag in ("id", "title", "updated", "author"):
        assert root.find(f"{ATOM}{tag}") is not None
    return root


def test_feed_is_valid_atom_with_sec_only_links(served: dict[str, Any]) -> None:
    static = (served["out"] / "feed.xml").read_bytes()
    assert served["feed"].status_code == 200
    assert served["feed"].headers["content-type"].startswith("application/atom+xml")
    assert served["feed"].content == static
    root = _feed(static)
    entries = root.findall(f"{ATOM}entry")
    ids = [e.findtext(f"{ATOM}id") for e in entries]
    assert len(ids) == len(set(ids))
    cats = [e.find(f"{ATOM}category").get("term") for e in entries]
    assert cats.count("primary_cluster") == 1 and cats.count("13f") == 3
    updated = [e.findtext(f"{ATOM}updated") for e in entries]
    assert updated == sorted(updated, reverse=True)
    assert root.findtext(f"{ATOM}updated") == updated[0]  # deterministic, not wall clock
    for e in entries:
        for link in e.findall(f"{ATOM}link"):
            assert link.get("href", "").startswith(("https://www.sec.gov/",
                                                    "https://data.sec.gov/"))
        assert "rendimiento" not in (e.findtext(f"{ATOM}summary") or "").lower()
    idx = (served["out"] / "index.html").read_text(encoding="utf-8")
    assert 'rel="alternate" type="application/atom+xml"' in idx and 'href="feed.xml"' in idx


def test_feed_with_public_app_url(served: dict[str, Any]) -> None:
    root = _feed((served["out_url"] / "feed.xml").read_bytes())
    assert root.findtext(f"{ATOM}id") == "https://insider.example.app/feed.xml"
    for e in root.findall(f"{ATOM}entry"):
        alt = e.find(f"{ATOM}link[@rel='alternate']").get("href")
        rel = e.find(f"{ATOM}link[@rel='related']").get("href")
        assert alt.startswith("https://insider.example.app/#/")
        assert rel.startswith("https://www.sec.gov/")


def test_feed_escapes_edgar_text_and_rejects_non_https_app_url(
        monkeypatch: pytest.MonkeyPatch) -> None:
    cluster = {"tier": "primary_cluster", "cluster_id": "c1", "issuer_cik": A,
               "ticker": "<b>X</b>", "issuer_name": "A & B <i>", "edgar_name": "A & B <i>",
               "total_usd": 12345.0, "n_units_ge_10k": 3, "buyer_names": ["O'NEIL & <SON>"],
               "trigger_acceptance_utc": "2026-12-01T13:30:00Z", "first_tx_date": "2026-11-28",
               "last_tx_date": "2026-11-30", "trigger_acceptance_et": "2026-12-01T08:30:00-05:00",
               "entry_window_label": "Pre-market", "tier_rule": "rule",
               "trigger_sec_url": "javascript:alert(1)"}
    xml = feed.build_feed([cluster], si.no_data_payload())
    root = _feed(xml.encode())
    e = root.find(f"{ATOM}entry")
    assert "<b>X</b>" in e.findtext(f"{ATOM}title")  # literal text, escaped on the wire
    assert "<b>" not in xml and "&lt;b&gt;" in xml
    assert e.find(f"{ATOM}link") is None  # non-sec.gov URL dropped
    monkeypatch.setenv("PUBLIC_APP_URL", "http://insecure.example")
    with pytest.raises(feed.FeedConfigError):
        feed.app_url_from_env()
    monkeypatch.setenv("PUBLIC_APP_URL", "https://ok.example/")
    assert feed.app_url_from_env() == "https://ok.example"
    monkeypatch.delenv("PUBLIC_APP_URL")
    assert feed.app_url_from_env() is None


# ----------------------------------------------------------------------------
# Sync integration + workflow
# ----------------------------------------------------------------------------


def test_sync_main_isolates_a_failing_13f_step(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(live_sync, "run", lambda **kw: {"duration_seconds": 0.1, "counts": {}})

    def boom(**kw: Any) -> dict[str, Any]:
        calls.append(kw)
        raise RuntimeError("EDGAR down")

    monkeypatch.setattr(si, "run", boom)
    assert live_sync.main(["--days", "3", "--ar-days", "0", "--si-figi-max-requests", "0",
                           "--si-submissions-max-age-hours", "12"]) == 0
    assert calls[0]["figi_max_requests"] == 0 and calls[0]["use_figi"] is False
    assert calls[0]["submissions_max_age_hours"] == 12


def test_workflow_caches_13f_and_never_prunes_it() -> None:
    wf = (PROJECT_ROOT / ".github" / "workflows" / "live_sync_deploy.yml").read_text(
        encoding="utf-8")
    assert "CACHE_PREFIX: live-data-v2-" in wf
    assert wf.count("            data/live/13f\n") == 2  # restore + save paths
    assert "find data/live/13f" not in wf  # outside raw/ and indexes/: never pruned
    assert "--si-submissions-max-age-hours 24" in wf
    assert "OPENFIGI_API_KEY: ${{ secrets.OPENFIGI_API_KEY }}" in wf
    assert "PUBLIC_APP_URL: ${{ vars.PUBLIC_APP_URL }}" in wf
