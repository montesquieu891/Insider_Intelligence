"""T4b tests: total-return legs (dividends), CTPR portfolio construction and costs, M2 control
cleaning and matching balance, two-way clustered errors, Benjamini-Hochberg / Holm, and the
survivorship bounds. Fully offline (synthetic fixtures only)."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np
import polars as pl
import pytest

from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.quant import ctpr
from insider_intel.quant import events as ev
from insider_intel.quant import incremental as inc
from insider_intel.quant import inference as inf
from insider_intel.quant import returns as rt
from insider_intel.quant import survival_bounds as sb

# weekdays from 2019-01-01 to 2023-02-28 (the holdout wall must cut the 2023 part)
CAL = ev.MarketCalendar(d for d in (date(2019, 1, 1) + timedelta(days=i) for i in range(1520))
                        if d.weekday() < 5)
DAYS = [d for d in CAL.days if date(2019, 3, 1) <= d <= date(2019, 6, 28)]


def _series(closes, opens=None, adj=None, days=DAYS):
    n = len(closes)
    df = pl.DataFrame({"date": days[:n], "open": opens or closes, "close": closes,
                       "adj_close": adj or closes})
    s, q = rt.adjust_frame(df, "X")
    assert s is not None
    return s, q


def _div_case(ex_idx: int, div: float = 1.0, n: int = 40):
    """Close and open flat at 100 (price-only return 0); a dividend goes ex on ``ex_idx``.
    Yahoo back-adjusts days before the ex-date by (1 - div / close_prev), so the only total
    return in the series is the dividend: 1 / 0.99 - 1."""
    closes = [100.0] * n
    f = 1 - div / 100.0
    adj = [c * (f if i < ex_idx else 1.0) for i, c in enumerate(closes)]
    return _series(closes, opens=list(closes), adj=adj)


MKT = {d: 1.0 for d in CAL.days}  # flat market -> BHAR = executable return


# ----------------------------------------------------------------------------
# 1. Total-return legs and the exact multiplicative identity
# ----------------------------------------------------------------------------


@pytest.mark.parametrize("ex_idx,expected_exec", [
    (15, 1 / 0.99 - 1),  # ex-date after entry: the holder collects the dividend
    (5, 0.0),            # ex-date before entry: nothing to collect inside the window
    (10, 0.0),           # ex-date ON the entry day: bought ex-dividend at the open
    (35, 0.0),           # ex-date after the exit: not collected
])
def test_adj_open_dividend_and_identity(ex_idx: int, expected_exec: float) -> None:
    s, q = _div_case(ex_idx)
    assert q == []
    entry, first_tx = DAYS[10], DAYS[3]
    r = rt.event_returns(s, entry, first_tx, CAL, MKT, horizons=(1, 5, 20))
    assert r["return_status"] == "ok"
    assert r["ret_exec_20"] == pytest.approx(expected_exec, abs=1e-12)
    assert r["bhar_mkt_20"] == pytest.approx(expected_exec, abs=1e-12)
    # exact identity: (1 + pre)(1 + gap)(1 + exec) = adj_close(exit) / adj_close(first_tx)
    x = s.at(r["exit_date_20"])
    lhs = (1 + r["ret_pre_filing"]) * (1 + r["ret_open_gap"]) * (1 + r["ret_exec_20"])
    assert lhs == pytest.approx(s.adj_close[x] / s.adj_close[s.at(first_tx)], rel=1e-12)
    # total return over the whole span always includes the dividend once
    assert lhs == pytest.approx(1 / 0.99 if 3 < ex_idx <= 29 else 1.0, rel=1e-12)


def test_ex_date_on_entry_shows_in_gap_not_in_drift() -> None:
    s, _ = _div_case(10)
    r = rt.event_returns(s, DAYS[10], DAYS[3], CAL, MKT, horizons=(1,))
    # the dividend belongs to whoever held at the previous close: it is in the open gap,
    # never in the executable drift of a buyer at the ex-date open
    assert r["ret_pre_filing"] == pytest.approx(0.0)
    assert r["ret_open_gap"] == pytest.approx(1 / 0.99 - 1)
    assert r["ret_exec_1"] == pytest.approx(0.0)


def test_legs_with_moves_and_h1_is_intraday() -> None:
    closes = [10.0] * 5 + [11.0, 12.0, 12.5, 13.0, 14.0]
    opens = list(closes)
    opens[7] = 12.2  # entry-day open
    s, _ = _series(closes, opens=opens)
    r = rt.event_returns(s, DAYS[7], DAYS[2], CAL, MKT, horizons=(1, 2))
    assert r["ret_pre_filing"] == pytest.approx(12.0 / 10.0 - 1)
    assert r["ret_open_gap"] == pytest.approx(12.2 / 12.0 - 1)
    assert r["ret_exec_1"] == pytest.approx(12.5 / 12.2 - 1)  # open -> close of entry day
    assert r["ret_exec_2"] == pytest.approx(13.0 / 12.2 - 1)


def test_quality_log_and_invalid_open() -> None:
    df = pl.DataFrame({"date": DAYS[:4], "open": [10.0, 0.0, 10.0, 10.0],
                       "close": [10.0, 10.0, -1.0, 10.0],
                       "adj_close": [10.0, 10.0, 10.0, None]})
    s, q = rt.adjust_frame(df, "X")
    issues = sorted(x["issue"] for x in q)
    assert issues == ["adj_close_nonpositive_or_null", "close_nonpositive_or_null",
                      "open_nonpositive_or_null"]
    assert s is not None and s.dates == DAYS[:2] and s.adj_open[1] is None
    r = rt.event_returns(s, DAYS[1], DAYS[0], CAL, MKT, horizons=(1,))
    assert r["return_status"] == "invalid_entry_open"


def test_holdout_wall_censors_and_never_loads_2023() -> None:
    days = [d for d in CAL.days if date(2022, 9, 1) <= d <= date(2023, 2, 28)]
    df = pl.DataFrame({"date": days, "open": [10.0] * len(days), "close": [10.0] * len(days),
                       "adj_close": [10.0] * len(days)})
    s, _ = rt.adjust_frame(df, "X")
    assert s is not None and s.last_date < rt.HOLDOUT_WALL
    entry = date(2022, 12, 1)
    r = rt.event_returns(s, entry, date(2022, 11, 28), CAL, MKT, horizons=(5, 60))
    assert r["status_5"] == "ok"
    assert r["status_60"] == "censored_holdout" and r["ret_exec_60"] is None
    assert all(d < rt.HOLDOUT_WALL for d, _ in rt.position_returns(s, entry, 60, CAL))


def test_truncated_series_flagged() -> None:
    s, _ = _series([10.0] * 30)
    r = rt.event_returns(s, DAYS[20], DAYS[18], CAL, MKT, horizons=(5, 20))
    assert r["status_5"] == "ok"
    assert r["status_20"] == "truncated_before_H" and r["bhar_mkt_20"] is None
    assert r["partial_ret_20"] == pytest.approx(0.0)


def test_market_benchmark_compounds_same_sessions() -> None:
    s, _ = _series([10.0] * 40)
    mkt = {d: 1.01 for d in CAL.days}
    r = rt.event_returns(s, DAYS[10], DAYS[8], CAL, mkt, horizons=(5,))
    assert r["mkt_ret_5"] == pytest.approx(1.01 ** 5 - 1)
    assert r["bhar_mkt_5"] == pytest.approx(-(1.01 ** 5 - 1))


def test_prior_features_use_only_bars_before_entry() -> None:
    closes = [100.0 * 1.01 ** i for i in range(80)]
    days = CAL.days[CAL.days.index(date(2019, 3, 1)):][:80]
    s, _ = _series(closes, days=days)
    entry = days[70]
    f = rt.prior_features(s, entry, CAL)
    assert f["prior_ret_20d"] == pytest.approx(1.01 ** 20 - 1)
    assert f["prior_ret_60d"] == pytest.approx(1.01 ** 60 - 1)
    # a crash on/after entry must not change the ex-ante features
    closes2 = closes[:70] + [1.0] * 10
    s2, _ = _series(closes2, days=days)
    assert rt.prior_features(s2, entry, CAL) == f


# ----------------------------------------------------------------------------
# 2. CTPR daily portfolio
# ----------------------------------------------------------------------------


def test_position_returns_open_entry_close_exit_no_lookahead() -> None:
    closes = [10.0, 10.0, 11.0, 12.0, 13.0, 14.0, 100.0]
    opens = [10.0, 10.0, 10.5, 12.0, 13.0, 14.0, 100.0]
    s, _ = _series(closes, opens=opens)
    pr = rt.position_returns(s, DAYS[2], 3, CAL)
    assert [d for d, _ in pr] == DAYS[2:5]  # exits at the close of session entry + H - 1
    assert pr[0][1] == pytest.approx(11.0 / 10.5 - 1)  # day 1: open -> close
    assert pr[1][1] == pytest.approx(12.0 / 11.0 - 1)
    assert pr[2][1] == pytest.approx(13.0 / 12.0 - 1)
    total = np.prod([1 + r for _, r in pr]) - 1
    assert total == pytest.approx(13.0 / 10.5 - 1)  # = ret_exec_H of the event
    assert all(d < DAYS[5] for d, _ in pr)  # the later jump is never touched


def test_portfolio_costs_round_trip_exact() -> None:
    d = DAYS
    p1 = ctpr.Position("a", 1e6, [(d[0], 0.01), (d[1], 0.02), (d[2], -0.01)])
    p2 = ctpr.Position("b", 3e6, [(d[1], 0.04)])  # one-day holding: full round trip
    port = ctpr.build_portfolio([p1, p2], "ew", cost_bps=50)
    got = dict(zip(port["date"].to_list(), port["ret"].to_list(), strict=True))
    c = 0.005
    assert got[d[0]] == pytest.approx(0.01 - c / 2)
    assert got[d[1]] == pytest.approx((0.02 + (0.04 - c)) / 2)
    assert got[d[2]] == pytest.approx(-0.01 - c / 2)
    assert port["n_pos"].to_list() == [1, 2, 1]
    gross = ctpr.build_portfolio([p1, p2], "ew", cost_bps=0)
    assert gross["ret"].to_list()[1] == pytest.approx(0.03)


def test_capped_weights() -> None:
    assert ctpr.capped_weights([1.0, 9.0]) == [0.5, 0.5]  # cap infeasible with n < 10
    vals = [100.0] + [1.0] * 14
    w = ctpr.capped_weights(vals)
    assert sum(w) == pytest.approx(1.0)
    assert max(w) == pytest.approx(0.10)
    assert w[1] == pytest.approx(0.9 / 14)
    w2 = ctpr.capped_weights([5.0] * 20)
    assert w2 == pytest.approx([0.05] * 20)


def test_regression_recovers_alpha_and_beta() -> None:
    rng = np.random.default_rng(1)
    days = DAYS[:80]
    mkt = rng.normal(0, 0.01, len(days))
    ff = pl.DataFrame({"date": days, "mkt_rf": mkt, "rf": [0.0001] * len(days),
                       **{k: rng.normal(0, 0.005, len(days)) for k in
                          ("smb", "hml", "rmw", "cma", "mom", "st_rev")}})
    ret = 0.0001 + 0.0005 + 1.2 * mkt  # rf + alpha + beta * mkt
    port = pl.DataFrame({"date": days, "ret": ret, "n_pos": [3] * len(days)})
    r = ctpr.regress(port, ff, "capm")
    assert r["alpha_daily"] == pytest.approx(0.0005, abs=1e-10)
    assert r["beta_mkt_rf"] == pytest.approx(1.2, abs=1e-8)
    assert r["nw_lags"] == 5


# ----------------------------------------------------------------------------
# 3. M2 control cleaning and matching balance
# ----------------------------------------------------------------------------


def _pp(issuer, acc, td, owner_note=""):
    return ev.Purchase(issuer, acc, 1, td, "1000", "20", "D", datetime(2019, 6, 1))


def test_multi_unit_windows_and_clean_controls() -> None:
    owners = {"a1": [ev.Owner("o1")], "a2": [ev.Owner("o2")], "a3": [ev.Owner("o1")],
              "b1": [ev.Owner("o9")]}
    purchases = [_pp("X", "a1", date(2019, 5, 6)), _pp("X", "a2", date(2019, 5, 10)),
                 _pp("X", "a3", date(2019, 5, 7)),  # same owner as a1: still 2 units
                 _pp("Y", "b1", date(2019, 5, 6))]
    w = inc.multi_unit_windows(purchases, owners)
    assert set(w) == {"X"}  # Y has a single unit
    assert (date(2019, 5, 6), date(2019, 5, 10)) in w["X"]
    controls = pl.DataFrame({"issuer_cik": ["X", "X", "Y"],
                             "entry_date": [date(2019, 6, 3), date(2019, 9, 2),
                                            date(2019, 5, 8)]})
    out = inc.clean_controls(controls, w, CAL, k=30)
    # 2019-06-03 is within 30 sessions of the X window; 2019-09-02 is not (> 30 sessions)
    assert out["contaminated_pm30"].to_list() == [True, False, False]


def test_matching_without_replacement_caliper_and_balance() -> None:
    def frame(ids, tot, addv, q="2019q2"):
        return inc.add_match_vars(pl.DataFrame({
            "event_id": ids, "issuer_cik": ids, "total_usd": tot, "addv_60d_usd": addv,
            "event_year": [2019] * len(ids), "entry_date": [date(2019, 5, 6)] * len(ids),
            "prior_ret_20d": [0.0] * len(ids), "prior_ret_60d": [0.0] * len(ids),
            "vol_60d": [0.02] * len(ids)}))
    t = frame(["t1", "t2"], [1e5, 1e6], [1e6, 1e7])
    c = frame(["c1", "c2", "c3", "c4"], [1.01e5, 1.02e5, 1.0e6, 5e8], [1e6, 1e6, 1.02e7, 1e6])
    pairs = inc.match(t, c, k=1)
    got = dict(zip(pairs["treated_id"].to_list(), pairs["control_id"].to_list(), strict=True))
    assert got == {"t1": "c1", "t2": "c3"}
    assert pairs["control_id"].n_unique() == pairs.height  # no replacement
    p2 = inc.match(t, c, k=2)
    assert "c4" not in p2["control_id"].to_list()  # outside the 0.25 SD caliper
    assert p2.filter(pl.col("treated_id") == "t2").height == 1  # caliper leaves t2 1 control
    bal = inc.balance(t, c, pairs)
    after = dict(zip(bal["variable"].to_list(), bal["smd_after"].to_list(), strict=True))
    before = dict(zip(bal["variable"].to_list(), bal["smd_before"].to_list(), strict=True))
    assert abs(after["log_total_usd"]) < abs(before["log_total_usd"])


# ----------------------------------------------------------------------------
# 4. Two-way clustered errors, BH and Holm
# ----------------------------------------------------------------------------


def test_twoway_cluster_se_exceeds_naive_under_month_dependence() -> None:
    rng = np.random.default_rng(7)
    months = np.repeat(np.arange(24), 40)
    issuers = rng.integers(0, 300, len(months))
    x = rng.normal(0, 1, 24)[months] + rng.normal(0, 0.3, len(months))  # month-level regressor
    y = 0.0 * x + rng.normal(0, 1, 24)[months] + rng.normal(0, 1, len(months))
    X = np.column_stack([np.ones(len(y)), x])
    r = inf.ols_cluster(y, X, ["const", "x"], [issuers, months])
    assert r.n_clusters == (len(set(issuers)), 24)
    assert r.df == 23
    assert r.se[1] > 2 * r.se_naive[1]
    assert r.se[0] > 2 * r.se_naive[0]


def test_one_way_cluster_matches_statsmodels() -> None:
    import statsmodels.api as sm
    rng = np.random.default_rng(3)
    g = np.repeat(np.arange(30), 10)
    x = rng.normal(size=300)
    y = 1 + 0.5 * x + rng.normal(size=30)[g] + rng.normal(size=300)
    X = sm.add_constant(x)
    mine = inf.ols_cluster(y, X, ["const", "x"], [g])
    ref = sm.OLS(y, X).fit(cov_type="cluster", cov_kwds={"groups": g})
    assert mine.se == pytest.approx(ref.bse, rel=1e-8)


def test_benjamini_hochberg_and_holm() -> None:
    p = [0.01, 0.04, 0.03, 0.005]
    assert inf.benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert inf.holm(p) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert inf.benjamini_hochberg([0.5]) == [0.5]


def test_sign_flip_and_bootstrap_deterministic() -> None:
    d = [0.05] * 20
    assert inf.sign_flip_pvalue(d) < 0.001
    assert inf.sign_flip_pvalue([0.1, -0.1] * 10) == pytest.approx(1.0)
    lo, hi = inf.cluster_bootstrap_ci([1.0, 2.0, 3.0, 4.0], ["a", "a", "b", "c"])
    assert lo <= 2.5 <= hi
    assert inf.cluster_bootstrap_ci([1.0, 2.0, 3.0, 4.0], ["a", "a", "b", "c"]) == (lo, hi)


def test_deflated_sharpe_penalizes_many_trials() -> None:
    rng = np.random.default_rng(5)
    r = rng.normal(0.001, 0.01, 500)
    few = inf.deflated_sharpe(r, 2, 0.002)["dsr"]
    many = inf.deflated_sharpe(r, 1000, 0.002)["dsr"]
    assert 0 <= many < few <= 1


# ----------------------------------------------------------------------------
# 5. Survivorship bounds
# ----------------------------------------------------------------------------


def test_timing_groups() -> None:
    e = date(2019, 6, 3)
    assert sb.timing_group("no_ma_filing_detected_potential_distress", e,
                           e + timedelta(days=100)) == "near_non_ma"
    assert sb.timing_group("likely_ma_or_buyout", e, e + timedelta(days=180)) == "near_ma"
    assert sb.timing_group("likely_ma_or_buyout", e, e + timedelta(days=181)) == "late_ma"
    assert sb.timing_group("x", e, e - timedelta(days=1)) == "unknown_timing"
    assert sb.timing_group("x", e, None) == "unknown_timing"


def test_survival_bounds_arithmetic() -> None:
    audit = pl.DataFrame({
        "event_id": ["a", "b", "c", "d"], "issuer_cik": ["1", "2", "3", "4"],
        "issuer_name": ["A", "B", "C", "D"],
        "exit_label": ["no_ma_filing_detected_potential_distress", "likely_ma_or_buyout",
                       "no_ma_filing_detected_potential_distress",
                       "no_ma_filing_detected_potential_distress"],
        "terminal_event_date": [date(2019, 7, 1), date(2019, 8, 1), date(2021, 1, 1),
                                date(2019, 7, 1)]})
    entry = {k: date(2019, 6, 3) for k in "abcd"}
    missing = sb.classify_missing(audit, entry, {"a": 10.0, "b": 3.0, "c": 2.5, "d": 1.0})
    assert missing["timing_group"].to_list() == ["near_non_ma", "near_ma", "late_non_ma",
                                                 "near_non_ma"]
    eff = sb.group_counts(missing, 0.5)  # 'd' fails the US$ 2 filter
    assert eff["near_non_ma"] == 0.5 and eff["near_ma"] == 0.5 and eff["late_non_ma"] == 0.5
    obs = [0.02, 0.04]  # mean 3 %
    rows = {r["scenario"]: r for r in sb.bounds(obs, eff)}
    assert rows["s0_observed_only"]["mean_bhar"] == pytest.approx(0.03)
    # S1: (0.06 + 0.5 * -0.30 + 0.5 * 0 + 0.5 * -0.05) / 3.5
    assert rows["s1_conservative"]["mean_bhar"] == pytest.approx((0.06 - 0.15 - 0.025) / 3.5)
    assert rows["s3_extreme_lower"]["mean_bhar"] == pytest.approx((0.06 - 0.5 - 0.15) / 3.5)
    assert rows["s3_extreme_lower"]["n_imputed_effective"] == pytest.approx(1.5)


def test_t4b_units_run_offline() -> None:
    with no_network_guard() as g:
        s, _ = _div_case(15)
        rt.event_returns(s, DAYS[10], DAYS[3], CAL, MKT)
        ctpr.build_portfolio([ctpr.Position("a", 1.0, rt.position_returns(s, DAYS[10], 5,
                                                                          CAL))], "addv", 20)
    assert g["attempts"] == 0
    assert not math.isnan(inf.sharpe([0.01, 0.02, -0.01]))


# ----------------------------------------------------------------------------
# Amendment 03d: sample parameterization (pilot behaviour must stay identical)
# ----------------------------------------------------------------------------


def test_year_controls_reduce_to_pilot_and_generalize() -> None:
    assert inc.CONTROLS == ("log_total_usd", "log_addv", "prior_ret_20d", "prior_ret_60d",
                            "vol_60d", "year_2022")
    assert inc.year_dummies((2022, 2019)) == ("year_2022",)
    assert inc.controls_for(range(2016, 2023))[-6:] == tuple(
        f"year_{y}" for y in range(2017, 2023))


def test_add_match_vars_and_month_fe_drop_every_year_dummy() -> None:
    rng = np.random.default_rng(7)
    n = 120
    years = [2016 + i % 3 for i in range(n)]
    entry = [date(y, 1 + i % 12, 10) for i, y in enumerate(years)]
    df = inc.add_match_vars(pl.DataFrame({
        "event_id": [f"e{i}" for i in range(n)], "issuer_cik": [f"c{i % 30}" for i in range(n)],
        "event_year": years, "entry_date": entry,
        "total_usd": rng.uniform(1e4, 1e6, n), "addv_60d_usd": rng.uniform(1e5, 1e7, n),
        "prior_ret_20d": rng.normal(0, .1, n), "prior_ret_60d": rng.normal(0, .1, n),
        "vol_60d": rng.uniform(.01, .05, n), "is_cluster": (np.arange(n) % 2).astype(float),
        "bhar_mkt_20": rng.normal(0, .1, n)}), (2016, 2017, 2018))
    assert "year_2016" not in df.columns
    assert df["year_2017"].sum() == years.count(2017)
    assert df["year_2018"].sum() == years.count(2018)
    ctl = inc.controls_for((2016, 2017, 2018))
    plain = inc.regression(df, "bhar_mkt_20", "is_cluster", ctl)
    fe = inc.regression(df, "bhar_mkt_20", "is_cluster", ctl, month_fe=True)
    assert plain["n"] == fe["n"] == n
    assert math.isfinite(fe["se_twoway"]) and math.isfinite(plain["se_twoway"])


def test_subsets_build_one_set_per_year() -> None:
    from insider_intel.quant import sensitivities as sens
    p = pl.DataFrame({"is_investable_primary": [True] * 4, "price_ge_5": [True] * 4,
                      "event_year": [2016, 2017, 2017, 2018], "has_c_level": [True] * 4,
                      "only_directors": [False] * 4})
    s = pl.DataFrame({"is_investable_primary": [True], "scenario": ["sens_2plus"]})
    out = sens.subsets(p, s, (2016, 2017, 2018))
    assert [out[f"year_{y}"].height for y in (2016, 2017, 2018)] == [1, 2, 1]
    assert "year_2019" not in out
    assert set(sens.subsets(p, s)) >= {"year_2019", "year_2022"}  # pilot default


def test_sample_helpers_and_holdout_refusal() -> None:
    from insider_intel.quant import evaluate as evl
    qs = [f"{y}q{q}" for y in range(2016, 2023) for q in range(1, 5)]
    assert evl.sample_years(qs) == tuple(range(2016, 2023))
    assert evl.sample_label(range(2016, 2023)) == "2016–2022"  # noqa: RUF001
    assert evl.sample_label((2019, 2022)) == "2019 + 2022"
    assert evl.ctpr_sets((2019, 2022)) == evl.CTPR_SETS_EW
    assert len(evl.ctpr_sets(range(2016, 2023))) == 5 + 7
    assert evl.default_report(evl.QUARTERS) == evl.REPORT_PATH
    assert evl.default_report(qs).name == "t4b_empirical_results_2016_2022.md"
    with pytest.raises(ValueError):
        evl.sample_years(["2022q4", "2023q1"])
    assert evl.main(["--quarters", *qs]) == 2  # refuses to reuse the frozen pilot events dir
    assert evl.main(["--quarters", "2023q1", "--events-dir", "x"]) == 2


def test_year_tests_pilot_is_single_2022_minus_2019() -> None:
    from insider_intel.quant import evaluate as evl
    rng = np.random.default_rng(3)
    n = 80
    yrs = [2019 if i % 2 else 2022 for i in range(n)]
    d = pl.DataFrame({"event_year": yrs, "bhar_mkt_20": rng.normal(0, .1, n),
                      "issuer_cik": [f"c{i % 20}" for i in range(n)],
                      "year_month": [f"{y}-{1 + i % 12:02d}" for i, y in enumerate(yrs)]})
    t = evl.year_tests(d, 20)
    assert [x["test_id"] for x in t] == ["year_2022_minus_2019_BHAR_H20"]
    m = d["bhar_mkt_20"]
    diff = m.filter(d["event_year"] == 2022).mean() - m.filter(d["event_year"] == 2019).mean()
    assert t[0]["beta"] == pytest.approx(diff)


def test_rel_to_project_accepts_relative_and_outside_paths(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from insider_intel.quant import evaluate as evl
    monkeypatch.chdir(evl.PROJECT_ROOT)
    assert evl.rel_to_project(Path("data/processed/quant/x")) == "data/processed/quant/x"
    assert evl.rel_to_project(evl.PROJECT_ROOT / "docs") == "docs"
    assert evl.rel_to_project(tmp_path) == tmp_path.as_posix()
