"""Argentina watchlist monitor (``live/argentina.py``), ``GET /api/argentina`` and its export.

100 % offline: submissions JSON and Form 4 filings come from an ``httpx.MockTransport`` and every
run happens under the socket guard. The synthetic Form 4s use the same SGML header + ownership
XML structure as ``test_live_t5.py`` (parsed by the frozen v3 parser), with explicit
transaction codes so P, S, A and M rows can be told apart.
"""

from __future__ import annotations

import json
import re
import shutil
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from insider_intel.api.app import DEFAULT_WEB_DIR, create_app
from insider_intel.edgar.client import PROJECT_ROOT, RateLimiter, SecClient
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.live import argentina as ar
from insider_intel.live import export_static, superinvestors
from insider_intel.live import sync as live_sync
from test_live_t5 import synced  # noqa: F401  (module-scoped offline Radar sync fixture)

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

UA = "Test Runner test@example.com"
TODAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
YPF, GGAL, MELI = "0000904851", "0001114700", "0001099590"
OUTSIDER = "0009999901"  # not on the watchlist


@pytest.fixture(autouse=True)
def offline() -> Iterator[None]:
    with no_network_guard() as guard:
        yield
    assert guard["attempts"] == 0


# ----------------------------------------------------------------------------
# Synthetic EDGAR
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
    code: str
    day: str
    shares: str
    price: str
    ad: str = "A"
    fn: str | None = None


def _fn_ref(fid: str | None) -> str:
    return f'<footnoteId id="{fid}"/>' if fid else ""


