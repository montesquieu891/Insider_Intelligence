"""T3b tests: point-in-time master fields, Yahoo ticker resolution, cached price ingest and the
anti ticker-reuse validator. Fully offline (fake downloader + socket guard)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import polars as pl
import pytest

from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.market import edgar_master as em
from insider_intel.market import prices as pr
from insider_intel.market import validate_prices as vp


def _sub(forms, dates, exchanges=(), tickers=()):
    return {"cik": "1", "name": "X", "sic": "", "tickers": list(tickers),
            "exchanges": list(exchanges),
            "filings": {"recent": {"form": list(forms), "filingDate": list(dates)}, "files": []}}


def _u(**kw):
    return em.IssuerUniverse("0000000001", **kw)


# ----------------------------------------------------------------------------
# Part 1 — point-in-time master fields
# ----------------------------------------------------------------------------


def test_fpi_and_fund_form_date_ranges() -> None:
    r = em.extract_master_row(_sub(
        ["N-2", "10-K", "N-CSR", "497", "6-K", "20-F", "10-Q"],
        ["2018-03-01", "2022-03-01", "2020-06-30", "2021-01-15", "2023-05-01", "2024-03-01",
         "2022-05-01"]), _u())
    assert r["first_fund_bdc_form_date"] == date(2018, 3, 1)  # Seven Hills: fund until 2021
    assert r["last_fund_bdc_form_date"] == date(2021, 1, 15)
    assert r["first_fpi_form_date"] == date(2023, 5, 1)  # Zymeworks-like: FPI only later
    assert r["last_fpi_form_date"] == date(2024, 3, 1)
    r = em.extract_master_row(_sub(["10-K"], ["2022-03-01"]), _u())
    assert r["first_fpi_form_date"] is None and r["last_fund_bdc_form_date"] is None


def test_terminal_delisting_logic() -> None:
    # Form 25 followed by 10-Q, still listed: debt/warrants/exchange transfer -> not terminal
    r = em.extract_master_row(_sub(["25-NSE", "10-Q", "10-K"],
                                   ["2020-05-01", "2022-08-01", "2022-03-01"],
                                   exchanges=["Nasdaq"]), _u())
    assert r["is_terminal_delisted"] is False and r["form25_but_still_reporting"] is True
    assert r["last_periodic_report_date"] == date(2022, 8, 1)
    assert r["terminal_event_date"] == date(2020, 5, 1)  # no exit filing after the last 10-Q
    # Form 25 + 15 after the last 10-Q, no current exchange -> terminal, first exit after it
    r = em.extract_master_row(_sub(["10-Q", "25-NSE", "15-12B", "8-K"],
                                   ["2022-11-05", "2023-02-01", "2023-02-13", "2023-02-02"]),
                              _u())
    assert r["is_terminal_delisted"] is True and r["terminal_event_date"] == date(2023, 2, 1)
    assert r["form25_but_still_reporting"] is False
    # Form 25 then 10-Q later, no exchange today: still not terminal (the 25 was not final)
    r = em.extract_master_row(_sub(["25", "10-Q"], ["2019-01-01", "2021-05-01"]), _u())
    assert r["is_terminal_delisted"] is False
    # no periodic report at all + Form 15 -> terminal, last exit date
    r = em.extract_master_row(_sub(["15-12G", "15-12G/A"], ["2019-04-01", "2019-06-01"]), _u())
    assert r["is_terminal_delisted"] is True and r["terminal_event_date"] == date(2019, 6, 1)
    # listed on a major exchange -> never terminal
    r = em.extract_master_row(_sub(["15-12G"], ["2019-04-01"], exchanges=["NYSE"]), _u())
    assert r["is_terminal_delisted"] is False


@pytest.mark.parametrize("raw,expected", [
    ("BRK.B", ["BRK-B"]), ("nasdaq: abc", ["ABC"]), ("ABC, ABCW", ["ABC", "ABCW"]),
    ("BRK/A", ["BRK-A"]), ("NONE", []), ("N/A", []), ("", []), (None, []), ("FLG-PA", ["FLG-PA"]),
])
def test_yahoo_symbols(raw, expected) -> None:
    assert em.yahoo_symbols(raw) == expected


def _span(t, a, b):
    return {"ticker": t, "first_seen": a, "last_seen": b}


def test_lookup_tickers_priority() -> None:
    f4 = [_span("NYCB", date(2019, 1, 1), date(2019, 12, 1)),
          _span("NYCB.", date(2022, 1, 1), date(2022, 12, 1)),
          _span("OLD", date(2018, 1, 1), date(2018, 6, 1))]
    # listed: current EDGAR tickers first, then Form 4 tickers newest -> oldest, deduplicated
    assert em.build_lookup_tickers(["FLG", "FLG-PA"], f4, True) == [
        "FLG", "FLG-PA", "NYCB", "OLD"]
    # not listed: only Form 4 tickers, newest first (EDGAR current tickers ignored)
    assert em.build_lookup_tickers(["NEWCO"], f4, False) == ["NYCB", "OLD"]
    r = em.extract_master_row(_sub(["10-K"], ["2022-01-01"], exchanges=["NYSE"],
                                   tickers=["TNL"]),
                              _u(form4_tickers=[_span("WYND", date(2019, 1, 1),
                                                      date(2019, 5, 1))]))
    assert r["lookup_tickers"] == ["TNL", "WYND"]


def test_reparse_cached_reads_only_disk(tmp_path) -> None:
    (tmp_path / "submissions").mkdir()
    (tmp_path / "submissions" / "CIK0000000001.json").write_text(
        json.dumps(_sub(["10-K"], ["2022-01-01"])), encoding="utf-8")
    with no_network_guard() as g:
        rows, ev = em.run_batch(None, [em.IssuerUniverse("0000000001"),
                                       em.IssuerUniverse("0000000002")], 2, tmp_path)
    assert g["attempts"] == 0
    assert [r["fetch_status"] for r in rows] == ["ok", "not_cached"]
    assert ev[0]["code"] == "not_cached"


# ----------------------------------------------------------------------------
# Part 3 — nominal price reconstruction
# ----------------------------------------------------------------------------


def _prices(days, close, low=None, high=None):
    return pl.DataFrame({"date": days, "low": low or close, "high": high or close,
                         "close": close})


D = [date(2020, 8, 27), date(2020, 8, 28), date(2020, 8, 31), date(2020, 9, 1)]


def test_nominal_forward_split_4_to_1() -> None:
    # AAPL-like: Yahoo shows split-adjusted 124.81 on 2020-08-28; as traded it was 499.23
    out = vp.reconstruct_nominal(_prices(D, [125.0, 124.8075, 129.04, 134.18]),
                                 [(date(2020, 8, 31), 4.0)])
    assert out["cum_split_after"].to_list() == [4.0, 4.0, 1.0, 1.0]
    assert out["nominal_close"].to_list()[1] == pytest.approx(499.23)
    assert out["nominal_close"].to_list()[2] == pytest.approx(129.04)  # ex-date itself: 1


def test_nominal_reverse_split_1_to_10() -> None:
    out = vp.reconstruct_nominal(_prices(D, [50.0, 51.0, 5.2, 5.3]), [(date(2020, 8, 31), 0.1)])
    assert out["nominal_close"].to_list() == pytest.approx([5.0, 5.1, 5.2, 5.3])


def test_nominal_combined_and_post_window_splits() -> None:
    splits = [(date(2020, 8, 28), 4.0), (date(2020, 9, 1), 0.1), (date(2024, 7, 12), 1 / 3)]
    out = vp.reconstruct_nominal(_prices(D, [30.0, 30.0, 30.0, 30.0]), splits)
    # 2020-08-27: 4 * 0.1 * 1/3; 08-28 and 08-31: 0.1 * 1/3; 09-01: only the 2024 split
    assert out["cum_split_after"].to_list() == pytest.approx(
        [4 * 0.1 / 3, 0.1 / 3, 0.1 / 3, 1 / 3])
    assert vp.cum_split_after([date(2020, 1, 1)], []) == [1.0]
    assert vp.cum_split_after([date(2020, 1, 1)], [(date(2021, 1, 1), 0.0)]) == [1.0]


def test_match_trading_day() -> None:
    days = {date(2019, 7, 3), date(2019, 7, 5), date(2019, 7, 8), date(2019, 7, 12)}
    assert vp.match_trading_day(date(2019, 7, 3), days) == date(2019, 7, 3)
    assert vp.match_trading_day(date(2019, 7, 4), days) == date(2019, 7, 3)  # holiday: earlier
    assert vp.match_trading_day(date(2019, 7, 6), days) == date(2019, 7, 5)  # Saturday
    assert vp.match_trading_day(date(2019, 7, 7), days) == date(2019, 7, 8)  # Sunday -> Mon
    assert vp.match_trading_day(date(2019, 7, 10), days) is None  # 2 business days away
    assert vp.match_trading_day(date(2018, 1, 1), days) is None


# ----------------------------------------------------------------------------
# Part 3 — the six validation statuses
# ----------------------------------------------------------------------------


def _check(close_by_day, txs, splits=(), spread=0.0):
    days = sorted(close_by_day)
    close = [close_by_day[d] for d in days]
    nominal = vp.reconstruct_nominal(
        _prices(days, close, [c * (1 - spread) for c in close],
                [c * (1 + spread) for c in close]), splits)
    return vp.check_transactions(nominal, [(d, p, "A", i) for i, (d, p) in enumerate(txs)])


def _days(n, start=date(2019, 3, 4)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_classify_six_statuses() -> None:
    days = _days(10)
    closes = {d: 20.0 for d in days}
    ok, _ = _check(closes, [(d, 20.4) for d in days[:5]])
    assert vp.classify(True, ok, False) == "verified_match"
    # reused ticker: Form 4 prices ~4x the series of a different company
    reuse, rows = _check(closes, [(d, 81.0) for d in days[:5]])
    assert reuse.median_rel_error > 0.35 and reuse.pct_in_range == 0
    assert vp.classify(True, reuse, False) == "ticker_reuse_suspected"
    minor, _ = _check(closes, [(d, 25.0) for d in days[:5]])  # 25 % off, outside +/-10 %
    assert vp.classify(True, minor, False) == "split_or_minor_mismatch"
    # wide intraday range (15-25): 60 % in range but median error 20 % -> mismatch, not reuse
    mixed, _ = _check(closes, [(days[0], 24.0), (days[1], 24.0), (days[2], 24.0),
                               (days[3], 80.0), (days[4], 80.0)], spread=0.25)
    assert mixed.pct_in_range == pytest.approx(0.6)
    assert mixed.median_rel_error == pytest.approx(0.2)
    assert vp.classify(True, mixed, False) == "split_or_minor_mismatch"
    late = {d: 20.0 for d in _days(10, date(2023, 3, 1))}  # series only after the purchases
    partial, _ = _check(late, [(d, 20.0) for d in days[:3]])
    assert partial.n_tx_checked == 0
    assert vp.classify(True, partial, False) == "missing_dates_partial"
    assert vp.classify(False, None, True) == "no_price_data_delisted"
    assert vp.classify(False, None, False) == "no_price_data_other"
    assert {r["in_nominal_range"] for r in rows} == {False}


def test_classify_thresholds_exactly() -> None:
    c = vp.IssuerCheck
    assert vp.classify(True, c(5, 5, 0.8, 0.5), False) == "verified_match"
    assert vp.classify(True, c(5, 5, 0.0, 0.10), False) == "verified_match"
    assert vp.classify(True, c(5, 5, 0.39, 0.36), False) == "ticker_reuse_suspected"
    assert vp.classify(True, c(5, 5, 0.40, 0.36), False) == "split_or_minor_mismatch"
    assert vp.classify(True, c(5, 5, 0.0, 0.35), False) == "split_or_minor_mismatch"
    assert vp.classify(True, c(5, 0, None, None), False) == "missing_dates_partial"


def test_split_undone_before_validation() -> None:
    # 2-for-1 after the purchases: Yahoo shows half the as-traded price; without undoing the
    # split every purchase would be ~100 % off and the issuer misclassified.
    days = _days(6)
    closes = {d: 10.0 for d in days}
    split = [(date(2021, 6, 1), 2.0)]
    good, _ = _check(closes, [(d, 20.0) for d in days[:4]], split)
    assert vp.classify(True, good, False) == "verified_match"
    bad, _ = _check(closes, [(d, 20.0) for d in days[:4]])
    assert vp.classify(True, bad, False) == "ticker_reuse_suspected"


# ----------------------------------------------------------------------------
# Part 2 — cached price ingest
# ----------------------------------------------------------------------------


class FakeDownloader:
    def __init__(self, data: dict[str, pl.DataFrame | Exception], splits=None) -> None:
        self.data, self.calls, self._splits = data, [], splits or {}

    def history(self, symbol, start, end):
        self.calls.append(("history", symbol))
        v = self.data.get(symbol, pr.EmptySeries("unknown"))
        if isinstance(v, Exception):
            raise v
        return v

    def splits(self, symbol):
        self.calls.append(("splits", symbol))
        return self._splits.get(symbol, [])


def _yahoo(symbol, n=3):
    d = _days(n)
    return pl.DataFrame({"date": d, "open": [1.0] * n, "high": [1.0] * n, "low": [1.0] * n,
                         "close": [1.0] * n, "adj_close": [1.0] * n, "volume": [100.0] * n,
                         "dividends": [0.0] * n, "stock_splits": [0.0] * n,
                         "ticker": [symbol] * n}, schema=pr.PRICE_SCHEMA)


def test_fetch_falls_back_to_next_ticker_and_caches(tmp_path) -> None:
    dl = FakeDownloader({"FLG": _yahoo("FLG")}, {"FLG": [(date(2024, 7, 12), 1 / 3)]})
    sleeps: list[float] = []
    with no_network_guard() as g:
        st = pr.fetch_issuer("0000910073", ["GONE", "FLG"], dl, root=tmp_path, delay=0.4,
                             sleep=sleeps.append)
        again = pr.fetch_issuer("0000910073", ["GONE", "FLG"], dl, root=tmp_path,
                                sleep=sleeps.append)
    assert g["attempts"] == 0
    assert st["status"] == "ok" and st["ticker_used"] == "FLG"
    assert st["tickers_tried"] == ["GONE", "FLG"] and st["rows"] == 3
    assert st["splits_all"] == [["2024-07-12", pytest.approx(1 / 3)]]
    assert again == json.loads(pr.status_path("0000910073", tmp_path).read_text())
    assert dl.calls == [("history", "GONE"), ("history", "FLG"), ("splits", "FLG")]  # cache hit
    assert sleeps == [0.4, 0.4, 0.4]  # one polite delay per request, none on the cache hit
    assert pl.read_parquet(pr.price_path("0000910073", tmp_path)).height == 3


def test_fetch_empty_error_retry_and_rate_limit(tmp_path) -> None:
    dl = FakeDownloader({"BAD": RuntimeError("boom")})
    st = pr.fetch_issuer("1", ["NOPE"], dl, root=tmp_path, sleep=lambda s: None)
    assert st["status"] == "empty" and not pr.price_path("1", tmp_path).exists()
    st = pr.fetch_issuer("2", ["BAD"], dl, root=tmp_path, sleep=lambda s: None)
    assert st["status"] == "error" and "boom" in st["error_msg"]
    n = len(dl.calls)
    pr.fetch_issuer("2", ["BAD"], dl, root=tmp_path, sleep=lambda s: None)
    assert len(dl.calls) == n  # status on disk -> not queried again
    dl.data["BAD"] = _yahoo("BAD")
    st = pr.fetch_issuer("2", ["BAD"], dl, root=tmp_path, retry_errors=True, sleep=lambda s: None)
    assert st["status"] == "ok"
    st = pr.fetch_issuer("1", ["NOPE"], dl, root=tmp_path, retry_errors=True,
                         sleep=lambda s: None)
    assert st["status"] == "empty"  # retry-errors does not re-query empty results

    class Flaky(FakeDownloader):
        def history(self, symbol, start, end):
            self.calls.append(("history", symbol))
            if len(self.calls) < 3:
                raise pr.RateLimited("429")
            return _yahoo(symbol)

    sleeps: list[float] = []
    st = pr.fetch_issuer("3", ["X"], Flaky({}), root=tmp_path, delay=0.4, sleep=sleeps.append)
    assert st["status"] == "ok" and sleeps == [0.4, 30.0, 0.4, 90.0, 0.4, 0.4]


def test_select_issuers_scopes_md5_and_controls() -> None:
    ciks = [f"{i:010d}" for i in range(1, 30)]
    master = pl.DataFrame({
        "issuer_cik": [*ciks, "0000910073", "0001361658"],
        "has_l5_cluster_3plus": [i % 3 == 0 for i in range(29)] + [False, True],
        "has_l5_cluster_2plus": [i % 2 == 0 for i in range(29)] + [True, True],
        "in_l5_universe": [True] * 31})
    picked = pr.select_issuers(master, "clusters3", 5)
    c3 = sorted(master.filter(pl.col("has_l5_cluster_3plus"))["issuer_cik"].to_list(),
                key=em.md5_key)
    assert picked[:5] == c3[:5] and set(pr.RENAME_CONTROLS) <= set(picked)
    assert len(pr.select_issuers(master, "all_l5", None)) == 31
    with pytest.raises(ValueError):
        pr.select_issuers(master, "everything", None)


def test_validate_issuer_end_to_end_offline(tmp_path) -> None:
    days = _days(5)
    df = _yahoo("FLG", 5).with_columns(pl.lit(10.0).alias("low"), pl.lit(12.0).alias("high"),
                                       pl.lit(11.0).alias("close"))
    dl = FakeDownloader({"FLG": df}, {"FLG": [(date(2024, 7, 12), 1 / 3)]})
    pr.fetch_issuer("0000910073", ["FLG"], dl, root=tmp_path, sleep=lambda s: None)
    txs = [(d, 11.0 / 3, "A", i) for i, d in enumerate(days)]  # as-traded = Yahoo / 3
    with no_network_guard() as g:
        s, rows = vp.validate_issuer("0000910073", {"is_terminal_delisted": False}, txs,
                                     tmp_path)
    assert g["attempts"] == 0
    assert s["validation_status"] == "verified_match" and s["n_tx_checked"] == 5
    assert s["median_rel_error"] == pytest.approx(0.0) and s["n_splits_all"] == 1
    assert rows[0]["cum_split_after"] == pytest.approx(1 / 3)
    s, _ = vp.validate_issuer("0000000009", {"edgar_exchanges": [], "has_form_25": True},
                              txs, tmp_path)
    assert s["validation_status"] == "no_price_data_delisted"
    assert s["fetch_status"] == "not_attempted"
