"""Incremental-information test M1 (clusters) vs M2 (single buyers): protocol §5.2 + 03c.4.

1. ``multi_unit_windows``: from the eligible purchase rows (final post-4/A state), every
   7-day window of transaction dates with >= 2 economic units (any amount).
2. ``clean_controls``: an investable ``individual_control`` is kept only if no such window of
   its issuer touches [entry - 30 sessions, entry + 30 sessions].
3. ``match``: optimal assignment without replacement within the calendar quarter of
   ``entry_date`` on the standardized (log total_usd, log addv_60d) distance, caliper 0.25 SD
   per variable; k controls per cluster (1:1 primary, 1:3 robustness).
4. ``balance``: standardized mean differences before / after matching.
5. ``matched_differential`` and ``incremental_regression``.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import numpy as np
import polars as pl
from scipy.optimize import linear_sum_assignment

from insider_intel.quant import events as ev
from insider_intel.quant import inference as inf

CLEAN_SESSIONS = 30
CALIPER_SD = 0.25
MATCH_VARS = ("log_total_usd", "log_addv")
BALANCE_VARS = ("log_total_usd", "log_addv", "prior_ret_20d", "prior_ret_60d", "vol_60d")
BASE_CONTROLS = ("log_total_usd", "log_addv", "prior_ret_20d", "prior_ret_60d", "vol_60d")
PILOT_YEARS = (2019, 2022)


def year_dummies(years: Sequence[int]) -> tuple[str, ...]:
    """One dummy per sample year except the first (Amendment 03d.2; pilot -> year_2022)."""
    return tuple(f"year_{y}" for y in sorted(years)[1:])


def controls_for(years: Sequence[int]) -> tuple[str, ...]:
    return (*BASE_CONTROLS, *year_dummies(years))


CONTROLS = controls_for(PILOT_YEARS)
_BIG = 1e9


def multi_unit_windows(purchases: Sequence[ev.Purchase],
                       owners_by_acc: dict[str, list[ev.Owner]]
                       ) -> dict[str, list[tuple[date, date]]]:
    """Per issuer: (start, end) transaction-date spans of 7-day windows with >= 2 units."""
    by_issuer: dict[str, list[ev.Purchase]] = defaultdict(list)
    for p in purchases:
        by_issuer[p.issuer_cik].append(p)
    span = timedelta(days=ev.WINDOW_DAYS - 1)
    out: dict[str, list[tuple[date, date]]] = {}
    for cik, rows in by_issuer.items():
        rows = sorted(rows, key=lambda p: p.transaction_date)
        res = []
        for d in sorted({r.transaction_date for r in rows}):
            win = [r for r in rows if d <= r.transaction_date <= d + span]
            if len({r.accession for r in win}) < 2:
                continue  # one filing = one unit
            if ev.window_metrics(win, owners_by_acc).n_units >= 2:
                res.append((d, max(r.transaction_date for r in win)))
        if res:
            out[cik] = res
    return out


def clean_controls(controls: pl.DataFrame, windows: dict[str, list[tuple[date, date]]],
                   cal: ev.MarketCalendar, k: int = CLEAN_SESSIONS) -> pl.DataFrame:
    """Adds ``contaminated_pm30`` (bool) to the controls frame."""
    flags = []
    for cik, entry in controls.select("issuer_cik", "entry_date").iter_rows():
        lo = cal.offset(entry, -k) or entry
        hi = cal.offset(entry, k) or entry
        flags.append(any(a <= hi and b >= lo for a, b in windows.get(cik, [])))
    return controls.with_columns(pl.Series("contaminated_pm30", flags, dtype=pl.Boolean))


def add_match_vars(df: pl.DataFrame, years: Sequence[int] = PILOT_YEARS) -> pl.DataFrame:
    return df.with_columns(
        pl.col("total_usd").log().alias("log_total_usd"),
        pl.col("addv_60d_usd").log().alias("log_addv"),
        *[(pl.col("event_year") == int(c[5:])).cast(pl.Float64).alias(c)
          for c in year_dummies(years)],
        (pl.col("entry_date").dt.year().cast(pl.Utf8) + "q"
         + pl.col("entry_date").dt.quarter().cast(pl.Utf8)).alias("entry_quarter"),
        pl.col("entry_date").dt.strftime("%Y-%m").alias("year_month"),
    )


def match(treated: pl.DataFrame, controls: pl.DataFrame, k: int = 1,
          caliper_sd: float = CALIPER_SD) -> pl.DataFrame:
    """Rows: treated_id, control_id, rank (1..k), distance. Unmatched slots are omitted."""
    pool = pl.concat([treated.select(MATCH_VARS), controls.select(MATCH_VARS)])
    sd = {v: float(pool[v].std()) or 1.0 for v in MATCH_VARS}
    out = []
    for q in sorted(set(treated["entry_quarter"].to_list())):
        t = treated.filter(pl.col("entry_quarter") == q)
        c = controls.filter(pl.col("entry_quarter") == q)
        if c.height == 0:
            continue
        tz = np.column_stack([t[v].to_numpy() / sd[v] for v in MATCH_VARS])
        cz = np.column_stack([c[v].to_numpy() / sd[v] for v in MATCH_VARS])
        diff = np.abs(tz[:, None, :] - cz[None, :, :])
        dist = np.sqrt((diff ** 2).sum(axis=2))
        cost = np.where((diff <= caliper_sd).all(axis=2), dist, _BIG)
        rows = np.repeat(cost, k, axis=0)  # k slots per treated unit
        ri, ci = linear_sum_assignment(rows)
        tids, cids = t["event_id"].to_list(), c["event_id"].to_list()
        for r, cc in zip(ri, ci, strict=True):
            if rows[r, cc] >= _BIG:
                continue
            out.append({"treated_id": tids[r // k], "control_id": cids[cc],
                        "rank": r % k + 1, "distance": float(rows[r, cc]),
                        "entry_quarter": q})
    return pl.DataFrame(out, schema={"treated_id": pl.Utf8, "control_id": pl.Utf8,
                                     "rank": pl.Int32, "distance": pl.Float64,
                                     "entry_quarter": pl.Utf8})


def smd(a: Sequence[float], b: Sequence[float]) -> float:
    x = np.asarray([v for v in a if v is not None and not math.isnan(v)], dtype=float)
    y = np.asarray([v for v in b if v is not None and not math.isnan(v)], dtype=float)
    if len(x) < 2 or len(y) < 2:
        return float("nan")
    s = math.sqrt((x.var(ddof=1) + y.var(ddof=1)) / 2)
    return float((x.mean() - y.mean()) / s) if s > 0 else float("nan")


def balance(treated: pl.DataFrame, controls: pl.DataFrame, pairs: pl.DataFrame
            ) -> pl.DataFrame:
    mt = treated.filter(pl.col("event_id").is_in(pairs["treated_id"].unique().to_list()))
    mc = pairs.join(controls, left_on="control_id", right_on="event_id", how="left")
    rows = []
    for v in BALANCE_VARS:
        rows.append({"variable": v,
                     "mean_cluster_all": treated[v].mean(), "mean_control_all": controls[v].mean(),
                     "smd_before": smd(treated[v].to_list(), controls[v].to_list()),
                     "mean_cluster_matched": mt[v].mean(), "mean_control_matched": mc[v].mean(),
                     "smd_after": smd(mt[v].to_list(), mc[v].to_list())})
    return pl.DataFrame(rows)


def matched_differential(treated: pl.DataFrame, controls: pl.DataFrame, pairs: pl.DataFrame,
                         h: int) -> dict[str, Any]:
    col = f"bhar_mkt_{h}"
    cm = (pairs.join(controls.select("event_id", col), left_on="control_id",
                     right_on="event_id", how="left")
          .filter(pl.col(col).is_not_null())
          .group_by("treated_id").agg(pl.col(col).mean().alias("ctrl")))
    d = (treated.select("event_id", "issuer_cik", "year_month", col)
         .join(cm, left_on="event_id", right_on="treated_id", how="inner")
         .filter(pl.col(col).is_not_null())
         .with_columns((pl.col(col) - pl.col("ctrl")).alias("diff")))
    diffs = d["diff"].to_list()
    if len(diffs) < 3:
        return {"horizon": h, "n_pairs": len(diffs)}
    mt = inf.mean_test(diffs, d["issuer_cik"].to_list(), d["year_month"].to_list())
    return {"horizon": h, "n_pairs": len(diffs), "mean_cluster": float(d[col].mean()),
            "mean_matched_control": float(d["ctrl"].mean()), "mean_diff": mt["mean"],
            "median_diff": float(np.median(diffs)), "t_twoway": mt["t"], "p_twoway": mt["p"],
            "p_wilcoxon": inf.wilcoxon_pvalue(diffs),
            "p_sign_flip": inf.sign_flip_pvalue(diffs),
            "win_rate_diff": float(np.mean(np.asarray(diffs) > 0))}


def regression(df: pl.DataFrame, y: str, key: str, controls: Sequence[str] = CONTROLS,
               month_fe: bool = False) -> dict[str, Any]:
    cols = [key, *controls]
    d = df.select(y, *cols, "issuer_cik", "year_month").drop_nulls()
    names = ["const", *cols]
    X = np.column_stack([np.ones(d.height)] + [d[c].cast(pl.Float64).to_numpy() for c in cols])
    if month_fe:
        months = sorted(set(d["year_month"].to_list()))[1:]
        ym = d["year_month"].to_numpy()
        X = np.column_stack([X] + [(ym == m).astype(float) for m in months])
        names += [f"fe_{m}" for m in months]
        drop = [j for j, n in enumerate(names) if n.startswith("year_")]  # collinear with FE
        X = np.delete(X, drop, axis=1)
        names = [n for j, n in enumerate(names) if j not in drop]
    r = inf.ols_cluster(d[y].to_numpy(), X, names, [d["issuer_cik"].to_list(),
                                                    d["year_month"].to_list()])
    c = r.coef(key)
    return {"y": y, "key": key, "month_fe": month_fe, "n": r.nobs,
            "n_issuers": r.n_clusters[0], "n_months": r.n_clusters[1], "beta": c["beta"],
            "se_twoway": c["se"], "t": c["t"], "p": c["p"], "se_naive": c["se_naive"],
            "r2": r.r2}
