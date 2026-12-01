"""Anti ticker-reuse validation: Form 4 prices vs. reconstructed nominal market prices (offline).

Usage:
    python -m insider_intel.market.validate_prices --quarters 2019q1 ... 2022q4

Protocol §6.1, 100 % offline (socket guard): reads the cached Yahoo series of
``data/raw/prices/`` and the Level-5 purchases of the in-sample lakehouse. No return is computed.

Nominal price reconstruction. Yahoo OHLC with ``auto_adjust=False`` are adjusted for EVERY split
up to the download date (dividends are not adjusted). For day d:

    cum_split_after(d) = product of split ratios with ex-date strictly after d
    nominal_x(d)       = x(d) * cum_split_after(d),   x in {low, high, close}

Verified on real data: AAPL 4:1 on 2020-08-31 -> Yahoo close 2020-08-28 = 124.81,
124.81 * 4 = 499.23 = the as-traded close. A 1:10 reverse split has ratio 0.1, so earlier
prices are multiplied by 0.1. Split ratios come from the FULL split history of the ticker
(``splits_all`` in the status file), so splits after the 2023-06-30 window are undone too
(e.g. FLG 1:3 on 2024-07-12).

Matching: the transaction date itself if it is a trading day of the series, else the closest
trading day within +/- 1 business day (Mon-Fri distance; ties -> the earlier day).

Only common-equity purchases (``is_common_equity_title``, Amendment 03a) enter the statistics;
the other rows are kept in the transaction table, flagged, never deleted.

Status per issuer (exactly one, evaluated in this order; Amendment 03a):
  no_price_data_delisted   no usable series and is_terminal_delisted (or no current exchange +
                           Form 25/15)
  no_price_data_other      no usable series otherwise (empty, error or not attempted)
  ticker_reuse_suspected   post_delisting_activity_flag (terminally delisted, quotes or splits
                           after terminal_event_date + 30 days) AND, Amendment 03b, at least one
                           of: (a) a split after that cutoff, (b) prices do not match
                           (pct_in_range < 0.80 or median_rel_error > 0.10), (c) no matched
                           date. Otherwise the flag stays informative (OTC continuation such
                           as LMPX keeps its regular status).
  missing_dates_partial    series matches none of the common-equity L5 dates, or it would be
                           verified_match with pct_tx_dates_covered < 0.50
  verified_match           (pct_in_range >= 0.80 or median_rel_error <= 0.10) and coverage >= 0.50
  ticker_reuse_suspected   median_rel_error > 0.35 and pct_in_range < 0.40
  split_or_minor_mismatch  every other case with matched dates

Per transaction, ``off_market_price_flag`` = the Form 4 price is outside
[0.85 * nominal_low, 1.15 * nominal_high] of the matched day (IPO / offering prices without a
footnote). It is a flag for the pre-registered exclusion of 03a, not used in the statuses.
"""

from __future__ import annotations

import argparse
import logging
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.lakehouse.audit_pilot import connect
from insider_intel.lakehouse.ingest import LAKEHOUSE_ROOT, HoldoutError, check_quarters
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.market.edgar_master import DEFAULT_OUT as MASTER_PATH
from insider_intel.market.ff_factors import MARKET_DIR
from insider_intel.market.prices import PRICES_DIR, price_path, read_status
from insider_intel.market.security_class import is_common_equity_title

log = logging.getLogger("insider_intel.validate_prices")

SUMMARY_PATH = MARKET_DIR / "price_validation_summary.parquet"
TX_PATH = MARKET_DIR / "price_validation_tx.parquet"
RANGE_TOL = 0.10  # in_nominal_range: low * 0.90 <= p <= high * 1.10
OFF_MARKET_TOL = 0.15  # off_market_price_flag: outside [0.85 * low, 1.15 * high] (03a)
VERIFIED_PCT, VERIFIED_ERR = 0.80, 0.10
MINOR_PCT_LO, REUSE_ERR = 0.40, 0.35
MIN_DATE_COVERAGE = 0.50  # 03a: verified_match needs >= 50 % of common L5 dates matched
POST_DELISTING_GRACE_DAYS = 30  # 03a: quotes/splits after terminal_event_date + 30 d = reuse
STATUSES = ("verified_match", "split_or_minor_mismatch", "ticker_reuse_suspected",
            "missing_dates_partial", "no_price_data_delisted", "no_price_data_other")


# ----------------------------------------------------------------------------
# Pure helpers
# ----------------------------------------------------------------------------


