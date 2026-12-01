"""T3a tests: Kenneth French daily parser and EDGAR submissions security master. Fully offline
(synthetic fixtures + httpx.MockTransport; the socket guard is active where I/O happens)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date, timedelta

import httpx
import polars as pl
import pytest

from insider_intel.edgar.client import RateLimiter, SecClient
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.market import edgar_master as em
from insider_intel.market import ff_factors as ff

FF5, MOM, STREV = ff.FILES
UA = "Test Researcher test@example.com"

# ----------------------------------------------------------------------------
# Kenneth French parser
# ----------------------------------------------------------------------------

FF5_CSV = """This file was created by CMPT_ME_BEME_OP_INV_RETS_DAILY using the 202509 CRSP database.
The 1-month TBill return is from Ibbotson and Associates Inc.

,Mkt-RF,SMB,HML,RMW,CMA,RF
20190102,   0.50,   -0.20,    1.00,   -0.01,    0.15,    0.010
20190103,  -2.45,    0.33,   -99.99,    0.07,   -0.11,    0.010
20190104,   3.55,    0.12,   -0.40,   -0.22,   -0.05,    0.010

Annual Factors: January-December
,Mkt-RF,SMB,HML,RMW,CMA,RF
  2019,   28.28,   -6.05,  -10.88,    2.77,   -2.11,    2.15

Copyright 2025 Eugene F. Fama and Kenneth R. French
"""
MOM_CSV = """This file was created by CMPT_ME_PRIOR_RETS_DAILY using the 202509 CRSP database.

Missing data are indicated by -99.99 or -999.

,Mom
20190102,   1.20
20190103,  -999
20190104,  -0.30
20190107,   0.10

Copyright 2025 Kenneth R. French
"""
STREV_CSV = """This file was created by CMPT_ME_PRIOR_RETS_DAILY using the 202509 CRSP database.

