"""T4a tests: bitemporal 4/A resolution, shared-vehicle dedupe, point-in-time triggering,
refractory window, entry clock, split invariance of ADDV and the delisting classifier.
Fully offline (synthetic fixtures; the real-cache check skips when prices are absent)."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from pathlib import Path

import polars as pl
import pytest

from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.quant import bitemporal as bt
from insider_intel.quant import delisting_audit as da
from insider_intel.quant import events as ev
from insider_intel.quant import universe as un

# a market calendar: every weekday of 2019 except a few holidays
HOLIDAYS = {date(2019, 1, 1), date(2019, 5, 27), date(2019, 7, 4), date(2019, 9, 2)}
CAL = ev.MarketCalendar(
    d for d in (date(2019, 1, 1) + timedelta(days=i) for i in range(365))
    if d.weekday() < 5 and d not in HOLIDAYS)


def _p(acc, td, shares="1000", price="20", di="D", at=None, line=1, issuer="X",
       superseded=None):
    return ev.Purchase(issuer, acc, line, td, shares, price, di, at, superseded)


def _arr(et_date, et_time=time(17, 30)):
    return ev.ArrivalInfo(et_date, et_time, f"{et_date}T{et_time}")


def _utc(d, t=time(21, 30)):  # 17:30 ET in summer
    return datetime.combine(d, t)


# ----------------------------------------------------------------------------
# Entry clock
# ----------------------------------------------------------------------------


def test_entry_clock() -> None:
    thu, fri = date(2019, 6, 6), date(2019, 6, 7)
    assert ev.entry_date(thu, time(8, 59, 59), CAL) == thu  # pre-09:00 on a market day: T
    assert ev.entry_date(thu, time(9, 0), CAL) == fri  # from 09:00 on: T+1
    assert ev.entry_date(thu, time(17, 30), CAL) == fri
    assert ev.entry_date(date(2019, 6, 8), time(7, 0), CAL) == date(2019, 6, 10)  # Saturday
    assert ev.entry_date(date(2019, 7, 4), time(6, 0), CAL) == date(2019, 7, 5)  # holiday


# ----------------------------------------------------------------------------
# Point-in-time trigger, no backdating, refractory
# ----------------------------------------------------------------------------


def test_no_backdating_trigger_at_third_filing_and_later_buyer_ignored() -> None:
    mon, tue, wed, thu = (date(2019, 6, 3) + timedelta(days=i) for i in range(4))
    nxt_mon = date(2019, 6, 10)
    owners = {a: [ev.Owner(c)] for a, c in (("A1", "1"), ("A2", "2"), ("A3", "3"), ("A4", "4"))}
    ps = [_p("A1", mon, "1000", "20.00", at=_utc(mon)),
          _p("A2", tue, "1000", "20.10", at=_utc(tue)),
          _p("A3", wed, "1000", "20.20", at=_utc(thu)),  # filed Thursday 17:30 ET
          _p("A4", thu, "5000", "20.30", at=_utc(nxt_mon))]  # 4th buyer files next Monday
    arrivals = {"A1": _arr(mon), "A2": _arr(tue), "A3": _arr(thu), "A4": _arr(nxt_mon)}
    out = ev.replay_issuer(ps, owners, arrivals, CAL, individual=False)
    prim = [e for e in out if e.scenario == "primary_cluster"]
    assert len(prim) == 1
    e = prim[0].record()
    assert e["tau_utc"] == _utc(thu) and e["trigger_accession"] == "A3"
    assert e["entry_date"] == date(2019, 6, 7)  # Friday open
    assert e["n_units"] == 3 and e["total_usd"] == pytest.approx(60_300.0)
    assert e["last_tx_date"] == wed and "A4" not in e["accessions"]  # no post-tau buyer


def test_refractory_30_market_days() -> None:
    owners = {f"A{i}": [ev.Owner(str(i))] for i in range(1, 7)}

    def cluster(first, accs):
        return [_p(a, first + timedelta(days=k), price=str(20 + k), at=_utc(first + timedelta(
            days=k))) for k, a in enumerate(accs)]

    d1 = date(2019, 3, 4)  # Monday; entry of the first event = Wed 03-06 (+1)
    d2 = date(2019, 4, 8)  # 23 market days after 03-06 -> still blocked
    d3 = date(2019, 4, 22)  # beyond 30 market days -> allowed
    ps = cluster(d1, ["A1", "A2", "A3"]) + cluster(d2, ["A4", "A5", "A6"])
    ps += [_p(f"B{k}", d3 + timedelta(days=k), price=str(30 + k),
              at=_utc(d3 + timedelta(days=k))) for k in range(3)]
    owners.update({f"B{k}": [ev.Owner(f"b{k}")] for k in range(3)})
    arrivals = {p.accession: _arr(p.transaction_date) for p in ps}
    out = [e for e in ev.replay_issuer(ps, owners, arrivals, CAL, individual=False)
           if e.scenario == "primary_cluster"]
    assert [e.acceptance_date_et for e in out] == [date(2019, 3, 6), date(2019, 4, 24)]
    first_entry = out[0].entry_date
    assert CAL.offset(first_entry, 30) > date(2019, 4, 10)  # d2 cluster fell in the block


def test_individual_control_one_unit_only() -> None:
    d = date(2019, 6, 3)
    owners = {"A1": [ev.Owner("1")], "A2": [ev.Owner("2")]}
    ps = [_p("A1", d, "1000", "20", at=_utc(d))]
    out = ev.replay_issuer(ps, owners, {"A1": _arr(d)}, CAL)
    assert [e.scenario for e in out] == ["individual_control"]
    ps.append(_p("A2", d + timedelta(days=3), "1000", "21", at=_utc(d + timedelta(days=3))))
    out = ev.replay_issuer(ps, owners, {"A1": _arr(d), "A2": _arr(d + timedelta(days=3))},
                           CAL)
    # the 2nd buyer is not another individual event; it completes a >= 2-unit sensitivity
    assert [e.scenario for e in out] == ["individual_control", "sens_2plus"]


# ----------------------------------------------------------------------------
# Shared vehicle dedupe
# ----------------------------------------------------------------------------


def test_shared_vehicle_dedupe_eidos_like() -> None:
    d = date(2019, 5, 24)
    owners = {"E1": [ev.Owner("aguiar")], "E2": [ev.Owner("kumar")], "E3": [ev.Owner("satvat")]}
    rows = [_p(a, d, "3311500", "25.93", "I", at=_utc(d), line=1) for a in ("E1", "E2", "E3")]
    m = ev.window_metrics(rows, owners)
    assert m.n_units == 1 and len(m.dup_rows) == 2
    assert m.total_usd == pytest.approx(3_311_500 * 25.93)  # counted once
    naive = ev.window_metrics(rows, owners, dedupe_shared_vehicle=False)
    assert naive.n_units == 3 and naive.total_usd == pytest.approx(3 * 3_311_500 * 25.93)
    # direct rows with the same numbers are NOT merged
    direct = [_p(a, d, "100", "10", "D", at=_utc(d)) for a in ("E1", "E2", "E3")]
    assert ev.window_metrics(direct, owners).n_units == 3
    out = ev.replay_issuer(rows, owners, {a: _arr(d) for a in ("E1", "E2", "E3")}, CAL)
    assert not [e for e in out if e.scenario == "primary_cluster"]


# ----------------------------------------------------------------------------
# Bitemporal Form 4/A
# ----------------------------------------------------------------------------


def _filing(acc, doc, owners, fad, dos, at):
    return bt.FilingInfo(acc, "X", doc, frozenset(owners), fad, dos, at)


def test_amendment_matching_ambac_like() -> None:
    d = date(2019, 5, 30)
    fl = [_filing("O1", "4", {"9"}, d, None, _utc(d)),
          _filing("A1", "4/A", {"9"}, d + timedelta(days=1), d, _utc(d + timedelta(days=1))),
          _filing("Z1", "4/A", {"8"}, d, date(2018, 12, 20), _utc(d))]
    rows = [bt.RowInfo("O1", i, d, s) for i, s in ((1, "995"), (2, "5"), (3, "1000"))]
    rows += [bt.RowInfo("A1", i, d, s) for i, s in ((1, "995"), (2, "5"), (3, "1000"))]
    sup, orig, audit = bt.resolve_amendments(fl, rows, [(date(2019, 1, 1), date(2019, 12, 31))])
    assert orig == {"A1": "O1"} and audit.matched_by_original_date == 1
    assert sup == {("O1", 1): _utc(d + timedelta(days=1)), ("O1", 2): _utc(d + timedelta(
        days=1)), ("O1", 3): _utc(d + timedelta(days=1))}
    assert audit.unmatched == 1 and audit.unmatched_reasons["original_outside_ingested_window"]


def _amend_case(amend_at):
    mon = date(2019, 6, 3)
    owners = {"O1": [ev.Owner("1")], "A1": [ev.Owner("1")], "B": [ev.Owner("2")],
              "C": [ev.Owner("3")]}
    orig = _p("O1", mon, "1000", "15.10", at=_utc(mon), superseded=amend_at)
    amend = _p("A1", mon, "1000", "15.18", at=amend_at)
    others = [_p("B", mon + timedelta(days=1), "1000", "15.30",
                 at=_utc(mon + timedelta(days=1))),
              _p("C", mon + timedelta(days=2), "1000", "15.40",
                 at=_utc(mon + timedelta(days=3)))]
    arrivals = {"O1": _arr(mon), "A1": _arr(amend_at.date()), "B": _arr(mon + timedelta(1)),
                "C": _arr(mon + timedelta(days=3))}
    out = ev.replay_issuer([orig, amend, *others], owners, arrivals, CAL, individual=False)
    return [e.record() for e in out if e.scenario == "primary_cluster"]


def test_later_amendment_does_not_rewrite_a_triggered_event() -> None:
    (e,) = _amend_case(_utc(date(2019, 6, 20)))  # 4/A after tau (06-06)
    assert "O1" in e["accessions"] and "A1" not in e["accessions"]
    assert e["total_usd"] == pytest.approx(1000 * (15.10 + 15.30 + 15.40))


def test_amendment_before_tau_replaces_volume_without_double_count() -> None:
    (e,) = _amend_case(_utc(date(2019, 6, 4), time(12, 0)))  # 4/A before tau
    assert "A1" in e["accessions"] and "O1" not in e["accessions"]
    assert e["n_rows"] == 3 and e["n_units"] == 3
    assert e["total_usd"] == pytest.approx(1000 * (15.18 + 15.30 + 15.40))


def test_late_amendment_cannot_trigger_stale_cluster() -> None:
    mon = date(2019, 6, 3)
    owners = {a: [ev.Owner(a)] for a in ("O", "B", "C")}
    stale = [_p("O", mon, at=_utc(mon), price="10"), _p("B", mon, at=_utc(mon), price="11"),
             _p("C", mon, at=_utc(date(2019, 8, 30)), price="12")]  # 88 days after the trade
    arrivals = {"O": _arr(mon), "B": _arr(mon), "C": _arr(date(2019, 8, 30))}
    out = ev.replay_issuer(stale, owners, arrivals, CAL, individual=False)
    assert not [e for e in out if e.scenario == "primary_cluster"]


# ----------------------------------------------------------------------------
# ADDV split invariance
# ----------------------------------------------------------------------------


def test_close_times_volume_is_split_invariant_synthetic() -> None:
    # 4:1 split: Yahoo divides pre-split close by 4 and multiplies volume by 4
    raw_close, raw_vol = 400.0, 1_000.0
    adj_close, adj_vol = raw_close / 4, raw_vol * 4
    assert adj_close * adj_vol == pytest.approx(raw_close * raw_vol)
    days = [date(2019, 6, 3) + timedelta(days=i) for i in range(5)]
    prices = pl.DataFrame({"date": days, "close": [adj_close] * 5, "volume": [adj_vol] * 5})
    m = un.price_window_metrics(prices, [(date(2020, 1, 1), 4.0)], date(2019, 6, 10), days)
    assert m["addv_60d_usd"] == pytest.approx(5 * raw_close * raw_vol / 60)
    assert m["prior_close_nominal"] == pytest.approx(raw_close)  # close undone for the split
    assert m["prior_trading_days_60"] == 5


@pytest.mark.parametrize("cik,split_day,ratio", [("0001318605", date(2020, 8, 31), 5.0),
                                                 ("0000040545", date(2021, 8, 2), 0.125)])
def test_dollar_volume_continuous_across_real_splits(cik, split_day, ratio) -> None:
    p = Path(__file__).resolve().parents[1] / "data" / "raw" / "prices" / f"{cik}.parquet"
    if not p.is_file():
        pytest.skip("cached Yahoo prices not available")
    with no_network_guard():
        df = pl.read_parquet(p)
    pre = df.filter(pl.col("date") < split_day).tail(20)
    post = df.filter(pl.col("date") >= split_day).head(20)
    jump = (post["close"] * post["volume"]).median() / (pre["close"] * pre["volume"]).median()
    # unadjusted volume would show a jump of ~`ratio` (5x TSLA, 1/8 GE); adjusted: none
    assert 0.5 < jump < 2.0
    assert abs(math.log(jump / ratio)) > math.log(2)


# ----------------------------------------------------------------------------
# Entity regime and event-level price admissibility
# ----------------------------------------------------------------------------


def test_regimes_point_in_time() -> None:
    annual = [{"filing_date": date(2017, 3, 1), "form": "20-F"},
              {"filing_date": date(2018, 3, 1), "form": "10-K"}]
    assert not un.fpi_at(date(2019, 6, 1), annual, date(2017, 3, 1), date(2017, 12, 27))  # Teva
    assert un.fpi_at(date(2017, 6, 1), annual, date(2017, 3, 1), date(2017, 12, 27))
    # N-54C closes the BDC regime; a later N-54A re-opens it
    assert not un.bdc_or_fund_at(date(2019, 6, 1), date(2011, 4, 1), date(2018, 4, 2), None,
                                 None)
    assert un.bdc_or_fund_at(date(2019, 6, 1), date(2018, 8, 10), None, None, None)
    assert un.bdc_or_fund_at(date(2019, 6, 1), None, None, date(2008, 1, 1), date(2019, 2, 1))
    assert not un.bdc_or_fund_at(date(2022, 6, 1), None, None, date(2008, 1, 1),
                                 date(2021, 2, 25))  # Seven Hills: fund until 2021


def test_event_level_price_admissibility() -> None:
    tx = {"A#1": {"market_date": date(2019, 6, 3), "in_nominal_range": True},
          "A#2": {"market_date": date(2019, 6, 4), "in_nominal_range": True},
          "B#1": {"market_date": None, "in_nominal_range": None}}
    assert un.event_rows_in_range(["A#1", "A#2"], tx)
    assert not un.event_rows_in_range(["A#1", "B#1"], tx)
    assert not un.event_rows_in_range(["A#1", "C#9"], tx)


# ----------------------------------------------------------------------------
# Delisting classifier
# ----------------------------------------------------------------------------


def test_delisting_classifier() -> None:
    ted = date(2022, 10, 4)
    ma = [("DEFM14A", date(2022, 8, 1)), ("25-NSE", ted), ("8-K", date(2022, 10, 3))]
    assert da.classify_exit(ma, ted, "no_price_data_delisted")[:2] == (
        "likely_ma_or_buyout", "ma_form_in_window")
    assert da.classify_exit([("SC TO-T/A", date(2022, 9, 1))], ted, "x")[0] == \
        "likely_ma_or_buyout"
    distress = [("8-K", date(2022, 9, 1)), ("25-NSE", ted), ("15-12G", ted)]
    assert da.classify_exit(distress, ted, "no_price_data_delisted")[:2] == (
        "no_ma_filing_detected_potential_distress", "exit_filing_without_ma")
    old_ma = [("DEFM14A", date(2021, 1, 1))]  # outside [-180, +60]
    assert da.classify_exit(old_ma, ted, "x")[0] == "no_ma_filing_detected_potential_distress"
    assert da.classify_exit([], None, "missing_dates_partial")[1] == \
        "partial_coverage_post_restructuring"
    assert da.classify_exit([], None, "no_price_data_other")[0] == "other_or_unclassified"
    assert da.classify_exit([], ted, "x", recent_oldest=date(2024, 1, 1))[1] == \
        "window_outside_filings_recent"