@dataclass
class F4:
    acc: str
    issuer: str
    issuer_name: str
    ticker: str
    owners: list[Own]
    txs: list[Tx]
    accepted: str  # YYYYMMDDHHMMSS (ET wall clock)
    doc: str = "4"
    original: str | None = None
    aff: str = "0"
    footnotes: dict[str, str] = field(default_factory=dict)
    listed_by: tuple[str, ...] = ()

    @property
    def filed(self) -> date:
        return datetime.strptime(self.accepted[:8], "%Y%m%d").date()

    def text(self) -> str:
        b = lambda v: "1" if v else "0"  # noqa: E731
        hdr = "".join(
            f"REPORTING-OWNER:\t\n\n\tOWNER DATA:\t\n\t\tCOMPANY CONFORMED NAME:\t\t\t{o.name}\n"
            f"\t\tCENTRAL INDEX KEY:\t\t\t{o.cik}\n\n\tFILING VALUES:\n\t\tFORM TYPE:\t\t"
            f"{self.doc}\n\t\tSEC ACT:\t\t1934 Act\n\t\tSEC FILE NUMBER:\t001-99999\n\n"
            for o in self.owners)
        owners = "".join(
            f"<reportingOwner><reportingOwnerId><rptOwnerCik>{o.cik}</rptOwnerCik>"
            f"<rptOwnerName>{o.name}</rptOwnerName></reportingOwnerId>"
            f"<reportingOwnerRelationship><isDirector>{b(o.director)}</isDirector>"
            f"<isOfficer>{b(o.officer)}</isOfficer><isTenPercentOwner>{b(o.ten)}"
            f"</isTenPercentOwner><isOther>0</isOther><officerTitle>{o.title}</officerTitle>"
            f"</reportingOwnerRelationship></reportingOwner>" for o in self.owners)
        txs = "".join(
            f"<nonDerivativeTransaction><securityTitle><value>Class D Shares</value>"
            f"</securityTitle><transactionDate><value>{t.day}</value></transactionDate>"
            f"<transactionCoding><transactionFormType>4</transactionFormType>"
            f"<transactionCode>{t.code}</transactionCode><equitySwapInvolved>0"
            f"</equitySwapInvolved></transactionCoding><transactionAmounts><transactionShares>"
            f"<value>{t.shares}</value>{_fn_ref(t.fn)}"
            f"</transactionShares><transactionPricePerShare><value>{t.price}</value>"
            f"</transactionPricePerShare><transactionAcquiredDisposedCode><value>{t.ad}</value>"
            f"</transactionAcquiredDisposedCode></transactionAmounts><postTransactionAmounts>"
            f"<sharesOwnedFollowingTransaction><value>90000</value>"
            f"</sharesOwnedFollowingTransaction></postTransactionAmounts><ownershipNature>"
            f"<directOrIndirectOwnership><value>D</value></directOrIndirectOwnership>"
            f"</ownershipNature></nonDerivativeTransaction>" for t in self.txs)
        fns = "".join(f'<footnote id="{k}">{v}</footnote>' for k, v in self.footnotes.items())
        orig = (f"<dateOfOriginalSubmission>{self.original}</dateOfOriginalSubmission>"
                if self.original else "")
        return (
            f"<SEC-DOCUMENT>{self.acc}.txt : {self.filed:%Y%m%d}\n"
            f"<SEC-HEADER>{self.acc}.hdr.sgml : {self.filed:%Y%m%d}\n"
            f"<ACCEPTANCE-DATETIME>{self.accepted}\n"
            f"ACCESSION NUMBER:\t\t{self.acc}\nCONFORMED SUBMISSION TYPE:\t{self.doc}\n"
            f"PUBLIC DOCUMENT COUNT:\t\t1\nCONFORMED PERIOD OF REPORT:\t{self.txs[0].day}\n"
            f"FILED AS OF DATE:\t\t{self.filed:%Y%m%d}\n\n{hdr}"
            f"ISSUER:\t\t\n\n\tCOMPANY DATA:\t\n\t\tCOMPANY CONFORMED NAME:\t\t\t"
            f"{self.issuer_name}\n\t\tCENTRAL INDEX KEY:\t\t\t{self.issuer}\n</SEC-HEADER>\n"
            f"<DOCUMENT>\n<TYPE>{self.doc}\n<SEQUENCE>1\n<TEXT>\n<XML>\n"
            f'<?xml version="1.0"?>\n<ownershipDocument><schemaVersion>X0508</schemaVersion>'
            f"<documentType>{self.doc}</documentType><periodOfReport>{self.txs[0].day}"
            f"</periodOfReport>{orig}<notSubjectToSection16>0</notSubjectToSection16>"
            f"<issuer><issuerCik>{self.issuer}</issuerCik><issuerName>{self.issuer_name}"
            f"</issuerName><issuerTradingSymbol>{self.ticker}</issuerTradingSymbol></issuer>"
            f"{owners}<aff10b5One>{self.aff}</aff10b5One><nonDerivativeTable>{txs}"
            f"</nonDerivativeTable><footnotes>{fns}</footnotes><remarks></remarks>"
            f"</ownershipDocument>\n</XML>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n")


