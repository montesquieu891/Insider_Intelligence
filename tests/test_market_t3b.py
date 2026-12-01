"""T3b tests: point-in-time master fields, Yahoo ticker resolution, cached price ingest and the
anti ticker-reuse validator. Fully offline (fake downloader + socket guard)."""

from __future__ import annotations

import argparse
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


class StartRecorder(FakeDownloader):
    def history(self, symbol, start, end):
        self.calls.append(("history", symbol, start, end))
        v = self.data.get(symbol, pr.EmptySeries("unknown"))
        if isinstance(v, Exception):
            raise v
        return v


def _seed(root, cik, status, df=None):
    pr.status_path(cik, root).parent.mkdir(parents=True, exist_ok=True)
    pr.status_path(cik, root).write_text(json.dumps(status), encoding="utf-8")
    if df is not None:
        df.write_parquet(pr.price_path(cik, root))


def test_extend_cached_refreshes_hits_and_skips_empty(tmp_path) -> None:
    old = _yahoo("OLD", n=2)
    ok_2018 = {"issuer_cik": "A", "ticker_used": "AAA", "status": "ok", "rows": 2,
               "requested_start": "2018-06-01", "window": ["2018-06-01", pr.END],
               "fetched_at": "2026-12-01T14:52:52-03:00"}
    ok_2015 = {**ok_2018, "issuer_cik": "B", "ticker_used": "BBB",
               "requested_start": "2015-06-01", "window": ["2015-06-01", pr.END]}
    legacy = {k: v for k, v in ok_2018.items() if k != "requested_start"} | {
        "issuer_cik": "D", "ticker_used": "DDD"}  # T3 status file: only window[0]
    empty = {"issuer_cik": "C", "ticker_used": None, "status": "empty", "rows": 0,
             "window": ["2018-06-01", pr.END]}
    _seed(tmp_path, "A", ok_2018, old)
    _seed(tmp_path, "B", ok_2015, old)
    _seed(tmp_path, "C", empty)
    _seed(tmp_path, "D", legacy, old)
    dl = StartRecorder({"AAA": _yahoo("AAA", n=5), "DDD": _yahoo("DDD", n=4),
                        "CCC": _yahoo("CCC")})
    stats = pr.FetchStats()
    kw = {"root": tmp_path, "sleep": lambda s: None, "start": "2015-06-01",
          "extend_cached": True, "stats": stats}
    with no_network_guard() as g:
        a = pr.fetch_issuer("A", ["NEWSYM", "AAA"], dl, **kw)
        b = pr.fetch_issuer("B", ["BBB"], dl, **kw)
        c = pr.fetch_issuer("C", ["CCC"], dl, **kw)
        d = pr.fetch_issuer("D", ["DDD"], dl, **kw)
    assert g["attempts"] == 0
    # A: refreshed over the whole new window with its known ticker only
    assert dl.calls[:2] == [("history", "AAA", "2015-06-01", pr.END), ("splits", "AAA")]
    assert a["status"] == "ok" and a["requested_start"] == "2015-06-01"
    assert a["extended_from"] == "2018-06-01" and a["window"] == ["2015-06-01", pr.END]
    assert pl.read_parquet(pr.price_path("A", tmp_path)).height == 5
    arch = sorted(p.name for p in (tmp_path / pr.SUPERSEDED_DIR).iterdir())
    assert arch == ["A.20261201T145252.json", "A.20261201T145252.parquet",
                    "D.20261201T145252.json", "D.20261201T145252.parquet"]
    # B already requested from 2015-06-01: cache hit; C empty: never re-queried
    assert b == ok_2015 and c == empty
    assert not any(call[1] in ("BBB", "CCC") for call in dl.calls)
    # D: legacy status without requested_start is read from window[0] -> refreshed
    assert d["requested_start"] == "2015-06-01" and d["rows"] == 4
    assert stats.extended == 2 and stats.cache_hits == 2
    # idempotent: a second pass makes 0 calls
    n = len(dl.calls)
    for cik, lk in (("A", ["AAA"]), ("B", ["BBB"]), ("C", ["CCC"]), ("D", ["DDD"])):
        pr.fetch_issuer(cik, lk, dl, **kw)
    assert len(dl.calls) == n
    # without --extend-cached an earlier --start does not touch cached issuers
    _seed(tmp_path, "E", {**ok_2018, "issuer_cik": "E", "ticker_used": "EEE"}, old)
    pr.fetch_issuer("E", ["EEE"], dl, root=tmp_path, sleep=lambda s: None, start="2015-06-01")
    assert len(dl.calls) == n
    # --retry-empty is the only way to re-query an empty issuer
    c2 = pr.fetch_issuer("C", ["CCC"], dl, **kw | {"retry_empty": True})
    assert c2["status"] == "ok" and dl.calls[-2][:2] == ("history", "CCC")