def cum_split_after(days: Sequence[date], splits: Iterable[tuple[date, float]]) -> list[float]:
    """For each day: product of split ratios (> 0) with ex-date strictly after that day."""
    sp = sorted((d, r) for d, r in splits if r and r > 0)
    out, j, acc = [0.0] * len(days), len(sp), 1.0
    order = sorted(range(len(days)), key=lambda i: days[i], reverse=True)
    for i in order:  # walk days from the latest; absorb splits strictly after each day
        while j > 0 and sp[j - 1][0] > days[i]:
            j -= 1
            acc *= sp[j][1]
        out[i] = acc
    return out


def reconstruct_nominal(prices: pl.DataFrame, splits: Iterable[tuple[date, float]]
                        ) -> pl.DataFrame:
    """Add cum_split_after and nominal_low / nominal_high / nominal_close."""
    f = cum_split_after(prices["date"].to_list(), splits)
    return prices.with_columns(pl.Series("cum_split_after", f, dtype=pl.Float64)).with_columns(
        (pl.col(c) * pl.col("cum_split_after")).alias(f"nominal_{c}")
        for c in ("low", "high", "close"))


def business_days_apart(a: date, b: date) -> int:
    """Mon-Fri days in (min, max]; 0 for the same day."""
    lo, hi = min(a, b), max(a, b)
    return sum((lo + timedelta(days=k)).weekday() < 5 for k in range(1, (hi - lo).days + 1))


def match_trading_day(d: date, trading_days: set[date]) -> date | None:
    if d in trading_days:
        return d
    for k in range(1, 5):  # closest calendar distance first; earlier day first on ties
        for c in (d - timedelta(days=k), d + timedelta(days=k)):
            if c in trading_days and business_days_apart(c, d) <= 1:
                return c
    return None


def post_delisting_activity(terminal_event_date: date | None, is_terminal: bool | None,
                            price_dates: Iterable[date], split_dates: Iterable[date]) -> bool:
    """True when a terminally delisted issuer's ticker still quotes or splits more than 30 days
    after its terminal event: the symbol now belongs to someone else (03a)."""
    if not is_terminal or terminal_event_date is None:
        return False
    cutoff = terminal_event_date + timedelta(days=POST_DELISTING_GRACE_DAYS)
    return any(d > cutoff for d in price_dates) or any(d > cutoff for d in split_dates)


@dataclass
class IssuerCheck:
    n_tx_total: int  # all L5 purchases of the issuer (any security class)
    n_tx_checked: int  # common-equity purchases matched to a market day
    pct_in_range: float | None
    median_rel_error: float | None
    n_tx_common: int | None = None  # common-equity purchases (None = all are common)

    @property
    def coverage(self) -> float | None:
        base = self.n_tx_total if self.n_tx_common is None else self.n_tx_common
        return (self.n_tx_checked / base) if base else None


def post_delisting_split(terminal_event_date: date | None, is_terminal: bool | None,
                         split_dates: Iterable[date]) -> bool:
    """03b condition (a): a split strictly after terminal_event_date + 30 days."""
    if not is_terminal or terminal_event_date is None:
        return False
    cutoff = terminal_event_date + timedelta(days=POST_DELISTING_GRACE_DAYS)
    return any(d > cutoff for d in split_dates)


def post_delisting_blocks(check: IssuerCheck | None, post_split: bool) -> bool:
    """03b: post-delisting activity means reuse only with (a) a later split, (b) prices that do
    not match, or (c) no matched date."""
    if post_split or check is None or check.n_tx_checked == 0:
        return True
    pct, err = check.pct_in_range or 0.0, check.median_rel_error
    return pct < VERIFIED_PCT or err is None or err > VERIFIED_ERR


def classify(has_series: bool, check: IssuerCheck | None, delisted: bool,
             post_delisting: bool = False, post_split: bool = False) -> str:
    if not has_series:
        return "no_price_data_delisted" if delisted else "no_price_data_other"
    if post_delisting and post_delisting_blocks(check, post_split):
        return "ticker_reuse_suspected"
    if check is None or check.n_tx_checked == 0:
        return "missing_dates_partial"
    pct, err = check.pct_in_range or 0.0, check.median_rel_error
    if pct >= VERIFIED_PCT or (err is not None and err <= VERIFIED_ERR):
        cov = check.coverage
        if cov is not None and cov < MIN_DATE_COVERAGE:
            return "missing_dates_partial"
        return "verified_match"
    if err is not None and err > REUSE_ERR and pct < MINOR_PCT_LO:
        return "ticker_reuse_suspected"
    return "split_or_minor_mismatch"