,ST_Rev
20190103,   0.25
20190104,  -0.75
"""


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def test_french_parser_header_footer_percent_and_sentinels() -> None:
    got = ff.parse_daily_csv(FF5_CSV, FF5)
    assert list(got) == [date(2019, 1, 2), date(2019, 1, 3), date(2019, 1, 4)]  # no annual
    assert got[date(2019, 1, 2)]["mkt_rf"] == pytest.approx(0.005)  # 0.50 % -> 0.005
    assert got[date(2019, 1, 2)]["rf"] == pytest.approx(0.0001)
    assert got[date(2019, 1, 3)]["hml"] is None  # -99.99 sentinel
    mom = ff.parse_daily_csv(MOM_CSV, MOM)  # header ",Mom   " with trailing spaces
    assert mom[date(2019, 1, 3)]["mom"] is None  # -999 sentinel
    assert mom[date(2019, 1, 4)]["mom"] == pytest.approx(-0.003)


def test_french_merge_aligns_three_files_by_date() -> None:
    df = ff.merge([ff.parse_daily_csv(t, f) for t, f in
                   ((FF5_CSV, FF5), (MOM_CSV, MOM), (STREV_CSV, STREV))])
    assert df.columns == ["date", *ff.FACTOR_COLUMNS]
    assert df["date"].to_list() == [date(2019, 1, d) for d in (2, 3, 4, 7)]
    r = df.filter(pl.col("date") == date(2019, 1, 2)).row(0, named=True)
    assert r["st_rev"] is None and r["mom"] == pytest.approx(0.012)  # STREV starts on 3rd
    r = df.filter(pl.col("date") == date(2019, 1, 7)).row(0, named=True)
    assert r["mkt_rf"] is None and r["mom"] == pytest.approx(0.001)  # only in MOM


@pytest.mark.parametrize("bad,match", [
    (FF5_CSV.replace(",Mkt-RF,SMB", ",Mkt-RF,SIZE", 1), "header"),
    ("no header here\n20190102, 1.0\n", "no header"),
    (FF5_CSV.replace("   0.50,", "   abc,", 1), "non-numeric"),
    (FF5_CSV.replace("20190103", "20190102", 1), "duplicate"),
])
def test_french_parser_refuses_unexpected_format(bad, match) -> None:
    with pytest.raises(ff.FrenchFormatError, match=match):
        ff.parse_daily_csv(bad, FF5)


def test_french_zip_inner_name_must_match() -> None:
    assert ff.read_csv_from_zip(_zip(FF5.csv_name, FF5_CSV), FF5) == FF5_CSV
    with pytest.raises(ff.FrenchFormatError, match="expected"):
        ff.read_csv_from_zip(_zip("renamed.csv", FF5_CSV), FF5)


def test_french_fetch_caches_and_refuses_404(tmp_path) -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        if "Momentum" in str(req.url):
            return httpx.Response(404, content=b"Not Found")
        return httpx.Response(200, content=_zip(FF5.csv_name, FF5_CSV))

    t = httpx.MockTransport(handler)
    p = ff.fetch_zip(FF5, tmp_path, t)
    assert p.is_file() and ff.fetch_zip(FF5, tmp_path, t) == p and len(calls) == 1  # cached
    assert "contact" not in calls[0] and "@" not in httpx.Request("GET", calls[0]).url.path
    with pytest.raises(ff.FrenchFormatError, match="HTTP 404"):
        ff.fetch_zip(MOM, tmp_path, t)
    assert not (tmp_path / MOM.zip_name).exists()  # failures are never cached


def _synthetic_factors(start: date, end: date, rf: float = 0.0001) -> pl.DataFrame:
    days, d = [], start
    while d <= end:
        holiday = (d.month, d.day) in {(1, 1), (12, 25)} or (
            d.day in (15, 16) and d.month in (1, 2, 4, 5, 7, 9, 11))  # ~NYSE's 9 holidays a year
        if d.weekday() < 5 and not holiday:
            days.append(d)
        d += timedelta(days=1)
    return pl.DataFrame({"date": days, **{c: [rf if c == "rf" else 0.001] * len(days)
                                          for c in ff.FACTOR_COLUMNS}})


def test_french_sanity_checks_pass_and_fail() -> None:
    good = _synthetic_factors(date(2005, 12, 1), date(2026, 1, 15))
    fails, stats = ff.sanity_checks(good)
    assert fails == [] and stats["first_date"] == date(2005, 12, 1)
    fails, _ = ff.sanity_checks(good.with_columns(pl.col("rf") * 100))  # % not converted
    assert any("daily RF" in f for f in fails)
    holed = good.with_columns(pl.when(pl.col("date") == date(2010, 6, 1)).then(None)
                              .otherwise(pl.col("mom")).alias("mom"))
    assert any("nulls" in f for f in ff.sanity_checks(holed)[0])
    short = good.filter(pl.col("date") < date(2024, 1, 1))
    assert any("ends before" in f for f in ff.sanity_checks(short)[0])
    gap = good.filter((pl.col("date") < date(2015, 3, 1)) | (pl.col("date") > date(2015, 3, 20)))
    assert any("gaps" in f for f in ff.sanity_checks(gap)[0])


# ----------------------------------------------------------------------------
# EDGAR submissions -> security master
# ----------------------------------------------------------------------------


def _sub(cik: str = "1747777", *, sic: str = "", forms: list[str] | None = None,
         dates: list[str] | None = None, tickers: list[str] | None = None,
         exchanges: list[str] | None = None, files: int = 0) -> dict:
    forms = forms or ["4", "10-Q"]
    dates = dates or ["2024-05-01"] * len(forms)
    return {"cik": cik, "entityType": "operating", "sic": sic, "sicDescription": "x",
            "name": "ACME", "tickers": tickers or [], "exchanges": exchanges or [],
            "category": "Accelerated filer", "stateOfIncorporation": "DE",
            "fiscalYearEnd": "1231", "formerNames": [{"name": "OLD"}],
            "filings": {"recent": {"form": forms, "filingDate": dates},
                        "files": [{"name": f"p{i}.json"} for i in range(files)]}}


def _u(**kw) -> em.IssuerUniverse:
    return em.IssuerUniverse("0001747777", **kw)


def test_master_row_fpi_spac_and_exchange() -> None:
    r = em.extract_master_row(_sub(sic="6770", forms=["6-K", "4"], tickers=["ABC"],
                                   exchanges=["Nasdaq"]), _u())
    assert r["is_fpi"] and r["is_spac_sic"] and r["is_major_us_exchange_current"]
    assert r["former_names_count"] == 1 and r["edgar_tickers"] == ["ABC"]
    r = em.extract_master_row(_sub(forms=["20-F/A"], exchanges=["OTC"]), _u())
    assert r["is_fpi"] and not r["is_spac_sic"] and not r["is_major_us_exchange_current"]
    assert not em.extract_master_row(_sub(forms=["10-K"]), _u())["is_fpi"]
    for x in ("NYSE", "NYSE American", "Cboe BZX", "ARCA", "nasdaq"):
        assert em.extract_master_row(_sub(exchanges=[x]), _u())["is_major_us_exchange_current"]


@pytest.mark.parametrize("sic,forms,form4_flag,evidence", [
    ("", ["N-54A", "10-K"], False, ["N-54A"]),
    ("", ["N-2", "N-2/A"], False, ["N-2", "N-2/A"]),
    ("6726", ["10-K"], False, ["sic=6726"]),
    ("", ["10-K"], True, ["form4_sec_file_number_811/814"]),
    ("", ["10-K", "10-Q"], False, []),
])
def test_master_row_fund_bdc(sic, forms, form4_flag, evidence) -> None:
    r = em.extract_master_row(_sub(sic=sic, forms=forms), _u(form4_bdc_flag=form4_flag))
    assert r["fund_bdc_evidence"] == evidence
    assert r["is_fund_or_bdc_edgar"] is bool(evidence)


def test_master_row_delisting_and_deregistration_dates() -> None:
    sub = _sub(forms=["25-NSE", "4", "15-12G", "10-K", "25-NSE/A", "10-Q", "15-15D/A", "S-8"],
               dates=["2022-03-01", "2022-02-01", "2022-03-11", "2021-03-01", "2022-04-01",
                      "2021-11-05", "2022-05-02", "2019-01-01"], files=2)
    r = em.extract_master_row(sub, _u())
    assert r["has_form_25"] and r["first_form_25_date"] == date(2022, 3, 1)
    assert r["last_form_25_date"] == date(2022, 4, 1)
    assert r["has_form_15"] and r["first_form_15_date"] == date(2022, 3, 11)
    assert r["last_10k_date"] == date(2021, 3, 1) and r["last_10q_date"] == date(2021, 11, 5)
    assert r["last_any_filing_date"] == date(2022, 5, 2)
    assert r["recent_oldest_filing_date"] == date(2019, 1, 1)
    assert r["has_paginated_older_filings"] is True and r["recent_filings_count"] == 8
    r = em.extract_master_row(_sub(forms=["S-15", "15F-12B", "425"]), _u())
    assert not r["has_form_15"] and not r["has_form_25"]  # only 15-12G/12B/15D (+/A)


@pytest.mark.parametrize("last,edgar,expected", [
    ("ABC", ["ABC"], False), ("BRK.B", ["BRK-B", "BRK-A"], False),
    ("NASDAQ: XYZ", ["XYZ"], False), ("OLD", ["NEW"], True), ("OLD", [], True),
    ("abc, abcw", ["ABCW"], False), (None, ["ABC"], None),
])
def test_ticker_mismatch_flag(last, edgar, expected) -> None:
    r = em.extract_master_row(_sub(tickers=edgar), _u(form4_last_ticker=last))
    assert r["ticker_mismatch_flag"] is expected


def test_aggregate_form4_tickers_spans_and_last() -> None:
    rows = [("1", " ABC ", date(2019, 3, 1)), ("1", "ABC", date(2019, 1, 5)),
            ("1", "ABCD", date(2022, 6, 1)), ("1", "", date(2022, 7, 1)),
            ("2", "XYZ", None)]
    got = em.aggregate_form4_tickers(rows)
    spans, last = got["1"]
    assert spans == [{"ticker": "ABC", "first_seen": date(2019, 1, 5),
                      "last_seen": date(2019, 3, 1)},
                     {"ticker": "ABCD", "first_seen": date(2022, 6, 1),
                      "last_seen": date(2022, 6, 1)}]
    assert last == "ABCD" and "2" not in got


def test_select_ciks_md5_order_and_controls() -> None:
    uni = [f"{i:010d}" for i in range(1, 41)]
    picked = em.select_ciks(uni, 10)
    assert picked[:10] == sorted(uni, key=em.md5_key)[:10]
    assert picked[10:] == list(em.CONTROL_CIKS) and len(picked) == 12
    assert em.select_ciks(uni, 10) == picked  # deterministic
    full = em.select_ciks([*uni, em.CONTROL_CIKS[0]], None)
    assert full.count(em.CONTROL_CIKS[0]) == 1 and full[-1] == em.CONTROL_CIKS[1]


def test_md5_key_matches_duckdb() -> None:
    import duckdb

    for c in ("0001747777", "0001702510", "0000320193"):
        assert em.md5_key(c) == duckdb.execute("select md5(?)", [c]).fetchone()[0]


def test_batch_caches_and_logs_http_and_json_errors(tmp_path) -> None:
    good = json.dumps(_sub(cik="1747777", forms=["N-54A"])).encode()
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        calls.append(u)
        if "CIK0001702510" in u:
            return httpx.Response(200, content=b"{not json")
        if "CIK0000000404" in u:
            return httpx.Response(404)
        return httpx.Response(200, content=good)

    client = SecClient(UA, cache_root=tmp_path, env_file=None, sleep=lambda s: None,
                       transport=httpx.MockTransport(handler), max_retries=0,
                       rate_limiter=RateLimiter.from_rate(8.0))
    issuers = [em.IssuerUniverse(c) for c in ("0001747777", "0001702510", "0000000404")]
    with no_network_guard() as g, client:
        rows, events = em.run_batch(client, issuers, workers=2)
        rows2, _ = em.run_batch(client, issuers[:1], workers=1)  # resumable: cache hit
    assert g["attempts"] == 0
    by = {r["issuer_cik"]: r for r in rows}
    assert by["0001747777"]["fetch_status"] == "ok" and by["0001747777"]["is_fund_or_bdc_edgar"]
    assert by["0001702510"]["fetch_status"] == "json_error"
    assert by["0000000404"]["fetch_status"] == "http_404"
    assert {e["code"] for e in events} == {"json_error", "http_404"}
    assert (tmp_path / "submissions" / "CIK0001747777.json").is_file()
    assert sum("CIK0001747777" in c for c in calls) == 1 and rows2[0]["fetch_status"] == "ok"
    out = tmp_path / "m.parquet"
    em.write_outputs(rows, events, out, {"x": 1})
    df = pl.read_parquet(out)
    assert df.height == 3 and df.schema["form4_tickers"] == pl.List(em._TICKER_SPAN)
    assert pl.read_parquet(tmp_path / "m_quality.parquet").height == 2


def test_cli_refuses_holdout_and_bad_args_before_network(monkeypatch) -> None:
    monkeypatch.setattr(em, "SecClient", lambda *a, **k: pytest.fail("client created"))
    assert em.main(["--quarters", "2023q1", "--out", "x.parquet"]) == 2
    assert em.main(["--quarters", "2019q1", "--limit", "0"]) == 2
    assert em.main(["--quarters", "2019q1", "--workers", "9"]) == 2
    with pytest.raises(SystemExit):
        em.main(["--quarters", "2019q1", "--rate", "9"])
