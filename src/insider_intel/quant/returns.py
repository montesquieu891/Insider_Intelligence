"""Total returns and the exact three-leg decomposition (protocol §2.2 + Amendment 03c.1-03c.2).

Prices: Yahoo ``close`` / ``open`` are split-adjusted; ``adj_close`` is split + dividend
adjusted. Total-return factors:
    adj_factor(t) = adj_close(t) / close(t);  adj_open(t) = open(t) * adj_factor(t)
so ``adj_open(t) / adj_close(t-1)`` includes a dividend going ex on t.

Legs for an event with entry day E (market calendar of ``ff_factors_daily.parquet``),
P = market session before E, d0 = first transaction date (last bar <= d0):
    ret_pre_filing   = adj_close(P) / adj_close(d0) - 1
    ret_open_gap     = adj_open(E) / adj_close(P) - 1
    ret_exec_H       = adj_close(X_H) / adj_open(E) - 1,  X_H = session E + H - 1
and (1 + pre) (1 + gap) (1 + exec_H) = adj_close(X_H) / adj_close(d0) exactly.

Holdout wall (03c.2): no bar dated >= 2023-01-01 is ever loaded. A horizon whose exit falls on
or after the wall is ``censored_holdout``; a series that ends before the exit is
``truncated_before_H`` (possible intra-window delisting).
"""

from __future__ import annotations

import bisect
import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.market.prices import PRICES_DIR, price_path, read_status
from insider_intel.quant.events import MarketCalendar

HOLDOUT_WALL = date(2023, 1, 1)
HORIZONS = (1, 5, 20, 60)
PRIOR_WINDOW = 60


@dataclass
class PriceSeries:
    cik: str
    dates: list[date]
    adj_open: list[float | None]
    adj_close: list[float]

    def __post_init__(self) -> None:
        self._pos = {d: i for i, d in enumerate(self.dates)}

    def at(self, d: date) -> int | None:
        return self._pos.get(d)

    def on_or_before(self, d: date) -> int | None:
        i = bisect.bisect_right(self.dates, d) - 1
        return i if i >= 0 else None

    @property
    def last_date(self) -> date:
        return self.dates[-1]


def adjust_frame(df: pl.DataFrame, cik: str = "") -> tuple[PriceSeries | None,
                                                            list[dict[str, Any]]]:
    """Build the total-return series from a raw Yahoo frame (date, open, close, adj_close).
    Bars on/after the holdout wall are dropped before anything else is read."""
    q: list[dict[str, Any]] = []
    df = df.filter(pl.col("date") < HOLDOUT_WALL).sort("date")
    dates: list[date] = []
    aopen: list[float | None] = []
    aclose: list[float] = []
    for d, o, c, ac in df.select("date", "open", "close", "adj_close").iter_rows():
        if c is None or not c > 0 or (isinstance(c, float) and math.isnan(c)):
            q.append({"issuer_cik": cik, "date": d, "issue": "close_nonpositive_or_null",
                      "value": c})
            continue
        if ac is None or not ac > 0 or (isinstance(ac, float) and math.isnan(ac)):
            q.append({"issuer_cik": cik, "date": d, "issue": "adj_close_nonpositive_or_null",
                      "value": ac})
            continue
        f = ac / c
        if f > 1 + 1e-6:
            q.append({"issuer_cik": cik, "date": d, "issue": "adj_factor_gt_1", "value": f})
        if o is None or not o > 0 or (isinstance(o, float) and math.isnan(o)):
            q.append({"issuer_cik": cik, "date": d, "issue": "open_nonpositive_or_null",
                      "value": o})
            ao = None
        else:
            ao = o * f
        dates.append(d)
        aopen.append(ao)
        aclose.append(ac)
    if not dates:
        return None, q
    return PriceSeries(cik, dates, aopen, aclose), q


def load_series(cik: str, root: Path = PRICES_DIR) -> tuple[PriceSeries | None,
                                                             list[dict[str, Any]]]:
    st = read_status(cik, root) or {}
    pp = price_path(cik, root)
    if st.get("status") != "ok" or not pp.is_file():
        return None, []
    df = pl.read_parquet(pp, columns=["date", "open", "close", "adj_close"])
    return adjust_frame(df, cik)


def market_gross(ff: pl.DataFrame) -> dict[date, float]:
    """1 + mkt_rf + rf per session (< holdout wall)."""
    f = ff.filter((pl.col("date") < HOLDOUT_WALL) & pl.col("mkt_rf").is_not_null())
    return {d: 1.0 + m + r for d, m, r in f.select("date", "mkt_rf", "rf").iter_rows()}


def sessions(cal: MarketCalendar, start: date, end: date) -> list[date]:
    i = bisect.bisect_left(cal.days, start)
    j = bisect.bisect_right(cal.days, end)
    return cal.days[i:j]