def test_extend_cached_failure_keeps_previous_series(tmp_path) -> None:
    old = _yahoo("OLD", n=2)
    prev = {"issuer_cik": "A", "ticker_used": "AAA", "status": "ok", "rows": 2,
            "requested_start": "2018-06-01", "window": ["2018-06-01", pr.END],
            "fetched_at": "2026-12-01T14:52:52-03:00"}
    _seed(tmp_path, "A", prev, old)
    dl = StartRecorder({"AAA": pr.EmptySeries("gone")})
    kw = {"root": tmp_path, "sleep": lambda s: None, "start": "2015-06-01",
          "extend_cached": True}
    st = pr.fetch_issuer("A", ["AAA"], dl, **kw)
    assert st["status"] == "ok" and st["requested_start"] == "2018-06-01"
    assert st["extend_failed_start"] == "2015-06-01" and "gone" in st["extend_error_msg"]
    assert pl.read_parquet(pr.price_path("A", tmp_path)).equals(old)  # untouched
    assert not (tmp_path / pr.SUPERSEDED_DIR).exists()
    n = len(dl.calls)
    pr.fetch_issuer("A", ["AAA"], dl, **kw)
    assert len(dl.calls) == n  # the failed attempt is remembered
    assert pr.needs_fetch(st, "2014-01-01", extend_cached=True, retry_errors=False,
                          retry_empty=False) == "extend"  # an even earlier start retries


def test_start_flag_validation() -> None:
    assert pr.parse_start("2015-06-01") == "2015-06-01"
    with pytest.raises(argparse.ArgumentTypeError):
        pr.parse_start("2024-01-01")
    with pytest.raises(ValueError):
        pr.parse_start("2015-13-01")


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


# ----------------------------------------------------------------------------
# Amendment 03a (T3b audit): N-54A/N-54C, FPI annual reports, common equity, reuse guard
# ----------------------------------------------------------------------------


def test_n54c_closes_bdc_regime_and_does_not_extend_it() -> None:
    r = em.extract_master_row(_sub(["N-54A", "N-2", "10-K", "N-54C", "10-K"],
                                   ["2011-04-01", "2012-01-01", "2013-03-01", "2018-04-02",
                                    "2022-03-01"]), _u())
    assert r["last_n54a_date"] == date(2011, 4, 1) and r["last_n54c_date"] == date(2018, 4, 2)
    assert r["bdc_election_withdrawn"] is True
    assert r["last_fund_bdc_form_date"] == date(2012, 1, 1)  # N-54C is not an active form
    assert r["is_fund_or_bdc_edgar"] and "N-54C" in r["fund_bdc_evidence"]  # history kept
    r = em.extract_master_row(_sub(["N-54C", "N-54A"], ["2015-01-01", "2020-01-01"]), _u())
    assert r["bdc_election_withdrawn"] is False  # re-elected after the withdrawal


def test_annual_report_forms_and_last_10k_before_2019() -> None:
    r = em.extract_master_row(_sub(["20-F", "10-K", "10-K/A", "10-Q", "10-K", "6-K"],
                                   ["2017-03-01", "2018-02-20", "2018-04-01", "2018-05-01",
                                    "2019-02-25", "2017-06-01"]), _u())
    assert r["last_10k_before_2019"] == date(2018, 4, 1)
    assert r["annual_report_forms"] == [
        {"filing_date": date(2017, 3, 1), "form": "20-F"},
        {"filing_date": date(2018, 2, 20), "form": "10-K"},
        {"filing_date": date(2018, 4, 1), "form": "10-K/A"},
        {"filing_date": date(2019, 2, 25), "form": "10-K"}]


@pytest.mark.parametrize("ex,major", [("TXSE", False), ("CBOE", False), ("Cboe BZX", True),
                                      ("NYSE American", True), ("OTC", False)])
def test_major_exchange_set_is_fixed(ex, major) -> None:
    assert em.extract_master_row(_sub(["10-K"], ["2022-01-01"], exchanges=[ex]),
                                 _u())["is_major_us_exchange_current"] is major


@pytest.mark.parametrize("title,expected", [
    ("Common Stock", True), ("Class A Common Stock", True), ("Ordinary Shares", True),
    ("Common Shares of Beneficial Interest", True), ("Series A Common Stock", True),
    ("Common Units representing limited partner interests", True), ("Restricted Stock", True),
    ("Series A Preferred Stock", False),  # FLG
    ("8.50% Series A Cumulative Redeemable Preferred Stock", False),
    ("Series A Preference Shares", False), ("Depositary Shares", False),
    ("American Depositary Shares", False), ("ADSs", False), ("Pfd Stock", False),
    ("Convertible Senior Notes", False), ("Debentures", False), ("Warrants", False),
    ("Common Stock Warrants", False), ("Rights", False), ("Stock Options", False),
    ("Phantom Stock", False), ("Class A Capital Units", False),
    ("Limited Liability Company Membership Units", False), (None, False), ("", False),
])
def test_is_common_equity_title(title, expected) -> None:
    from insider_intel.market.security_class import is_common_equity_title

    assert is_common_equity_title(title) is expected