DIR = Own("0008800001", "PEREZ JUAN", director=True)
CFO = Own("0008800002", "GOMEZ ANA", officer=True, title="Chief Financial Officer")
FUND = Own("0008800003", "PAMPA HOLDINGS LP", ten=True)
FILINGS = [
    # tiny single buy before the open: no cluster, no USD floor -> it must be listed
    F4("0008800001-26-000001", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [DIR],
       [Tx("P", "2026-11-30", "100", "1.50")], "20261201083000"),
    # 10b5-1 buy: tagged, never hidden
    F4("0008800002-26-000001", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [CFO],
       [Tx("P", "2026-11-20", "1000", "30.00", fn="F1")], "20261121101500",
       footnotes={"F1": "Purchased under a Rule 10b5-1 trading plan adopted May 2026."}),
    # open-market sale
    F4("0008800001-26-000002", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [DIR],
       [Tx("S", "2026-11-10", "500", "31.00", ad="D")], "20261111170000"),
    # original + 4/A restating the same day (price 20.00 -> 20.50): counted once
    F4("0008800001-26-000003", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [DIR],
       [Tx("P", "2026-10-01", "2000", "20.00")], "20261002120000"),
    F4("0008800001-26-000004", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [DIR],
       [Tx("P", "2026-10-01", "2000", "20.50")], "20261005093000", doc="4/A",
       original="2026-10-02"),
    # grant (A, price 0) + option exercise (M): only in "all Form 4"
    F4("0008800002-26-000002", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [CFO],
       [Tx("A", "2026-06-01", "5000", "0"), Tx("M", "2026-06-01", "1000", "12.00")],
       "20260602160000"),
    # 10% owner only: listed with the flag
    F4("0008800003-26-000001", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [FUND],
       [Tx("P", "2026-09-01", "50000", "25.00")], "20260902140000"),
    # outside the 270-day window: never downloaded
    F4("0008800001-26-000009", YPF, "YPF SOCIEDAD ANONIMA", "YPF", [DIR],
       [Tx("P", "2026-02-01", "10", "20.00")], "20260202120000"),
    # GGAL listed it as a reporting owner of another company: skipped, counted
    F4("0001114700-26-000001", OUTSIDER, "OTHER CORP", "OTHR",
       [Own(GGAL, "GRUPO FINANCIERO GALICIA SA", ten=True)],
       [Tx("P", "2026-11-02", "10", "5.00")], "20261103110000"),
    # GGAL buy, listed by both GGAL and YPF submissions: processed once
    F4("0008800004-26-000001", GGAL, "GRUPO FINANCIERO GALICIA SA", "GGAL",
       [Own("0008800004", "MORET SILVESTRE", director=True)],
       [Tx("P", "2026-07-08", "224000", "5.36")], "20260713194600", listed_by=(YPF,)),
    # IRSA-style sale declared in pesos (no conversion) next to one the filer converted to USD:
    # both are S rows; only the converted one carries value_usd
    F4("0008800004-26-000002", GGAL, "GRUPO FINANCIERO GALICIA SA", "GGAL",
       [Own("0008800004", "MORET SILVESTRE", director=True)],
       [Tx("S", "2026-11-05", "1000", "2156.03", ad="D", fn="F1"),
        Tx("S", "2026-11-05", "200", "1.45", ad="D", fn="F2")], "20261106170000",
       footnotes={"F1": "The price reported is in Argentine pesos.",
                  "F2": "Price converted from Argentine pesos to U.S. dollars at the BNA rate."}),
    # MELI filing already cached by the Radar sync: read from raw/filings/, no request
    F4("0008800005-26-000001", MELI, "MERCADOLIBRE INC", "MELI",
       [Own("0008800005", "GALPERIN MARCOS", director=True, officer=True,
            title="Chief Executive Officer")],
       [Tx("P", "2026-11-25", "10", "1900.00")], "20261126163000"),
]
BY_ACC = {f.acc: f for f in FILINGS}
RADAR_CACHED = "0008800005-26-000001"


def _submissions(cik: str, name: str, forms_extra: list[str]) -> dict[str, Any]:
    fs = [f for f in FILINGS if f.issuer == cik or cik in f.listed_by
          or (cik == GGAL and f.issuer == OUTSIDER)]
    return {"cik": str(int(cik)), "name": name, "entityType": "operating", "sic": "2911",
            "sicDescription": "Petroleum Refining", "tickers": [], "exchanges": ["NYSE"],
            "filings": {"recent": {
                "accessionNumber": [f.acc for f in fs] + ["0000000000-26-000001"],
                "form": [f.doc for f in fs] + forms_extra[:1],
                "filingDate": [f.filed.isoformat() for f in fs] + ["2026-04-30"]},
                "files": []}}


SUBMISSIONS = {YPF: _submissions(YPF, "YPF SOCIEDAD ANONIMA", ["20-F"]),
               GGAL: _submissions(GGAL, "GRUPO FINANCIERO GALICIA SA", ["20-F"]),
               MELI: _submissions(MELI, "MERCADOLIBRE INC", ["10-K"])}


class FakeEdgar:
    def __init__(self) -> None:
        self.requests: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        self.requests.append(url)
        if m := re.search(r"data\.sec\.gov/submissions/CIK(\d{10})\.json$", url):
            sub = SUBMISSIONS.get(m.group(1))
            return httpx.Response(200, json=sub) if sub else httpx.Response(404)
        if m := re.search(r"/Archives/edgar/data/\d+/(?:\d{18}/)?(\d{10}-\d{2}-\d{6})\.txt$",
                          url):
            f = BY_ACC.get(m.group(1))
            return httpx.Response(200, content=f.text().encode()) if f else httpx.Response(404)
        return httpx.Response(404)

    def client(self, live_root: Path) -> SecClient:
        return SecClient(UA, cache_root=live_root, rate_limiter=RateLimiter(max_calls=10**6),
                         transport=httpx.MockTransport(self.handler), sleep=lambda s: None)


