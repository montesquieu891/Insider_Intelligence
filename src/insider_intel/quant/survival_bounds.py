"""Survivorship sensitivity bounds (refined Shumway 1997; protocol §6.2 + Amendment 03c.6).

Missing events = primary events without an executable price (``events_delisting_audit``).
1. Keep those whose Form 4 average declared price (volume-weighted) is >= US$ 2.
2. Scale by the empirical ADDV pass rate of admissible events with price >= US$ 2.
3. Group by the distance from ``entry_date`` to ``terminal_event_date``:
   ``near_non_ma`` (<= 180 d, no M&A form), ``near_ma`` (<= 180 d, M&A), ``late_non_ma`` /
   ``late_ma`` (> 180 d), ``unknown_timing`` (no terminal date or terminal before entry).
4. Combined mean BHAR = (sum observed + sum_g n_g * r_g) / (n_obs + sum_g n_g) with the
   imputed return r_g of each scenario used directly as the event BHAR.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import numpy as np
import polars as pl

NEAR_DAYS = timedelta(days=180)
MA = "likely_ma_or_buyout"
GROUPS = ("near_non_ma", "near_ma", "late_non_ma", "late_ma", "unknown_timing")

# imputed BHAR per group; ``unknown_timing`` follows the late group of its M&A class
SCENARIOS: dict[str, dict[str, float]] = {
    "s0_observed_only": {},
    "s1_conservative": {"near_non_ma": -0.30, "near_ma": 0.0, "late_non_ma": -0.05,
                        "late_ma": -0.05, "unknown_timing": -0.05},
    "s1b_conservative_late0": {"near_non_ma": -0.30, "near_ma": 0.0, "late_non_ma": 0.0,
                               "late_ma": 0.0, "unknown_timing": 0.0},
    "s2_shumway_all_non_ma": {"near_non_ma": -0.30, "near_ma": 0.0, "late_non_ma": -0.30,
                              "late_ma": 0.0, "unknown_timing": -0.30},
    "s3_extreme_lower": {"near_non_ma": -1.00, "near_ma": 0.0, "late_non_ma": -0.30,
                         "late_ma": 0.0, "unknown_timing": -0.30},
}


def timing_group(exit_label: str, entry: Any, terminal: Any) -> str:
    ma = exit_label == MA
    if entry is None or terminal is None or terminal < entry:
        return "unknown_timing"
    near = terminal <= entry + NEAR_DAYS
    if near:
        return "near_ma" if ma else "near_non_ma"
    return "late_ma" if ma else "late_non_ma"


def classify_missing(audit: pl.DataFrame, entry_by_event: dict[str, Any],
                     avg_price: dict[str, float | None]) -> pl.DataFrame:
    rows = []
    for r in audit.iter_rows(named=True):
        e = entry_by_event.get(r["event_id"])
        p = avg_price.get(r["event_id"])
        rows.append({"event_id": r["event_id"], "issuer_cik": r["issuer_cik"],
                     "issuer_name": r["issuer_name"], "exit_label": r["exit_label"],
                     "entry_date": e, "terminal_event_date": r["terminal_event_date"],
                     "days_to_terminal": (r["terminal_event_date"] - e).days
                     if e is not None and r["terminal_event_date"] is not None else None,
                     "avg_form4_price": p, "price_ge_2": p is not None and p >= 2.0,
                     "timing_group": timing_group(r["exit_label"], e,
                                                  r["terminal_event_date"])})
    return pl.DataFrame(rows)


def group_counts(missing: pl.DataFrame, addv_pass_rate: float) -> dict[str, float]:
    m = missing.filter(pl.col("price_ge_2"))
    return {g: float(m.filter(pl.col("timing_group") == g).height) * addv_pass_rate
            for g in GROUPS}


def bounds(observed: Sequence[float], eff_counts: dict[str, float],
           scenarios: dict[str, dict[str, float]] = SCENARIOS) -> list[dict[str, Any]]:
    obs = np.asarray(observed, dtype=float)
    n_obs, s_obs = len(obs), float(obs.sum())
    out = []
    for name, imp in scenarios.items():
        n_add = sum(eff_counts.get(g, 0.0) for g in imp)
        s_add = sum(eff_counts.get(g, 0.0) * r for g, r in imp.items())
        n = n_obs + n_add
        out.append({"scenario": name, "n_observed": n_obs, "n_imputed_effective": n_add,
                    "mean_bhar": (s_obs + s_add) / n if n else float("nan"),
                    "shift_vs_observed": ((s_obs + s_add) / n - s_obs / n_obs)
                    if n and n_obs else float("nan")})
    return out
