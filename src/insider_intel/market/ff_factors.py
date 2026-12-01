"""Daily Kenneth French factors (FF5 + Momentum + Short-Term Reversal) -> one Parquet table.

Usage:
    python -m insider_intel.market.ff_factors [--out data/processed/market/ff_factors_daily.parquet]

The three official daily ZIPs of the Kenneth French Data Library are downloaded ONCE into
``data/raw/french/`` (immutable cache, like every raw source of this project) and parsed from
there. Parsing is strict: if a ZIP does not contain the expected CSV or the header row does
not carry the expected columns, the run stops and reports what was found (never guesses).

Conventions: the library publishes percentages -> stored as decimals (``0.50 -> 0.005``);
sentinel codes ``-99.99`` / ``-999`` -> ``None``. Factors are market-wide series, not insider
events: they may extend past 2023-01-01 without touching the event holdout.
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
import sys
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import polars as pl

from insider_intel.edgar.client import DEFAULT_CACHE_ROOT, PROJECT_ROOT

log = logging.getLogger("insider_intel.ff_factors")

FRENCH_BASE_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FRENCH_CACHE_DIR = DEFAULT_CACHE_ROOT / "french"
MARKET_DIR = PROJECT_ROOT / "data" / "processed" / "market"
DEFAULT_OUT = MARKET_DIR / "ff_factors_daily.parquet"
# Generic client id: the library needs no contact data and none is sent.
USER_AGENT = "insider-intel-research/0.1 (academic factor download)"


@dataclass(frozen=True)
class FrenchFile:
    zip_name: str
    csv_name: str
    columns: tuple[str, ...]  # as published in the header row
    renamed: tuple[str, ...]  # stored column names


FILES = (
    FrenchFile("F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
               "F-F_Research_Data_5_Factors_2x3_daily.CSV",
               ("Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"),
               ("mkt_rf", "smb", "hml", "rmw", "cma", "rf")),
    FrenchFile("F-F_Momentum_Factor_daily_CSV.zip", "F-F_Momentum_Factor_daily.CSV",
               ("Mom",), ("mom",)),
    FrenchFile("F-F_ST_Reversal_Factor_daily_CSV.zip", "F-F_ST_Reversal_Factor_daily.CSV",
               ("ST_Rev",), ("st_rev",)),
)
FACTOR_COLUMNS = tuple(c for f in FILES for c in f.renamed)
SENTINELS = (Decimal("-99.99"), Decimal("-999"))
COVERAGE_START = date(2006, 1, 3)  # first NYSE trading day of 2006
COVERAGE_END_MIN = date(2025, 12, 31)
RF_DAILY_MAX = 0.0005  # 0.05 %/day ~ 13 %/year: anything above is a scale error
RF_YEAR_SUM_MAX = 0.06
TRADING_DAYS_PER_YEAR = (245, 256)
MAX_GAP_DAYS = 5  # longest normal closure (Hurricane Sandy 2012: Fri -> Wed)


class FrenchFormatError(RuntimeError):
    """The published file does not look like the expected Kenneth French daily CSV."""


# ----------------------------------------------------------------------------
# Download (immutable cache)
# ----------------------------------------------------------------------------


def fetch_zip(f: FrenchFile, cache_dir: Path = FRENCH_CACHE_DIR,
              transport: httpx.BaseTransport | None = None) -> Path:
    """Return the cached ZIP, downloading it only if absent. Non-200 -> raise, never cache."""
    path = cache_dir / f.zip_name
    if path.is_file():
        log.info("CACHE HIT   %s", path)
        return path
    url = FRENCH_BASE_URL + f.zip_name
    log.info("NET FETCH   %s", url)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60.0,
                      follow_redirects=True, transport=transport) as client:
        r = client.get(url)
    if r.status_code != 200:
        raise FrenchFormatError(f"{url} -> HTTP {r.status_code}; body starts: "
                                f"{r.content[:200]!r}")
    if not r.content.startswith(b"PK"):
        raise FrenchFormatError(f"{url} is not a ZIP; content-type="
                                f"{r.headers.get('content-type')!r}, starts {r.content[:80]!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    log.info("CACHED      %s (%d bytes)", path, len(r.content))
    return path


# ----------------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------------


def read_csv_from_zip(zip_bytes: bytes, f: FrenchFile) -> str:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = z.namelist()
        match = [n for n in names if n.lower() == f.csv_name.lower()]
        if not match:
            raise FrenchFormatError(f"{f.zip_name}: expected {f.csv_name!r}, found {names}")
        return z.read(match[0]).decode("latin-1")


def _to_decimal_return(raw: str) -> float | None:
    s = raw.strip()
    if not s:
        return None
    try:
        v = Decimal(s)
    except InvalidOperation as exc:
        raise FrenchFormatError(f"non-numeric factor value {raw!r}") from exc
    if v in SENTINELS:
        return None
    return float(v / Decimal(100))


def parse_daily_csv(text: str, f: FrenchFile) -> dict[date, dict[str, float | None]]:
    """Daily block only: header row = first row whose first cell is empty and whose other
    cells are the expected columns; data rows = 8-digit YYYYMMDD dates. Rows after the daily
    block (annual tables, copyright) are ignored; a second header of the same file is not."""
    rows = list(csv.reader(io.StringIO(text)))
    header_idx = None
    for i, row in enumerate(rows):
        cells = [c.strip() for c in row]
        if len(cells) > 1 and cells[0] == "" and any(cells[1:]):
            if tuple(c for c in cells[1:] if c) != f.columns:
                raise FrenchFormatError(f"{f.csv_name}: header {cells[1:]} != {list(f.columns)}")
            header_idx = i
            break
    if header_idx is None:
        raise FrenchFormatError(f"{f.csv_name}: no header row with columns {list(f.columns)}")
    out: dict[date, dict[str, float | None]] = {}
    for row in rows[header_idx + 1:]:
        cells = [c.strip() for c in row]
        if not cells or not cells[0]:
            if out:
                break  # blank line after the daily block
            continue
        key = cells[0]
        if not (len(key) == 8 and key.isdigit()):
            if out:
                break  # annual table / copyright footer
            continue
        d = datetime.strptime(key, "%Y%m%d").date()
        if d in out:
            raise FrenchFormatError(f"{f.csv_name}: duplicate date {d}")
        vals = cells[1:1 + len(f.columns)]
        if len(vals) != len(f.columns):
            raise FrenchFormatError(f"{f.csv_name}: row {key} has {len(vals)} values")
        out[d] = {name: _to_decimal_return(v) for name, v in zip(f.renamed, vals, strict=True)}
    if not out:
        raise FrenchFormatError(f"{f.csv_name}: no daily rows parsed")
    return out


def merge(parsed: Sequence[dict[date, dict[str, float | None]]]) -> pl.DataFrame:
    """Outer join on date; a date missing from one file leaves that file's columns null."""
    dates = sorted(set().union(*(p.keys() for p in parsed)))
    records = []
    for d in dates:
        rec: dict[str, Any] = {"date": d}
        for f, p in zip(FILES, parsed, strict=True):
            vals = p.get(d)
            for c in f.renamed:
                rec[c] = None if vals is None else vals[c]
        records.append(rec)
    schema = {"date": pl.Date, **{c: pl.Float64 for c in FACTOR_COLUMNS}}
    return pl.DataFrame(records, schema=schema)