def check_transactions(nominal: pl.DataFrame, txs: Sequence[tuple[Any, ...]]
                       ) -> tuple[IssuerCheck, list[dict[str, Any]]]:
    """txs = (transaction_date, price_per_share, accession_number, line_number[, security_title]).

    Without a title the row is treated as common equity. Only common-equity rows enter the
    statistics; every row gets the flags.
    """
    by_day = {r["date"]: r for r in nominal.iter_rows(named=True)}
    days = set(by_day)
    rows, in_range, errs = [], [], []
    n_common = 0
    for d, p, acc, line, *rest in txs:
        title = rest[0] if rest else None
        common = is_common_equity_title(title) if rest else True
        n_common += common
        m = match_trading_day(d, days)
        rec: dict[str, Any] = {"transaction_date": d, "price_per_share": p,
                               "accession_number": acc, "line_number": line, "market_date": m,
                               "security_title": title, "is_common_equity_title": common}
        if m is not None:
            r = by_day[m]
            lo, hi, cl = r["nominal_low"], r["nominal_high"], r["nominal_close"]
            if cl is not None and cl > 0 and lo is not None and hi is not None:
                ok = lo * (1 - RANGE_TOL) <= p <= hi * (1 + RANGE_TOL)
                e = abs(p - cl) / cl
                rec.update(nominal_low=lo, nominal_high=hi, nominal_close=cl,
                           cum_split_after=r["cum_split_after"], in_nominal_range=ok,
                           rel_error_close=e,
                           off_market_price_flag=not (lo * (1 - OFF_MARKET_TOL) <= p
                                                      <= hi * (1 + OFF_MARKET_TOL)))
                if common:
                    in_range.append(ok)
                    errs.append(e)
            else:
                rec["market_date"] = None
        rows.append(rec)
    n = len(errs)
    return IssuerCheck(len(txs), n, (sum(in_range) / n) if n else None,
                       statistics.median(errs) if n else None, n_common), rows


# ----------------------------------------------------------------------------
# Run
# ----------------------------------------------------------------------------


TX_SCHEMA = {"issuer_cik": pl.Utf8, "ticker_used": pl.Utf8, "transaction_date": pl.Date,
             "price_per_share": pl.Float64, "accession_number": pl.Utf8, "line_number": pl.Int32,
             "security_title": pl.Utf8, "is_common_equity_title": pl.Boolean,
             "market_date": pl.Date, "nominal_low": pl.Float64, "nominal_high": pl.Float64,
             "nominal_close": pl.Float64, "cum_split_after": pl.Float64,
             "in_nominal_range": pl.Boolean, "rel_error_close": pl.Float64,
             "off_market_price_flag": pl.Boolean}
SUMMARY_SCHEMA = {
    "issuer_cik": pl.Utf8, "validation_status": pl.Utf8, "fetch_status": pl.Utf8,
    "ticker_used": pl.Utf8, "tickers_tried": pl.List(pl.Utf8), "price_rows": pl.Int32,
    "price_min_date": pl.Date, "price_max_date": pl.Date, "n_splits_all": pl.Int32,
    "n_tx_total": pl.Int32, "n_tx_non_common": pl.Int32, "n_tx_checked": pl.Int32,
    "pct_tx_dates_covered": pl.Float64, "pct_in_range": pl.Float64,
    "median_rel_error": pl.Float64, "n_off_market": pl.Int32,
    "post_delisting_activity_flag": pl.Boolean, "is_terminal_delisted": pl.Boolean,
    "terminal_event_date": pl.Date,
    "has_l5_cluster_3plus": pl.Boolean, "has_l5_cluster_2plus": pl.Boolean,
    "edgar_name": pl.Utf8, "lookup_tickers": pl.List(pl.Utf8),
}


def load_l5_transactions(root: Path, quarters: Sequence[str]
                         ) -> dict[str, list[tuple[date, float, str, int, str | None]]]:
    con = connect(root, quarters)
    out: dict[str, list[tuple[date, float, str, int, str | None]]] = defaultdict(list)
    for cik, d, p, acc, line, title in con.execute(
            "select issuer_cik, transaction_date, price_per_share, accession_number, line_number, "
            "security_title from pl where L5 and price_per_share > 0 "
            "and transaction_date is not null "
            "order by issuer_cik, transaction_date, accession_number, line_number").fetchall():
        out[cik].append((d, float(p), acc, int(line), title))
    return out