def _run(fake: FakeEdgar, live_root: Path, research: Path) -> dict[str, Any]:
    with no_network_guard() as guard:
        client = fake.client(live_root)
        try:
            payload = ar.run(days=270, workers=3, live_root=live_root, today=TODAY,
                             client=client, research_submissions_dir=research, now=NOW)
        finally:
            client.close()
    assert guard["attempts"] == 0
    return payload


@pytest.fixture(scope="module")
def ar_run(synced: dict[str, Any], tmp_path_factory: pytest.TempPathFactory  # noqa: F811
           ) -> dict[str, Any]:
    live_root = synced["live_root"]  # next to the offline Radar sync (dossiers + export)
    research = tmp_path_factory.mktemp("ar_research")
    radar_copy = live_root / live_sync.filing_relpath(RADAR_CACHED)
    radar_copy.parent.mkdir(parents=True, exist_ok=True)
    radar_copy.write_text(BY_ACC[RADAR_CACHED].text(), encoding="utf-8")
    fake = FakeEdgar()
    p1 = _run(fake, live_root, research)
    first = list(fake.requests)
    fake.requests.clear()
    p2 = _run(fake, live_root, research)
    return {"live_root": live_root, "p1": p1, "p2": p2, "first": first,
            "second": list(fake.requests),
            "stored": json.loads((live_root / "serving" / ar.SERVING_FILE)
                                 .read_text(encoding="utf-8"))}


def _rows(p: dict[str, Any], acc: str) -> list[dict[str, Any]]:
    return [x for x in p["transactions"] if x["accession_number"] == acc]


# ----------------------------------------------------------------------------
# Watchlist table
# ----------------------------------------------------------------------------


def test_watchlist_is_the_verified_static_table() -> None:
    tickers = [w.ticker for w in ar.WATCHLIST]
    assert tickers == ["YPF", "PAM", "VIST", "TGS", "EDN", "CEPU", "GGAL", "BMA", "BBAR", "SUPV",
                       "CRESY", "IRS", "AGRO", "BIOX", "LOMA", "TEO", "CAAP", "MELI", "GLOB"]
    assert len({w.cik for w in ar.WATCHLIST}) == 19
    assert all(re.fullmatch(r"\d{10}", w.cik) for w in ar.WATCHLIST)
    assert all(w.sector in ar.SECTORS for w in ar.WATCHLIST)
    assert {w.ticker for w in ar.WATCHLIST if w.regime == "US-domiciled"} == {"MELI"}
    assert ar.WATCH_BY_CIK[YPF].ticker == "YPF" and ar.WATCH_BY_CIK[GGAL].ticker == "GGAL"


# ----------------------------------------------------------------------------
# Ingestion + light rules
# ----------------------------------------------------------------------------


def test_run_isolated_window_and_cache(ar_run: dict[str, Any]) -> None:
    live_root, p, first = ar_run["live_root"], ar_run["p1"], ar_run["first"]
    assert all(u.startswith(("https://www.sec.gov/", "https://data.sec.gov/")) for u in first)
    # 19 submissions requests (16 answer 404 -> per-issuer degradation, never a crash)
    assert sum("/submissions/CIK" in u for u in first) == 19
    assert not any("0008800001-26-000009" in u for u in first)  # outside the window
    assert not any(RADAR_CACHED in u for u in first)  # reused from the Radar cache
    assert p["from_radar_cache"] == 1
    fetched = [u for u in first if u.endswith(".txt")]
    assert len(fetched) == len({u.rsplit("/", 1)[-1] for u in fetched}) == 10  # once each
    stored = sorted(q.name for q in (live_root / "raw" / "argentina").rglob("*.txt"))
    assert len(stored) == 10 and f"{RADAR_CACHED}.txt" not in stored
    assert p["window_start"] == "2026-03-09" and p["window_end"] == "2026-12-03"
    assert p["skipped_as_reporting_owner"] == 1 and p["failures"] == []
    assert p["total_form4_filings"] == 10
    # idempotent: fresh submissions + immutable filings -> the next run only retries the 16
    # unavailable submissions JSON, never a filing
    second = ar_run["second"]
    assert len(second) == 16 and all("/submissions/CIK" in u for u in second)
    assert ar_run["p2"]["transactions"] == p["transactions"]
    assert ar_run["stored"] == ar_run["p2"]  # argentina.json holds the latest run