# ----------------------------------------------------------------------------
# Sanity checks
# ----------------------------------------------------------------------------


def sanity_checks(df: pl.DataFrame) -> tuple[list[str], dict[str, Any]]:
    """Return (failures, stats). Coverage checks apply from COVERAGE_START on."""
    fails: list[str] = []
    dates = df["date"].to_list()
    if any(b <= a for a, b in pairwise(dates)):
        fails.append("dates are not strictly increasing / unique")
    if not dates or dates[0] > COVERAGE_START:
        fails.append(f"coverage starts after {COVERAGE_START}")
    if not dates or dates[-1] < COVERAGE_END_MIN:
        fails.append(f"coverage ends before {COVERAGE_END_MIN} "
                     f"(last {dates[-1] if dates else None})")
    recent = df.filter(pl.col("date") >= COVERAGE_START)
    nulls = {c: int(recent[c].null_count()) for c in FACTOR_COLUMNS}
    if any(nulls.values()):
        fails.append(f"nulls on trading days >= {COVERAGE_START}: "
                     f"{ {k: v for k, v in nulls.items() if v} }")
    rd = recent["date"].to_list()
    gaps = [(a, b) for a, b in pairwise(rd) if (b - a).days > MAX_GAP_DAYS]
    if gaps:
        fails.append(f"gaps > {MAX_GAP_DAYS} calendar days: {gaps[:5]}")
    per_year = (recent.group_by(pl.col("date").dt.year().alias("year"))
                .agg(pl.len().alias("n"), pl.col("rf").sum().alias("rf_sum"))
                .sort("year"))
    last_full_year = dates[-1].year - (0 if dates[-1].month == 12 and dates[-1].day >= 30 else 1)
    lo, hi = TRADING_DAYS_PER_YEAR
    bad_years = [(y, n) for y, n in per_year.select("year", "n").iter_rows()
                 if y <= last_full_year and not lo <= n <= hi]
    if bad_years:
        fails.append(f"years with trading-day count outside [{lo}, {hi}]: {bad_years}")
    rf = recent["rf"].drop_nulls()
    if len(rf) and (rf.min() < 0 or rf.max() > RF_DAILY_MAX):  # type: ignore[operator]
        fails.append(f"daily RF outside [0, {RF_DAILY_MAX}]: min {rf.min()} max {rf.max()}")
    bad_rf_years = [(y, s) for y, s in per_year.select("year", "rf_sum").iter_rows()
                    if s is not None and not 0 <= s <= RF_YEAR_SUM_MAX]
    if bad_rf_years:
        fails.append(f"annual RF sum outside [0, {RF_YEAR_SUM_MAX}]: {bad_rf_years}")
    stats = {
        "rows": df.height, "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None, "rows_since_2006": recent.height,
        "nulls_since_2006": nulls,
        "nulls_all": {c: int(df[c].null_count()) for c in FACTOR_COLUMNS},
        "mean_since_2006": {c: recent[c].mean() for c in FACTOR_COLUMNS},
        "std_since_2006": {c: recent[c].std() for c in FACTOR_COLUMNS},
        "per_year": per_year.rows(),
        "last_full_year": last_full_year,
    }
    return fails, stats


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------


def build(cache_dir: Path = FRENCH_CACHE_DIR, out: Path = DEFAULT_OUT,
          transport: httpx.BaseTransport | None = None) -> tuple[pl.DataFrame, list[str],
                                                                 dict[str, Any]]:
    parsed = []
    for f in FILES:
        z = fetch_zip(f, cache_dir, transport)
        parsed.append(parse_daily_csv(read_csv_from_zip(z.read_bytes(), f), f))
    df = merge(parsed)
    fails, stats = sanity_checks(df)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    df.write_parquet(tmp, compression="zstd", statistics=True)
    tmp.replace(out)
    return df, fails, stats


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.market.ff_factors",
                                description="Download (cached) + parse Kenneth French daily "
                                            "FF5 + Mom + ST_Rev factors.")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--cache-dir", type=Path, default=FRENCH_CACHE_DIR)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        _, fails, stats = build(args.cache_dir, args.out)
    except (FrenchFormatError, httpx.HTTPError, zipfile.BadZipFile) as exc:
        log.error("%s", exc)
        return 2
    log.info("written %s: %d rows, %s .. %s", args.out, stats["rows"], stats["first_date"],
             stats["last_date"])
    for msg in fails:
        log.error("SANITY FAIL: %s", msg)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