def test_post_delisting_activity_flags_reused_ticker_rpt_like() -> None:
    ted = date(2024, 1, 2)  # RPT Realty absorbed; the symbol later belongs to another issuer
    assert vp.post_delisting_activity(ted, True, [date(2023, 6, 30)], [date(2025, 12, 31)])
    assert vp.post_delisting_activity(ted, True, [date(2024, 3, 1)], [])
    assert not vp.post_delisting_activity(ted, True, [date(2024, 1, 31)], [date(2024, 2, 1)])
    assert not vp.post_delisting_activity(ted, False, [date(2026, 1, 1)], [])  # not terminal
    assert not vp.post_delisting_activity(None, True, [date(2026, 1, 1)], [])
    # 03b: with a split after the cutoff the guard wins over an apparently perfect match
    perfect = vp.IssuerCheck(10, 10, 1.0, 0.01)
    assert vp.classify(True, perfect, True, post_delisting=True,
                       post_split=True) == "ticker_reuse_suspected"


def test_03b_otc_continuation_with_matching_prices_is_not_reuse() -> None:
    # LMPX-like: quotes after the terminal event, no later split, prices match -> verified
    perfect = vp.IssuerCheck(10, 10, 1.0, 0.058)
    assert vp.classify(True, perfect, True, post_delisting=True) == "verified_match"
    # (b) prices do not match -> reuse even when the regular rule would say mismatch
    off = vp.IssuerCheck(10, 10, 0.70, 0.12)
    assert vp.classify(True, off, True, post_delisting=True) == "ticker_reuse_suspected"
    assert vp.classify(True, off, True) == "split_or_minor_mismatch"
    # (c) no matched date (BHVN-like: series only after the spin-off) -> reuse
    none = vp.IssuerCheck(4, 0, None, None)
    assert vp.classify(True, none, True, post_delisting=True) == "ticker_reuse_suspected"
    assert vp.classify(True, none, True) == "missing_dates_partial"
    ted = date(2022, 8, 22)
    assert vp.post_delisting_split(ted, True, [date(2025, 1, 2)])
    assert not vp.post_delisting_split(ted, True, [date(2022, 9, 1)])  # within the 30 days
    assert not vp.post_delisting_split(ted, False, [date(2025, 1, 2)])


def test_reuse_guard_end_to_end(tmp_path) -> None:
    days = _days(5)
    df = _yahoo("RPT", 5).with_columns(pl.lit(10.0).alias("low"), pl.lit(12.0).alias("high"),
                                       pl.lit(11.0).alias("close"))
    dl = FakeDownloader({"RPT": df}, {"RPT": [(date(2025, 12, 31), 1 / 6)]})
    pr.fetch_issuer("0000842183", ["RPT"], dl, root=tmp_path, sleep=lambda s: None)
    txs = [(d, 11.0 / 6, "A", i, "Common Shares of Beneficial Interest")
           for i, d in enumerate(days)]
    mrow = {"is_terminal_delisted": True, "terminal_event_date": date(2024, 1, 2)}
    s, _ = vp.validate_issuer("0000842183", mrow, txs, tmp_path)
    assert s["post_delisting_activity_flag"] is True
    assert s["validation_status"] == "ticker_reuse_suspected"


def test_low_coverage_sends_crc_like_issuer_to_missing_dates() -> None:
    # CRC: series restarts after the 2020 restructuring; 1 of 14 purchases matched, exact match
    crc = vp.IssuerCheck(14, 1, 1.0, 0.0, n_tx_common=14)
    assert crc.coverage == pytest.approx(1 / 14)
    assert vp.classify(True, crc, False) == "missing_dates_partial"
    half = vp.IssuerCheck(14, 7, 1.0, 0.0, n_tx_common=14)
    assert vp.classify(True, half, False) == "verified_match"  # 0.50 is enough


def test_non_common_rows_flagged_not_counted_and_off_market_flag() -> None:
    days = _days(4)
    nominal = vp.reconstruct_nominal(_prices(days, [11.0] * 4, [10.78] * 4, [11.22] * 4), [])
    txs = [(days[0], 11.6, "A", 1, "Common Stock"),
           (days[1], 26.31, "A", 2, "Series A Preferred Stock"),  # FLG preferred row
           (days[2], 11.0, "A", 3, "Common Stock"),
           (days[3], 16.0, "A", 4, "Common Stock")]  # IPO-like price, 45 % above the day
    check, rows = vp.check_transactions(nominal, txs)
    assert check.n_tx_total == 4 and check.n_tx_common == 3 and check.n_tx_checked == 3
    assert [r["is_common_equity_title"] for r in rows] == [True, False, True, True]
    assert [r["off_market_price_flag"] for r in rows] == [False, True, False, True]
    assert check.median_rel_error == pytest.approx(0.6 / 11)  # preferred row ignored