def validate_issuer(cik: str, mrow: dict[str, Any], txs: Sequence[tuple[Any, ...]],
                    prices_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    st = read_status(cik, prices_root) or {}
    delisted = bool(mrow.get("is_terminal_delisted")) or (
        not (mrow.get("edgar_exchanges") or [])
        and bool(mrow.get("has_form_25") or mrow.get("has_form_15")))
    pp = price_path(cik, prices_root)
    has_series = st.get("status") == "ok" and pp.is_file()
    check, tx_rows, prices = None, [], None
    splits = [(date.fromisoformat(d), float(r)) for d, r in st.get("splits_all") or []]
    post_delisting = post_split = False
    if has_series:
        prices = reconstruct_nominal(pl.read_parquet(pp).sort("date"), splits)
        check, tx_rows = check_transactions(prices, txs)
        ted, term = mrow.get("terminal_event_date"), mrow.get("is_terminal_delisted")
        post_delisting = post_delisting_activity(ted, term, prices["date"].to_list(),
                                                 [d for d, _ in splits])
        post_split = post_delisting_split(ted, term, [d for d, _ in splits])
    status = classify(has_series, check, delisted, post_delisting, post_split)
    summary = {
        "issuer_cik": cik, "validation_status": status,
        "fetch_status": st.get("status", "not_attempted"), "ticker_used": st.get("ticker_used"),
        "tickers_tried": st.get("tickers_tried") or [],
        "price_rows": prices.height if prices is not None else 0,
        "price_min_date": prices["date"].min() if prices is not None else None,
        "price_max_date": prices["date"].max() if prices is not None else None,
        "n_splits_all": len(splits), "n_tx_total": len(txs),
        "n_tx_non_common": sum(not r["is_common_equity_title"] for r in tx_rows),
        "n_tx_checked": check.n_tx_checked if check else 0,
        "pct_tx_dates_covered": check.coverage if check else None,
        "pct_in_range": check.pct_in_range if check else None,
        "median_rel_error": check.median_rel_error if check else None,
        "n_off_market": sum(bool(r.get("off_market_price_flag")) for r in tx_rows),
        "post_delisting_activity_flag": post_delisting,
        "is_terminal_delisted": mrow.get("is_terminal_delisted"),
        "terminal_event_date": mrow.get("terminal_event_date"),
        "has_l5_cluster_3plus": mrow.get("has_l5_cluster_3plus"),
        "has_l5_cluster_2plus": mrow.get("has_l5_cluster_2plus"),
        "edgar_name": mrow.get("edgar_name") or mrow.get("form4_name"),
        "lookup_tickers": mrow.get("lookup_tickers") or [],
    }
    for r in tx_rows:
        r.update(issuer_cik=cik, ticker_used=st.get("ticker_used"))
    return summary, tx_rows


def run(quarters: Sequence[str], *, root: Path = LAKEHOUSE_ROOT, master_path: Path = MASTER_PATH,
        prices_root: Path = PRICES_DIR, out: Path = SUMMARY_PATH, tx_out: Path = TX_PATH
        ) -> pl.DataFrame:
    qs = check_quarters(quarters, allow_holdout_structure_only=False)
    with no_network_guard() as guard:
        master = {r["issuer_cik"]: r for r in pl.read_parquet(master_path).iter_rows(named=True)}
        txs = load_l5_transactions(root, qs)
        ciks = sorted(p.stem for p in (prices_root / "_status").glob("*.json"))
        summaries, tx_rows = [], []
        for cik in ciks:
            s, t = validate_issuer(cik, master.get(cik, {}), txs.get(cik, []), prices_root)
            summaries.append(s)
            tx_rows.extend(t)
    if guard["attempts"]:
        raise NetworkAttempted(f"{guard['attempts']} network attempts")
    df = pl.DataFrame(summaries, schema=SUMMARY_SCHEMA)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(out)
    pl.DataFrame([{k: r.get(k) for k in TX_SCHEMA} for r in tx_rows],
                 schema=TX_SCHEMA).write_parquet(tx_out)
    return df


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.market.validate_prices",
                                description="Offline Form 4 vs. market price validation.")
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN")
    p.add_argument("--root", type=Path, default=LAKEHOUSE_ROOT)
    p.add_argument("--master", type=Path, default=MASTER_PATH)
    p.add_argument("--prices-root", type=Path, default=PRICES_DIR)
    p.add_argument("--out", type=Path, default=SUMMARY_PATH)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        df = run(args.quarters, root=args.root, master_path=args.master,
                 prices_root=args.prices_root, out=args.out,
                 tx_out=args.out.with_name("price_validation_tx.parquet"))
    except (HoldoutError, ValueError, FileNotFoundError, NetworkAttempted) as exc:
        log.error("%s", exc)
        return 2
    log.info("written %s: %d issuers %s (network attempts: 0)", args.out, df.height,
             dict(df["validation_status"].value_counts().iter_rows()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
