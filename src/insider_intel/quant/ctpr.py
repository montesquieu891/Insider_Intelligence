"""Daily calendar-time portfolio regressions (protocol §5.1 + Amendment 03c.3).

Portfolio for horizon H: on market day t it holds every event whose position is alive on t
(entered at the open of ``entry_date``, exits at the close of session entry + H - 1 or at the
last available bar). Position return on day 1 = adj_close / adj_open - 1, then close-to-close.
Weights are reset daily among the live positions:
- ``ew``: equal weights;
- ``addv``: proportional to ADDV 60 d at entry, capped at 10 % per position with iterative
  redistribution (with fewer than 10 positions the cap is infeasible -> equal weights).
Round-trip cost c (bps): c/2 is charged on the entry day and c/2 on the exit day of each
position (both on a 1-day holding). Daily rebalancing costs are not charged.

Regressions of R_p - RF on CAPM, FF5 and FF5 + Mom + ST_Rev with Newey-West HAC errors.
Days without positions are omitted.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import polars as pl
import statsmodels.api as sm

from insider_intel.quant import inference as inf

ADDV_CAP = 0.10
NW_LAGS = 5
COSTS_BPS = (0.0, 20.0, 50.0, 100.0)
MODELS: dict[str, list[str]] = {
    "capm": ["mkt_rf"],
    "ff5": ["mkt_rf", "smb", "hml", "rmw", "cma"],
    "ff5_mom_strev": ["mkt_rf", "smb", "hml", "rmw", "cma", "mom", "st_rev"],
}
PRIMARY_MODEL = "ff5_mom_strev"


@dataclass
class Position:
    event_id: str
    addv: float
    rets: list[tuple[date, float]]  # daily gross returns while alive


def capped_weights(values: Sequence[float], cap: float = ADDV_CAP) -> list[float]:
    n = len(values)
    if n == 0:
        return []
    if n * cap < 1 - 1e-12:
        return [1.0 / n] * n
    v = np.asarray([max(x, 0.0) for x in values], dtype=float)
    if v.sum() <= 0:
        return [1.0 / n] * n
    w = v / v.sum()
    capped = np.zeros(n, dtype=bool)
    for _ in range(n):
        over = (w > cap + 1e-12) & ~capped
        if not over.any():
            break
        capped |= over
        w[capped] = cap
        free = ~capped
        rest = 1.0 - cap * capped.sum()
        base = v[free].sum()
        w[free] = v[free] / base * rest if base > 0 else rest / free.sum()
    return w.tolist()


def net_position_returns(p: Position, cost_bps: float) -> list[tuple[date, float]]:
    if not p.rets:
        return []
    half = cost_bps / 1e4 / 2
    out = [list(x) for x in p.rets]
    out[0][1] -= half
    out[-1][1] -= half
    return [(d, r) for d, r in out]


def build_portfolio(positions: Sequence[Position], weighting: str, cost_bps: float = 0.0,
                    cap: float = ADDV_CAP) -> pl.DataFrame:
    """Daily portfolio: date, ret, n_pos (net of the given round-trip cost)."""
    by_day: dict[date, list[tuple[float, float]]] = defaultdict(list)
    for p in positions:
        for d, r in net_position_returns(p, cost_bps):
            by_day[d].append((p.addv, r))
    rows = []
    for d in sorted(by_day):
        items = by_day[d]
        if weighting == "ew":
            w = [1.0 / len(items)] * len(items)
        elif weighting == "addv":
            w = capped_weights([a for a, _ in items], cap)
        else:
            raise ValueError(weighting)
        rows.append({"date": d, "ret": float(sum(wi * r for wi, (_, r) in
                                                 zip(w, items, strict=True))),
                     "n_pos": len(items)})
    return pl.DataFrame(rows, schema={"date": pl.Date, "ret": pl.Float64, "n_pos": pl.Int32})


def nw_rule_lags(t: int) -> int:
    return math.floor(4 * (t / 100) ** (2 / 9))


def regress(port: pl.DataFrame, ff: pl.DataFrame, model: str, maxlags: int = NW_LAGS
            ) -> dict[str, Any]:
    cols = MODELS[model]
    d = port.join(ff.select("date", "rf", *set(MODELS[PRIMARY_MODEL])), on="date",
                  how="inner").drop_nulls()
    y = (d["ret"] - d["rf"]).to_numpy()
    X = sm.add_constant(d.select(cols).to_numpy(), has_constant="add")
    fit = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": maxlags})
    out: dict[str, Any] = {
        "model": model, "n_days": len(y), "alpha_daily": float(fit.params[0]),
        "alpha_annual": float(fit.params[0] * 252), "t_alpha": float(fit.tvalues[0]),
        "p_alpha": float(fit.pvalues[0]), "r2": float(fit.rsquared),
        "nw_lags": maxlags, "nw_rule_lags": nw_rule_lags(len(y)),
    }
    for i, c in enumerate(cols, start=1):
        out[f"beta_{c}"] = float(fit.params[i])
        out[f"t_{c}"] = float(fit.tvalues[i])
    return out


def portfolio_stats(port: pl.DataFrame, ff: pl.DataFrame) -> dict[str, Any]:
    d = port.join(ff.select("date", "rf"), on="date", how="inner")
    ex = (d["ret"] - d["rf"]).to_numpy()
    r = d["ret"].to_numpy()
    sr = inf.sharpe(ex)
    return {
        "n_days": len(r), "days_ge1": int((port["n_pos"] >= 1).sum()),
        "days_ge5": int((port["n_pos"] >= 5).sum()),
        "mean_positions": float(port["n_pos"].mean()) if port.height else float("nan"),
        "mean_daily_ret": float(r.mean()) if len(r) else float("nan"),
        "ann_ret_arith": float(r.mean() * 252) if len(r) else float("nan"),
        "cum_ret": float(np.prod(1 + r) - 1) if len(r) else float("nan"),
        "sharpe_daily": sr, "sharpe_annual": sr * math.sqrt(252) if not math.isnan(sr)
        else float("nan"),
    }


def excess_series(port: pl.DataFrame, ff: pl.DataFrame) -> np.ndarray:
    d = port.join(ff.select("date", "rf"), on="date", how="inner")
    return (d["ret"] - d["rf"]).to_numpy()
