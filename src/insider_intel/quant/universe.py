"""Ex-ante investable universe for each event (protocol §3 + 03a + 03b), evaluated with
information available strictly before ``entry_date``. Offline; no future price is read.

Price window: the 60 market days strictly before ``entry_date`` (market calendar of the
Kenneth French daily file). Yahoo OHLC and volume are BOTH split-adjusted, so
``close * volume`` is invariant to splits and equals the as-traded dollar volume
(nominal_close * nominal_volume); ADDV therefore uses ``close * volume`` directly.

- ``prior_trading_days_60``: sessions of that window with close > 0 and volume > 0.
- ``prior_close_nominal``: as-traded close of the last market day before entry
  (close * cum_split_after).
- ``addv_60d_usd``: (1/60) * sum of close * volume over the window (missing session = 0,
  protocol §3 formula).

Entity regime at entry (point-in-time approximations from ``filings.recent``):
- ``ex_ante_not_fpi``: the last annual report filed before entry is not a 20-F / 20-F/A and
  the issuer's FPI forms (20-F, 6-K) are not active in the previous 12 months (first FPI form
  <= entry and last FPI form >= entry - 365 days).
- ``ex_ante_not_bdc_or_spac``: not SIC 6770; not an active BDC (last N-54A <= entry without a
  later N-54C <= entry); no active fund forms (N-2, N-CSR, ...) in the previous 12 months.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.market.edgar_master import DEFAULT_OUT as MASTER_PATH
from insider_intel.market.prices import PRICES_DIR, price_path, read_status
from insider_intel.market.validate_prices import SUMMARY_PATH, TX_PATH, cum_split_after

PRIOR_DAYS = 60
MIN_PRIOR_DAYS = 60
MIN_PRICE, MIN_PRICE_SENS = 2.0, 5.0
MIN_ADDV = 500_000.0
REGIME_LOOKBACK = timedelta(days=365)
EVENT_LEVEL_STATUSES = ("missing_dates_partial", "split_or_minor_mismatch")


def fpi_at(entry: date, annual: list[dict[str, Any]] | None, first_fpi: date | None,
           last_fpi: date | None) -> bool:
    prior = [a for a in (annual or []) if a["filing_date"] < entry]
    last_annual_is_20f = bool(prior) and max(prior, key=lambda a: a["filing_date"])[
        "form"].startswith("20-F")
    active = (first_fpi is not None and last_fpi is not None and first_fpi < entry
              and last_fpi >= entry - REGIME_LOOKBACK)
    return last_annual_is_20f or active


def bdc_or_fund_at(entry: date, last_n54a: date | None, last_n54c: date | None,
                   first_fund: date | None, last_fund: date | None) -> bool:
    bdc = last_n54a is not None and last_n54a < entry and not (
        last_n54c is not None and last_n54a <= last_n54c < entry)
    fund = (first_fund is not None and last_fund is not None and first_fund < entry
            and last_fund >= entry - REGIME_LOOKBACK)
    return bdc or fund


def price_window_metrics(prices: pl.DataFrame, splits: list[tuple[date, float]],
                         entry: date, window_days: list[date]) -> dict[str, Any]:
    """prices: date, close, volume (Yahoo, split-adjusted) for one issuer."""
    if not window_days:
        return {"prior_trading_days_60": 0, "prior_close_nominal": None, "addv_60d_usd": 0.0}
    w = prices.filter(pl.col("date").is_in(window_days) & (pl.col("close") > 0)
                      & (pl.col("volume") > 0))
    n = w.height
    dollar = float((w["close"] * w["volume"]).sum()) if n else 0.0
    last_day = window_days[-1]
    last = prices.filter((pl.col("date") == last_day) & (pl.col("close") > 0))
    close_nom = None
    if last.height:
        close_nom = float(last["close"][0]) * cum_split_after([last_day], splits)[0]
    return {"prior_trading_days_60": n, "prior_close_nominal": close_nom,
            "addv_60d_usd": dollar / PRIOR_DAYS}


def event_rows_in_range(row_keys: list[str], tx: dict[str, dict[str, Any]]) -> bool:
    """03a.3 event-level validation: every event row matched and within +/-10 %."""
    for k in row_keys:
        r = tx.get(k)
        if r is None or r["market_date"] is None or not r["in_nominal_range"]:
            return False
    return True


def add_universe_flags(events: pl.DataFrame, cal: Any, *, master_path: Path = MASTER_PATH,
                       summary_path: Path = SUMMARY_PATH, tx_path: Path = TX_PATH,
                       prices_root: Path = PRICES_DIR) -> pl.DataFrame:
    master = {r["issuer_cik"]: r for r in pl.read_parquet(master_path).iter_rows(named=True)}
    status = dict(pl.read_parquet(summary_path).select("issuer_cik", "validation_status")
                  .iter_rows())
    txdf = pl.read_parquet(tx_path)
    tx = {f"{r['accession_number']}#{r['line_number']}": r for r in txdf.select(
        "accession_number", "line_number", "market_date", "in_nominal_range").iter_rows(
        named=True)}
    price_cache: dict[str, tuple[pl.DataFrame | None, list[tuple[date, float]]]] = {}

    def prices_of(cik: str) -> tuple[pl.DataFrame | None, list[tuple[date, float]]]:
        if cik not in price_cache:
            st = read_status(cik, prices_root) or {}
            pp = price_path(cik, prices_root)
            df = (pl.read_parquet(pp).select("date", "close", "volume")
                  if st.get("status") == "ok" and pp.is_file() else None)
            sp = [(date.fromisoformat(d), float(r)) for d, r in st.get("splits_all") or []]
            price_cache[cik] = (df, sp)
        return price_cache[cik]

    out = []
    for e in events.iter_rows(named=True):
        cik, entry = e["issuer_cik"], e["entry_date"]
        m = master.get(cik, {})
        st = status.get(cik, "not_validated")
        if st == "verified_match":
            admissible = True
        elif st in EVENT_LEVEL_STATUSES:
            admissible = event_rows_in_range(e["row_keys"], tx)
        else:
            admissible = False
        rec: dict[str, Any] = {"event_id": e["event_id"], "validation_status": st,
                               "price_series_admissible": admissible,
                               "ticker": (read_status(cik, prices_root) or {}).get(
                                   "ticker_used"), "issuer_name": m.get("edgar_name")}
        if entry is None:
            rec.update(ex_ante_not_fpi=None, ex_ante_not_bdc_or_spac=None,
                       prior_trading_days_60=0, prior_close_nominal=None, addv_60d_usd=0.0)
        else:
            rec["ex_ante_not_fpi"] = not fpi_at(entry, m.get("annual_report_forms"),
                                                m.get("first_fpi_form_date"),
                                                m.get("last_fpi_form_date"))
            rec["ex_ante_not_bdc_or_spac"] = not m.get("is_spac_sic") and not bdc_or_fund_at(
                entry, m.get("last_n54a_date"), m.get("last_n54c_date"),
                m.get("first_fund_bdc_form_date"), m.get("last_fund_bdc_form_date"))
            df, sp = prices_of(cik)
            if df is None:
                rec.update(prior_trading_days_60=0, prior_close_nominal=None, addv_60d_usd=0.0)
            else:
                rec.update(price_window_metrics(df, sp, entry,
                                                cal.window_before(entry, PRIOR_DAYS)))
        out.append(rec)
    flags = pl.DataFrame(out, schema={
        "event_id": pl.Utf8, "validation_status": pl.Utf8, "price_series_admissible": pl.Boolean,
        "ticker": pl.Utf8, "issuer_name": pl.Utf8, "ex_ante_not_fpi": pl.Boolean,
        "ex_ante_not_bdc_or_spac": pl.Boolean, "prior_trading_days_60": pl.Int32,
        "prior_close_nominal": pl.Float64, "addv_60d_usd": pl.Float64})
    res = events.join(flags, on="event_id", how="left")
    return res.with_columns(
        (pl.col("prior_trading_days_60") >= MIN_PRIOR_DAYS).alias("has_60d_history"),
        (pl.col("prior_close_nominal").fill_null(0) >= MIN_PRICE).alias("price_ge_2"),
        (pl.col("prior_close_nominal").fill_null(0) >= MIN_PRICE_SENS).alias("price_ge_5"),
        (pl.col("addv_60d_usd") >= MIN_ADDV).alias("addv_ge_500k"),
    ).with_columns(
        (pl.col("ex_ante_not_fpi").fill_null(False)
         & pl.col("ex_ante_not_bdc_or_spac").fill_null(False)
         & pl.col("price_series_admissible") & pl.col("has_60d_history")
         & pl.col("price_ge_2") & pl.col("addv_ge_500k")).alias("is_investable_primary"))