def prior_features(s: PriceSeries, entry: date, cal: MarketCalendar) -> dict[str, float | None]:
    """prior_ret_20d, prior_ret_60d, vol_60d from bars strictly before ``entry``."""
    win = cal.window_before(entry, PRIOR_WINDOW + 1)
    bars = [(d, s.adj_close[i]) for d in win if (i := s.at(d)) is not None]
    out: dict[str, float | None] = {"prior_ret_20d": None, "prior_ret_60d": None,
                                    "vol_60d": None}
    if len(win) < PRIOR_WINDOW + 1 or len(bars) < 2:
        return out
    by = dict(bars)
    last = by.get(win[-1])
    if last is not None:
        if (b20 := by.get(win[-21])) is not None:
            out["prior_ret_20d"] = last / b20 - 1
        if (b60 := by.get(win[0])) is not None:
            out["prior_ret_60d"] = last / b60 - 1
    rets = [b / a - 1 for (_, a), (_, b) in itertools.pairwise(bars)]
    if len(rets) >= 20:
        m = sum(rets) / len(rets)
        out["vol_60d"] = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))
    return out


def event_returns(s: PriceSeries | None, entry: date | None, first_tx: date,
                  cal: MarketCalendar, mkt: dict[date, float],
                  horizons: Sequence[int] = HORIZONS) -> dict[str, Any]:
    rec: dict[str, Any] = {"return_status": "ok"}
    for h in horizons:
        rec.update({f"ret_exec_{h}": None, f"mkt_ret_{h}": None, f"bhar_mkt_{h}": None,
                    f"exit_date_{h}": None, f"status_{h}": None, f"stale_exit_{h}": None,
                    f"partial_ret_{h}": None})
    rec.update(ret_pre_filing=None, ret_open_gap=None, stale_prev_close=None,
               prior_ret_20d=None, prior_ret_60d=None, vol_60d=None)
    if s is None:
        rec["return_status"] = "no_price_series"
        return rec
    if entry is None or entry >= HOLDOUT_WALL:
        rec["return_status"] = "no_entry_date_or_holdout"
        return rec
    rec.update(prior_features(s, entry, cal))
    ie = s.at(entry)
    if ie is None:
        rec["return_status"] = "no_entry_bar"
        return rec
    ao = s.adj_open[ie]
    if ao is None:
        rec["return_status"] = "invalid_entry_open"
        return rec
    prev = cal.window_before(entry, 1)
    ip = s.on_or_before(prev[0]) if prev else None
    if ip is None:
        rec["return_status"] = "no_prev_close"
        return rec
    rec["stale_prev_close"] = s.dates[ip] != prev[0]
    i0 = s.on_or_before(first_tx)
    if i0 is not None:
        rec["ret_pre_filing"] = s.adj_close[ip] / s.adj_close[i0] - 1
    rec["ret_open_gap"] = ao / s.adj_close[ip] - 1
    for h in horizons:
        x = cal.offset(entry, h - 1)
        rec[f"exit_date_{h}"] = x
        if x is None or x >= HOLDOUT_WALL:
            rec[f"status_{h}"] = "censored_holdout"
            continue
        if s.last_date < x:
            rec[f"status_{h}"] = "truncated_before_H"
            rec[f"partial_ret_{h}"] = s.adj_close[-1] / ao - 1
            continue
        ix = s.on_or_before(x)
        assert ix is not None and ix >= ie
        ret = s.adj_close[ix] / ao - 1
        g = 1.0
        for d in sessions(cal, entry, x):
            g *= mkt.get(d, 1.0)
        rec[f"status_{h}"] = "ok"
        rec[f"stale_exit_{h}"] = s.dates[ix] != x
        rec[f"ret_exec_{h}"] = ret
        rec[f"mkt_ret_{h}"] = g - 1
        rec[f"bhar_mkt_{h}"] = ret - (g - 1)
    return rec


def position_returns(s: PriceSeries, entry: date, h: int, cal: MarketCalendar
                     ) -> list[tuple[date, float]]:
    """Daily returns of one CTPR position: day 1 open -> close, then close -> close, until the
    close of session entry + h - 1, the last bar of the series or the holdout wall."""
    ie = s.at(entry)
    if ie is None or s.adj_open[ie] is None:
        return []
    x = cal.offset(entry, h - 1) or cal.days[-1]
    end = min(x, s.last_date)
    days = [d for d in sessions(cal, entry, end) if d < HOLDOUT_WALL]
    out: list[tuple[date, float]] = []
    last_close = None
    for d in days:
        i = s.at(d)
        if d == entry:
            ao = s.adj_open[ie]
            assert ao is not None
            r = s.adj_close[ie] / ao - 1
            last_close = s.adj_close[ie]
        elif i is None:
            r = 0.0  # no bar that session: carry the position, the next bar captures it
        else:
            assert last_close is not None
            r = s.adj_close[i] / last_close - 1
            last_close = s.adj_close[i]
        out.append((d, r))
    return out
