"""Cached daily prices from Yahoo Finance (``yfinance``), one immutable file per issuer.

Usage:
    python -m insider_intel.market.prices --scope {clusters3,clusters2,all_l5} \
        [--limit N] [--delay 0.4] [--start 2018-06-01] [--extend-cached] \
        [--retry-errors] [--retry-empty]

For each issuer of the security master (``issuer_security_master.parquet``) the candidates in
``lookup_tickers`` are tried in order until one returns a non-empty daily series for
[--start (default 2018-06-01), 2023-07-01) with ``auto_adjust=False, actions=True``. Outputs:

- ``data/raw/prices/{issuer_cik}.parquet``: date, open, high, low, close, adj_close, volume,
  dividends, stock_splits, ticker. Yahoo OHLC are split-adjusted (not dividend-adjusted).
- ``data/raw/prices/_status/{issuer_cik}.json``: ticker_used, tickers_tried, status
  (ok / empty / error), rows, min_date, max_date, error_msg and ``splits_all`` = the FULL split
  history of ``ticker_used`` (needed because Yahoo adjusts the 2018-2023 window for every split
  up to today, including splits after the window). Only split events are kept from that call.

A status file on disk means "already attempted": Yahoo is not queried again unless
``--retry-errors`` (only ``error``) or ``--retry-empty`` (only ``empty``) is passed. Requests
are sequential with a polite ``--delay`` and a long backoff on Yahoo rate limiting.

Extending the history (``--start`` earlier than a cached series + ``--extend-cached``): an
``ok`` issuer whose ``requested_start`` (or, for older status files, ``window[0]``) is later
than ``--start`` is downloaded again over the WHOLE window [--start, END) with its known
``ticker_used`` only. The window is never stitched from two downloads: Yahoo re-adjusts every
bar for splits and dividends at download time, so two downloads may sit on different bases.
Before overwriting, the previous parquet + status are archived under ``_superseded/`` (the T4b
pilot stays reproducible). ``requested_start`` is recorded, so the run is idempotent and
resumable: an issuer already requested from --start (or earlier) is a cache hit, also when
Yahoo has no bar that early (IPO after --start) or when the extension failed
(``extend_failed_start``; the previous series is then kept untouched).

The window ends 2023-06-30 only to cover forward windows of late-2022 events; no return is
computed here (CLAUDE.md §5, protocol §7).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

import polars as pl

from insider_intel.edgar.client import DEFAULT_CACHE_ROOT
from insider_intel.market.edgar_master import DEFAULT_OUT as MASTER_PATH
from insider_intel.market.edgar_master import md5_key

log = logging.getLogger("insider_intel.prices")

PRICES_DIR = DEFAULT_CACHE_ROOT / "prices"
START, END = "2018-06-01", "2023-07-01"  # END is exclusive in yfinance
SUPERSEDED_DIR = "_superseded"
SCOPES = ("clusters3", "clusters2", "all_l5")
# Renamed issuers whose full history must be found under the CURRENT ticker.
RENAME_CONTROLS = {"0000910073": "NYCB -> FLG", "0001361658": "WYND -> TNL"}
RATE_LIMIT_BACKOFF = (30.0, 90.0, 240.0)
PRICE_SCHEMA = {"date": pl.Date, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64,
                "close": pl.Float64, "adj_close": pl.Float64, "volume": pl.Float64,
                "dividends": pl.Float64, "stock_splits": pl.Float64, "ticker": pl.Utf8}
_YAHOO_COLS = {"Open": "open", "High": "high", "Low": "low", "Close": "close",
               "Adj Close": "adj_close", "Volume": "volume", "Dividends": "dividends",
               "Stock Splits": "stock_splits"}


class RateLimited(RuntimeError):
    """Yahoo answered with a rate-limit signal (HTTP 429 / YFRateLimitError)."""


class EmptySeries(RuntimeError):
    """Yahoo has no data for the symbol / window (delisted, unknown or out of range)."""


class Downloader(Protocol):
    def history(self, symbol: str, start: str, end: str) -> pl.DataFrame: ...
    def splits(self, symbol: str) -> list[tuple[date, float]]: ...


class YFinanceDownloader:
    """Thin adapter over ``yfinance``; converts its errors into EmptySeries / RateLimited."""

    def __init__(self, tz_cache_dir: Path = PRICES_DIR / "_yf_tz_cache") -> None:
        import yfinance as yf

        tz_cache_dir.mkdir(parents=True, exist_ok=True)
        yf.set_tz_cache_location(str(tz_cache_dir))
        yf.config.debug.hide_exceptions = False  # raise instead of printing + empty frame
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        self._yf = yf

    def _call(self, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:  # yfinance raises many unrelated types
            name, msg = type(exc).__name__, str(exc)
            if "RateLimit" in name or "429" in msg or "Too Many Requests" in msg:
                raise RateLimited(f"{name}: {msg}") from exc
            if name in {"YFPricesMissingError", "YFTzMissingError", "YFTickerMissingError"}:
                raise EmptySeries(f"{name}: {msg}") from exc
            raise

    def history(self, symbol: str, start: str, end: str) -> pl.DataFrame:
        df = self._call(lambda: self._yf.Ticker(symbol).history(
            start=start, end=end, interval="1d", auto_adjust=False, actions=True))
        if df is None or len(df) == 0:
            raise EmptySeries("empty frame")
        cols = {"date": [ts.date() for ts in df.index]}
        for src, dst in _YAHOO_COLS.items():
            cols[dst] = (df[src].astype(float).tolist() if src in df.columns
                         else [0.0 if dst in ("dividends", "stock_splits") else None] * len(df))
        cols["ticker"] = [symbol] * len(df)
        return pl.DataFrame(cols, schema=PRICE_SCHEMA)

    def splits(self, symbol: str) -> list[tuple[date, float]]:
        s = self._call(lambda: self._yf.Ticker(symbol).get_splits(period="max"))
        if s is None or len(s) == 0:
            return []
        return [(ts.date(), float(v)) for ts, v in s.items() if float(v) > 0]


# ----------------------------------------------------------------------------
# Selection
# ----------------------------------------------------------------------------


def select_issuers(master: pl.DataFrame, scope: str, limit: int | None,
                   controls: Sequence[str] = tuple(RENAME_CONTROLS)) -> list[str]:
    """Issuers in scope (sorted) or the first N by md5(issuer_cik) + rename controls."""
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    col = {"clusters3": "has_l5_cluster_3plus", "clusters2": "has_l5_cluster_2plus",
           "all_l5": "in_l5_universe"}[scope]
    ciks = sorted(master.filter(pl.col(col).fill_null(False))["issuer_cik"].to_list())
    picked = ciks if not limit else sorted(ciks, key=md5_key)[:limit]
    known = set(master["issuer_cik"].to_list())
    return picked + [c for c in controls if c in known and c not in picked]


# ----------------------------------------------------------------------------
# Cache + fetch
# ----------------------------------------------------------------------------


def price_path(cik: str, root: Path = PRICES_DIR) -> Path:
    return root / f"{cik}.parquet"


def status_path(cik: str, root: Path = PRICES_DIR) -> Path:
    return root / "_status" / f"{cik}.json"


def read_status(cik: str, root: Path = PRICES_DIR) -> dict[str, Any] | None:
    p = status_path(cik, root)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _atomic_write(path: Path, write: Callable[[Path], None]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    write(tmp)
    tmp.replace(path)


@dataclass
class FetchStats:
    requests: int = 0
    cache_hits: int = 0
    rate_limited: int = 0
    extended: int = 0
    extend_failed: int = 0
    by_status: dict[str, int] = field(default_factory=dict)


def requested_start(status: dict[str, Any]) -> str:
    """Start date the cached series was requested from (older status files: ``window[0]``)."""
    return str(status.get("requested_start") or (status.get("window") or [START])[0])


def needs_fetch(prev: dict[str, Any] | None, start: str, *, extend_cached: bool,
                retry_errors: bool, retry_empty: bool) -> str | None:
    """None (cache hit), 'fresh' (try every lookup ticker) or 'extend' (ticker_used only)."""
    if prev is None:
        return "fresh"
    st = prev.get("status")
    if st == "error":
        return "fresh" if retry_errors else None
    if st == "empty":
        return "fresh" if retry_empty else None
    if st == "ok" and extend_cached and prev.get("ticker_used"):
        failed = prev.get("extend_failed_start")
        if requested_start(prev) > start and not (failed and failed <= start):
            return "extend"
    return None


def _archive(cik: str, prev: dict[str, Any], root: Path) -> None:
    """Keep the superseded parquet + status (never delete a cached download)."""
    tag = str(prev.get("fetched_at") or "unknown")[:19].replace(":", "").replace("-", "")
    dst = root / SUPERSEDED_DIR
    dst.mkdir(parents=True, exist_ok=True)
    pp = price_path(cik, root)
    if pp.is_file():
        pp.replace(dst / f"{cik}.{tag}.parquet")
    (dst / f"{cik}.{tag}.json").write_text(json.dumps(prev, indent=1), encoding="utf-8")


def fetch_issuer(cik: str, lookup: Sequence[str], dl: Downloader, *, root: Path = PRICES_DIR,
                 delay: float = 0.4, retry_errors: bool = False, retry_empty: bool = False,
                 extend_cached: bool = False, start: str = START,
                 stats: FetchStats | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    stats = stats or FetchStats()
    prev = read_status(cik, root)
    mode = needs_fetch(prev, start, extend_cached=extend_cached, retry_errors=retry_errors,
                       retry_empty=retry_empty)
    if mode is None:
        stats.cache_hits += 1
        assert prev is not None
        return prev
    if mode == "extend":
        assert prev is not None
        lookup = [prev["ticker_used"]]
    tried: list[str] = []
    status: dict[str, Any] = {"issuer_cik": cik, "ticker_used": None, "tickers_tried": tried,
                              "status": "empty", "rows": 0, "min_date": None, "max_date": None,
                              "error_msg": None, "splits_all": [], "window": [start, END],
                              "requested_start": start,
                              "fetched_at": datetime.now().astimezone().isoformat()}
    errors: list[str] = []

    def polite(fn: Callable[[], Any]) -> Any:
        for attempt in range(len(RATE_LIMIT_BACKOFF) + 1):
            sleep(delay)
            stats.requests += 1
            try:
                return fn()
            except RateLimited:
                stats.rate_limited += 1
                if attempt == len(RATE_LIMIT_BACKOFF):
                    raise
                log.warning("Yahoo rate limit; backing off %.0fs", RATE_LIMIT_BACKOFF[attempt])
                sleep(RATE_LIMIT_BACKOFF[attempt])
        raise AssertionError("unreachable")

    for sym in lookup:
        tried.append(sym)
        try:
            df = polite(lambda s=sym: dl.history(s, start, END))
        except EmptySeries as exc:
            errors.append(f"{sym}: empty ({exc})")
            continue
        except Exception as exc:
            errors.append(f"{sym}: {type(exc).__name__}: {exc}")
            status["status"] = "error"
            continue
        try:
            splits = polite(lambda s=sym: dl.splits(s))
        except Exception as exc:  # prices without the split history cannot be validated
            errors.append(f"{sym}: splits {type(exc).__name__}: {exc}")
            status["status"] = "error"
            continue
        df = df.sort("date").unique("date", keep="first", maintain_order=True)
        if mode == "extend":
            assert prev is not None
            _archive(cik, prev, root)
            status["extended_from"] = requested_start(prev)
            stats.extended += 1
        _atomic_write(price_path(cik, root), lambda p, d=df: d.write_parquet(p))
        status.update(ticker_used=sym, status="ok", rows=df.height,
                      min_date=str(df["date"].min()), max_date=str(df["date"].max()),
                      splits_all=[[str(d), r] for d, r in sorted(splits)])
        break
    if not lookup:
        errors.append("no lookup_tickers candidates")
    # an exception on any candidate (without a later success) leaves status "error": retryable
    status["error_msg"] = " | ".join(errors) or None
    if mode == "extend" and status["status"] != "ok":
        # keep the previous series untouched; remember the failed attempt (idempotent)
        assert prev is not None
        status = {**prev, "extend_failed_start": start,
                  "extend_error_msg": status["error_msg"],
                  "extend_attempted_at": status["fetched_at"]}
        stats.extend_failed += 1
    _atomic_write(status_path(cik, root),
                  lambda p: p.write_text(json.dumps(status, indent=1), encoding="utf-8"))
    stats.by_status[status["status"]] = stats.by_status.get(status["status"], 0) + 1
    return status


def run(ciks: Sequence[str], master: pl.DataFrame, dl: Downloader, *, root: Path = PRICES_DIR,
        delay: float = 0.4, retry_errors: bool = False, retry_empty: bool = False,
        extend_cached: bool = False, start: str = START,
        sleep: Callable[[float], None] = time.sleep) -> FetchStats:
    lookups = dict(master.select("issuer_cik", "lookup_tickers").iter_rows())
    stats = FetchStats()
    for i, cik in enumerate(ciks, 1):
        fetch_issuer(cik, lookups.get(cik) or [], dl, root=root, delay=delay,
                     retry_errors=retry_errors, retry_empty=retry_empty,
                     extend_cached=extend_cached, start=start, stats=stats, sleep=sleep)
        if i % 50 == 0:
            log.info("progress %d/%d: requests %d, cache %d, extended %d, %s", i, len(ciks),
                     stats.requests, stats.cache_hits, stats.extended, stats.by_status)
    return stats


def parse_start(s: str) -> str:
    d = date.fromisoformat(s)
    if not d < date.fromisoformat(END):
        raise argparse.ArgumentTypeError(f"--start must be before {END}")
    return d.isoformat()


def main(argv: Sequence[str] | None = None, dl: Downloader | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.market.prices",
                                description="Cached yfinance daily prices per issuer.")
    p.add_argument("--scope", choices=SCOPES, required=True)
    p.add_argument("--limit", type=int, default=None,
                   help="smoke tests: first N issuers by md5(issuer_cik) + rename controls")
    p.add_argument("--delay", type=float, default=0.4, help="seconds before every request")
    p.add_argument("--retry-errors", action="store_true",
                   help="re-query issuers whose previous attempt ended in status=error")
    p.add_argument("--retry-empty", action="store_true",
                   help="re-query issuers whose previous attempt ended in status=empty")
    p.add_argument("--start", type=parse_start, default=START,
                   help=f"first day requested (default {START}; e.g. 2015-06-01 gives >= 60 "
                        f"sessions before 2016-01-01). Download ceiling stays {END} (exclusive)")
    p.add_argument("--extend-cached", action="store_true",
                   help="re-download (whole window, known ticker) ok issuers cached from a "
                        "later start; the old files are archived under _superseded/")
    p.add_argument("--master", type=Path, default=MASTER_PATH)
    p.add_argument("--root", type=Path, default=PRICES_DIR)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    if args.limit is not None and args.limit < 1:
        log.error("--limit must be >= 1")
        return 2
    if args.delay < 0.2:
        log.error("--delay below 0.2 s is not allowed (Yahoo blocks aggressive clients)")
        return 2
    if not args.master.is_file():
        log.error("security master not found: %s (run edgar_master first)", args.master)
        return 2
    master = pl.read_parquet(args.master)
    ciks = select_issuers(master, args.scope, args.limit)
    log.info("scope %s: %d issuers selected (%s)", args.scope, len(ciks),
             f"md5 first {args.limit} + rename controls" if args.limit else "all")
    t0 = time.monotonic()
    stats = run(ciks, master, dl or YFinanceDownloader(), root=args.root, delay=args.delay,
                retry_errors=args.retry_errors, retry_empty=args.retry_empty,
                extend_cached=args.extend_cached, start=args.start)
    meta = {"scope": args.scope, "limit": args.limit, "selected": len(ciks),
            "start": args.start, "end": END, "extend_cached": args.extend_cached,
            "requests": stats.requests, "cache_hits": stats.cache_hits,
            "extended": stats.extended, "extend_failed": stats.extend_failed,
            "rate_limited": stats.rate_limited, "new_attempts_by_status": stats.by_status,
            "duration_seconds": round(time.monotonic() - t0, 1),
            "run_at": datetime.now().astimezone().isoformat()}
    suffix = "" if args.start == START else f"_from{args.start}"
    _atomic_write(args.root / "_runs" / f"{args.scope}_{args.limit or 'all'}{suffix}.json",
                  lambda q: q.write_text(json.dumps(meta, indent=1), encoding="utf-8"))
    log.info("done: %s", meta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