def test_single_small_buy_enters_without_cluster_or_floor(ar_run: dict[str, Any]) -> None:
    (x,) = _rows(ar_run["p1"], "0008800001-26-000001")
    assert x["is_open_market_buy"] and x["transaction_code"] == "P"
    assert x["value_usd"] == 150.0 and x["ticker"] == "YPF" and x["sector"] == "energy"
    assert x["pre_market"] and x["session_label"] == "Pre-market < 09:00 ET"
    assert x["acceptance_et"] == "2026-12-01T08:30:00-05:00"
    assert x["is_director"] and not x["is_c_level"] and x["owner_name"] == "PEREZ JUAN"
    assert x["sec_url"].startswith("https://www.sec.gov/Archives/edgar/data/904851/")


def test_amendment_4a_is_deduplicated(ar_run: dict[str, Any]) -> None:
    p = ar_run["p1"]
    assert _rows(p, "0008800001-26-000003") == []  # superseded original row
    (x,) = _rows(p, "0008800001-26-000004")
    assert x["is_amended_4a"] and x["amends_accession"] == "0008800001-26-000003"
    assert x["price"] == 20.5 and x["is_open_market_buy"]
    assert p["amendments_4a"]["matched"] == 1 and p["amendments_4a"]["rows_superseded"] == 1
    oct_buys = [y for y in p["transactions"] if y["transaction_date"] == "2026-10-01"]
    assert len(oct_buys) == 1


def test_10b5_1_and_ten_percent_are_tagged_not_hidden(ar_run: dict[str, Any]) -> None:
    p = ar_run["p1"]
    (x,) = _rows(p, "0008800002-26-000001")
    assert x["is_open_market_buy"] and x["is_10b5_1"] and x["is_10b5_1_footnote"]
    assert not x["is_10b5_1_checkbox"] and x["is_c_level"]
    assert x["footnotes"] == [{"id": "F1", "text": "Purchased under a Rule 10b5-1 trading "
                                                  "plan adopted May 2026."}]
    (t,) = _rows(p, "0008800003-26-000001")
    assert t["is_open_market_buy"] and t["is_ten_percent_only"] and not t["is_director"]


def test_p_vs_s_vs_other_codes(ar_run: dict[str, Any]) -> None:
    p = ar_run["p1"]
    (s,) = _rows(p, "0008800001-26-000002")
    assert s["transaction_code"] == "S" and s["is_open_market_sell"]
    assert not s["is_open_market_buy"] and s["value_usd"] == 15500.0
    other = _rows(p, "0008800002-26-000002")
    assert [y["transaction_code"] for y in other] == ["A", "M"]  # document order
    assert not any(y["is_open_market_buy"] or y["is_open_market_sell"] for y in other)
    assert next(y for y in other if y["transaction_code"] == "A")["value_usd"] is None
    buys = [y for y in p["transactions"] if y["is_open_market_buy"]]
    assert {y["accession_number"] for y in buys} == {
        "0008800001-26-000001", "0008800002-26-000001", "0008800001-26-000004",
        "0008800003-26-000001", "0008800004-26-000001", RADAR_CACHED}
    assert p["total_buys_p"] == 6 and p["total_sells_s"] == 3
    assert p["total_buys_usd"] == pytest.approx(150 + 30000 + 41000 + 1_250_000 + 1_200_640
                                                + 19000)
    assert p["issuers_with_buys"] == 3 and p["codes"] == {"P": 6, "S": 3, "M": 1, "A": 1}
    accs = [y["acceptance_utc"] for y in p["transactions"]]
    assert accs == sorted(accs, reverse=True)


def test_price_currency_is_read_from_footnotes_never_guessed() -> None:
    pc = ar.price_currency
    assert pc(["The price reported is in Argentine pesos."])[:2] == ("ARS", False)
    assert pc(["Precio en pesos argentinos"])[:2] == ("ARS", False)
    for t in ["The price was converted to U.S. dollars from Argentine Pesos.",
              "U.S. Dollar (USD) equivalent of Argentine Pesos at the closing rate",
              "converted from Argentine pesos to U.S. dollars"]:
        assert pc([t])[:2] == ("USD", True)
    # no currency evidence at all (e.g. YPF award vesting at a peso-looking price): USD as filed
    assert pc(["Represents the vesting of share awards.", ""]) == ("USD", False, None)


def test_price_declared_in_ars_never_enters_usd_totals(ar_run: dict[str, Any]) -> None:
    p = ar_run["p1"]
    ars, conv = _rows(p, "0008800004-26-000002")
    assert ars["is_open_market_sell"] and ars["price_currency"] == "ARS"
    assert ars["value_usd"] is None and ars["value_ars"] == 2_156_030.0
    assert "Argentine pesos" in ars["price_currency_evidence"]
    assert conv["price_currency"] == "USD" and conv["price_converted_from_ars"]
    assert conv["value_usd"] == 290.0 and conv["value_ars"] is None
    assert p["total_sells_usd"] == pytest.approx(15500 + 290)
    assert (p["n_rows_price_in_ars"], p["n_sells_price_in_ars"], p["n_buys_price_in_ars"]) == (
        1, 1, 0)
    w = {x["ticker"]: x for x in p["watchlist"]}
    assert w["GGAL"]["n_sells_s"] == 2 and w["GGAL"]["sells_usd"] == 290.0


def test_watchlist_summary(ar_run: dict[str, Any]) -> None:
    p = ar_run["p1"]
    assert p["issuers_monitored"] == 19 and len(p["watchlist"]) == 19
    w = {x["ticker"]: x for x in p["watchlist"]}
    assert (w["YPF"]["n_buys_p"], w["YPF"]["n_sells_s"], w["YPF"]["n_form4_filings"]) == (4, 1, 7)
    assert w["YPF"]["last_form4_date"] == "2026-12-01" and w["YPF"]["is_fpi_edgar"] is True
    assert w["MELI"]["is_fpi_edgar"] is False and w["MELI"]["n_buys_p"] == 1
    assert w["GGAL"]["n_buys_p"] == 1 and w["GGAL"]["buys_usd"] == 1_200_640.0
    assert w["PAM"]["submissions_source"] == "failed_http_404" and w["PAM"]["n_form4_filings"] == 0
    assert p["last_form4"] == {"ticker": "YPF", "acceptance_et": "2026-12-01T08:30:00-05:00",
                               "filing_date": "2026-12-01"}


def test_serve_payload_has_dossier(tmp_path: Path, ar_run: dict[str, Any]) -> None:
    p = ar.serve_payload(ar_run["live_root"] / "serving", {YPF})
    assert {w["ticker"] for w in p["watchlist"] if w["has_dossier"]} == {"YPF"}
    assert all(x["has_dossier"] == (x["ticker"] == "YPF") for x in p["transactions"])
    empty = ar.serve_payload(tmp_path, set())
    assert empty["status"] == "no_data" and len(empty["watchlist"]) == 19
    assert empty["transactions"] == [] and not any(w["has_dossier"] for w in empty["watchlist"])


def test_run_rejects_bad_arguments(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ar.run(days=0, live_root=tmp_path, client=FakeEdgar().client(tmp_path))
    with pytest.raises(ValueError):
        ar.run(days=270, rate=9, live_root=tmp_path, client=FakeEdgar().client(tmp_path))


# ----------------------------------------------------------------------------
# sync.py integration + workflow
# ----------------------------------------------------------------------------


def test_sync_main_runs_argentina_last(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    meta = {"duration_seconds": 0.1, "counts": {}}
    monkeypatch.setattr(live_sync, "run", lambda **kw: calls.append("sync") or meta)

    def fake_ar(**kw: Any) -> dict[str, Any]:
        calls.append(f"argentina:{kw['days']}")
        return {**ar.no_data_payload(), "failures": [], "duration_seconds": 0.0}

    monkeypatch.setattr(ar, "run", fake_ar)
    # The 13F step (live/superinvestors.py) runs after Argentina; tested in test_live_13f.py.
    monkeypatch.setattr(superinvestors, "run", lambda **kw: calls.append("13f") or {
        **superinvestors.no_data_payload(), "duration_seconds": 0.0})
    assert live_sync.main(["--days", "3", "--no-superinvestors"]) == 0
    assert calls == ["sync", "argentina:270"]
    calls.clear()
    assert live_sync.main(["--days", "3", "--ar-days", "0"]) == 0  # 13F step still runs
    assert calls == ["sync", "13f"]

    def boom(**kw: Any) -> dict[str, Any]:
        raise RuntimeError("EDGAR down")

    monkeypatch.setattr(ar, "run", boom)  # never fails the Radar sync
    assert live_sync.main(["--days", "3"]) == 0


def test_workflow_runs_argentina_and_preserves_its_cache() -> None:
    wf = (PROJECT_ROOT / ".github" / "workflows" / "live_sync_deploy.yml").read_text(
        encoding="utf-8")
    assert "--ar-days 270" in wf
    assert '-not -path "data/live/raw/argentina/*"' in wf
    assert 'find data/live/raw/argentina -type f -mtime "+${AR_KEEP}" -delete' in wf
    assert "data/live/raw\n" in wf  # raw/argentina/ is inside the cached path


# ----------------------------------------------------------------------------
# API + static export (byte parity)
# ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def served(ar_run: dict[str, Any], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    serving = ar_run["live_root"] / "serving"
    out = tmp_path_factory.mktemp("ar_export") / "dist"
    with no_network_guard() as guard:
        export_static.export(serving, DEFAULT_WEB_DIR, out, now=NOW)
    assert guard["attempts"] == 0
    empty = tmp_path_factory.mktemp("ar_no_sync")
    # TestClient opens a loopback socketpair on Windows: collect answers outside the guard.
    return {"out": out,
            "api": TestClient(create_app(serving)).get("/api/argentina"),
            "no_data": TestClient(create_app(empty)).get("/api/argentina")}


def test_api_argentina_matches_static_export_byte_for_byte(served: dict[str, Any]) -> None:
    r = served["api"]
    assert r.status_code == 200
    static = served["out"] / "data" / "argentina.json"
    assert r.content == static.read_bytes()
    body = r.json()
    assert body["status"] == "ok" and body["total_buys_p"] == 6
    assert all(w["has_dossier"] is False for w in body["watchlist"])  # no AR issuer in Radar
    m = json.loads((served["out"] / "data" / "manifest.json").read_text(encoding="utf-8"))
    assert m["datasets"]["argentina"] == {
        "file": "argentina.json", "schema_version": 1, "status": "ok",
        "generated_at_utc": NOW.isoformat(), "window_days": 270,
        "n_transactions": len(body["transactions"])}


def test_api_argentina_degrades_without_sync(served: dict[str, Any]) -> None:
    r = served["no_data"]
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_data" and body["issuers_monitored"] == 19
    assert body["transactions"] == [] and len(body["watchlist"]) == 19


def test_export_without_argentina_run_writes_no_data(synced: dict[str, Any],  # noqa: F811
                                                     tmp_path: Path) -> None:
    serving = tmp_path / "serving"
    shutil.copytree(synced["serving"], serving)
    (serving / ar.SERVING_FILE).unlink(missing_ok=True)
    out = tmp_path / "dist"
    export_static.export(serving, DEFAULT_WEB_DIR, out, now=NOW)
    data = json.loads((out / "data" / "argentina.json").read_text(encoding="utf-8"))
    assert data["status"] == "no_data" and len(data["watchlist"]) == 19
