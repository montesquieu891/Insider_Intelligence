"""Regulatory security master from SEC EDGAR ``submissions`` JSON (no prices).

Usage:
    python -m insider_intel.market.edgar_master --quarters 2019q1 ... 2022q4 \
        [--limit N] [--workers 4] [--rate 6.0]

Universe = every ``issuer_cik`` with >= 1 Level-5 row in the requested (in-sample) lakehouse
quarters, plus the BDC control cases ``0001747777`` (Owl Rock Technology Finance) and
``0001702510`` (TCG BDC II), always included. Under ``--limit N`` the first N issuers by
``md5(issuer_cik)`` are taken (deterministic, unbiased vs. CIK age) plus the two controls.

``https://data.sec.gov/submissions/CIK{cik10}.json`` is fetched through ``SecClient`` (Fair
Access User-Agent, global rate limit <= 8 req/s, immutable cache in
``data/raw/submissions/``), so re-runs are resumable and only fetch what is missing. HTTP / JSON
problems are recorded per issuer in a quality table and never abort the batch.

Caveats written into every row's interpretation (see docs/t3a_security_master_smoke.md):
- ``tickers`` / ``exchanges`` in submissions describe the CURRENT (latest) state, not a
  point-in-time history: they cannot decide the universe at tau = 0 by themselves.
- form-based flags (FPI, fund/BDC, Form 25, Form 15, last 10-K/10-Q) read
  ``filings.recent`` only (the latest ~1000 filings or >= 1 year); older pages listed in
  ``filings.files`` are not fetched (``has_paginated_older_filings`` says when they exist).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from insider_intel.edgar.client import (
    MAX_REQUESTS_PER_SECOND,
    RateLimiter,
    SecClient,
    SecHttpError,
)
from insider_intel.lakehouse.audit_pilot import build_episodes, connect
from insider_intel.lakehouse.ingest import (
    LAKEHOUSE_ROOT,
    HoldoutError,
    check_quarters,
    parse_rate,
)
from insider_intel.lakehouse.tables import partition_path
from insider_intel.market.ff_factors import MARKET_DIR

log = logging.getLogger("insider_intel.edgar_master")

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
CONTROL_CIKS = ("0001747777", "0001702510")  # Owl Rock Tech Finance, TCG BDC II (BDCs)
DEFAULT_OUT = MARKET_DIR / "issuer_security_master.parquet"
DEFAULT_WORKERS = 4
MAX_WORKERS = 8

MAJOR_US_EXCHANGES = frozenset({"NYSE", "NASDAQ", "NYSE AMERICAN", "CBOE BZX", "ARCA"})
FPI_FORMS = frozenset({"20-F", "20-F/A", "6-K"})
FUND_BDC_FORMS = frozenset({"N-54A", "N-54C", "N-2", "N-2/A", "N-CSR", "N-CSRS", "N-PORT",
                            "497"})
FUND_SIC = "6726"
SPAC_SIC = "6770"
FORM_25 = frozenset({"25", "25/A", "25-NSE", "25-NSE/A"})
RE_FORM_15 = re.compile(r"^15-(12G|12B|15D)(/A)?$")
FORMS_10K = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A"})
FORMS_10Q = frozenset({"10-Q", "10-Q/A"})


def cik10(cik: str | int) -> str:
    return str(int(str(cik))).zfill(10)


def md5_key(text: str) -> str:
    """Same value as DuckDB ``md5(issuer_cik)`` (hex of the UTF-8 bytes)."""
    return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def select_ciks(universe: Iterable[str], limit: int | None,
                controls: Sequence[str] = CONTROL_CIKS) -> list[str]:
    """All issuers (sorted) or the first N by md5(issuer_cik); controls always appended."""
    ciks = sorted(set(universe))
    picked = ciks if not limit else sorted(ciks, key=md5_key)[:limit]
    return picked + [c for c in controls if c not in picked]


# ----------------------------------------------------------------------------
# Universe from the lakehouse (offline)
# ----------------------------------------------------------------------------


_RE_EXCHANGE_PREFIX = re.compile(r"^[A-Z ]+:\s*")
_RE_TICKER_PUNCT = re.compile(r"[.\-/\s]")


def ticker_candidates(raw: str | None) -> list[str]:
    """Normalised tickers in a raw issuerTradingSymbol ('NASDAQ: ABC', 'BRK.B', 'ABC, ABCW').

    Upper-case, exchange prefix dropped, split on ',' / ';', and '.', '-', '/', spaces removed
    so that Form 4 'BRK.B' and EDGAR 'BRK-B' compare equal.
    """
    if not raw:
        return []
    out = []
    for part in re.split(r"[,;]", raw.upper()):
        t = _RE_TICKER_PUNCT.sub("", _RE_EXCHANGE_PREFIX.sub("", part.strip()))
        if t and t not in {"NONE", "NA", "N/A"} and t not in out:
            out.append(t)
    return out


@dataclass
class IssuerUniverse:
    issuer_cik: str
    form4_name: str | None = None
    n_l5_rows: int = 0
    has_l5_cluster_3plus: bool = False
    form4_bdc_flag: bool = False
    form4_tickers: list[dict[str, Any]] = field(default_factory=list)  # ticker, first, last
    form4_last_ticker: str | None = None
    in_l5_universe: bool = True


def aggregate_form4_tickers(rows: Iterable[tuple[str, str | None, date | None]]
                            ) -> dict[str, tuple[list[dict[str, Any]], str | None]]:
    """rows = (issuer_cik, raw issuer_trading_symbol, observation date).

    -> issuer -> ([{ticker (raw, stripped), first_seen, last_seen}] sorted by first_seen,
    raw ticker of the latest observation).
    """
    spans: dict[str, dict[str, list[date]]] = defaultdict(dict)
    last: dict[str, tuple[date, str]] = {}
    for cik, raw, d in rows:
        t = (raw or "").strip()
        if not t or d is None:
            continue
        span = spans[cik].setdefault(t, [d, d])
        span[0], span[1] = min(span[0], d), max(span[1], d)
        if cik not in last or (d, t) > last[cik]:
            last[cik] = (d, t)
    out = {}
    for cik, by_t in spans.items():
        lst = sorted(({"ticker": t, "first_seen": a, "last_seen": b}
                      for t, (a, b) in by_t.items()),
                     key=lambda x: (x["first_seen"], x["ticker"]))
        out[cik] = (lst, last[cik][1])
    return out


def load_universe(root: Path, quarters: Sequence[str]) -> dict[str, IssuerUniverse]:
    con = connect(root, quarters)
    uni: dict[str, IssuerUniverse] = {}
    for cik, n, name in con.execute(
            "select issuer_cik, count(*), any_value(issuer_name) from pl where L5 "
            "and issuer_cik is not null group by 1").fetchall():
        uni[cik] = IssuerUniverse(cik, name, n)
    owners_by_acc: dict[str, list[str]] = defaultdict(list)
    for acc, o in con.execute("select accession_number, owner_cik from owners where owner_cik "
                              "is not null order by accession_number, owner_index").fetchall():
        owners_by_acc[acc].append(o)
    purchases = con.execute("select issuer_cik, transaction_date, accession_number from pl "
                            "where L5").fetchall()
    for e in build_episodes(purchases, owners_by_acc):
        if e.economic_units >= 3 and e.issuer_cik in uni:
            uni[e.issuer_cik].has_l5_cluster_3plus = True
    for cik in CONTROL_CIKS:
        if cik not in uni:
            uni[cik] = IssuerUniverse(cik, in_l5_universe=False)
    ciks = sorted(uni)
    tick_rows = con.execute(
        "select issuer_cik, issuer_trading_symbol, coalesce(acceptance_date_et, "
        "filing_reference_date) from filings where issuer_cik in (select unnest(?))",
        [ciks]).fetchall()
    for cik, (lst, last_t) in aggregate_form4_tickers(tick_rows).items():
        uni[cik].form4_tickers, uni[cik].form4_last_ticker = lst, last_t
    for cik, flag, name in con.execute(
            "select issuer_cik, bool_or(coalesce(is_investment_company_or_bdc, false)), "
            "any_value(issuer_name) from filings where issuer_cik in (select unnest(?)) "
            "group by 1", [ciks]).fetchall():
        uni[cik].form4_bdc_flag = bool(flag)
        uni[cik].form4_name = uni[cik].form4_name or name
    return uni


# ----------------------------------------------------------------------------
# submissions JSON -> security master row
# ----------------------------------------------------------------------------


def _d(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def extract_master_row(sub: dict[str, Any], u: IssuerUniverse) -> dict[str, Any]:
    """Pure function: one submissions JSON (+ lakehouse context) -> master row."""
    recent = (sub.get("filings") or {}).get("recent") or {}
    forms = [(f or "").strip().upper() for f in recent.get("form") or []]
    fdates = [_d(x) for x in recent.get("filingDate") or []]
    pairs = [(f, d) for f, d in zip(forms, fdates, strict=False)]
    form_set = {f for f, _ in pairs}

    def dates_of(pred: Any) -> list[date]:
        return sorted(d for f, d in pairs if d is not None and pred(f))

    f25 = dates_of(lambda f: f in FORM_25)
    f15 = dates_of(lambda f: bool(RE_FORM_15.match(f)))
    k10 = dates_of(lambda f: f in FORMS_10K)
    q10 = dates_of(lambda f: f in FORMS_10Q)
    all_d = [d for _, d in pairs if d is not None]

    tickers = [t for t in (sub.get("tickers") or []) if t]
    exchanges = [x for x in (sub.get("exchanges") or []) if x]
    sic = (str(sub.get("sic")) if sub.get("sic") not in (None, "") else None)
    fund_evidence = []
    if sic == FUND_SIC:
        fund_evidence.append(f"sic={FUND_SIC}")
    fund_evidence += sorted(form_set & FUND_BDC_FORMS)
    if u.form4_bdc_flag:
        fund_evidence.append("form4_sec_file_number_811/814")
    edgar_norm = {c for t in tickers for c in ticker_candidates(t)}
    last_cands = ticker_candidates(u.form4_last_ticker)
    mismatch = None if not last_cands else not any(c in edgar_norm for c in last_cands)
    return {
        "issuer_cik": u.issuer_cik,
        "edgar_name": sub.get("name"),
        "form4_name": u.form4_name,
        "entity_type": sub.get("entityType"),
        "sic": sic,
        "sic_description": sub.get("sicDescription"),
        "category": sub.get("category"),
        "state_of_incorporation": sub.get("stateOfIncorporation") or None,
        "fiscal_year_end": sub.get("fiscalYearEnd") or None,
        "edgar_tickers": tickers,
        "edgar_exchanges": exchanges,
        "former_names_count": len(sub.get("formerNames") or []),
        "is_major_us_exchange_current": any(x.strip().upper() in MAJOR_US_EXCHANGES
                                            for x in exchanges),
        "is_spac_sic": sic == SPAC_SIC,
        "is_fpi": bool(form_set & FPI_FORMS),
        "is_fund_or_bdc_edgar": bool(fund_evidence),
        "fund_bdc_evidence": fund_evidence,
        "recent_oldest_filing_date": min(all_d) if all_d else None,
        "recent_filings_count": len(pairs),
        "has_paginated_older_filings": len((sub.get("filings") or {}).get("files") or []) > 0,
        "has_form_25": bool(f25),
        "first_form_25_date": f25[0] if f25 else None,
        "last_form_25_date": f25[-1] if f25 else None,
        "has_form_15": bool(f15),
        "first_form_15_date": f15[0] if f15 else None,
        "last_10k_date": k10[-1] if k10 else None,
        "last_10q_date": q10[-1] if q10 else None,
        "last_any_filing_date": max(all_d) if all_d else None,
        "form4_tickers": u.form4_tickers,
        "form4_last_ticker": u.form4_last_ticker,
        "ticker_mismatch_flag": mismatch,
        "has_l5_cluster_3plus": u.has_l5_cluster_3plus,
        "n_l5_rows": u.n_l5_rows,
        "in_l5_universe": u.in_l5_universe,
        "form4_bdc_flag": u.form4_bdc_flag,
    }


_TICKER_SPAN = pl.Struct({"ticker": pl.Utf8, "first_seen": pl.Date, "last_seen": pl.Date})
S, B, D, LS = pl.Utf8, pl.Boolean, pl.Date, pl.List(pl.Utf8)
MASTER_SCHEMA: dict[str, pl.DataType] = {
    "issuer_cik": S, "fetch_status": S, "edgar_name": S, "form4_name": S, "entity_type": S,
    "sic": S, "sic_description": S, "category": S, "state_of_incorporation": S,
    "fiscal_year_end": S, "edgar_tickers": LS, "edgar_exchanges": LS,
    "former_names_count": pl.Int32, "is_major_us_exchange_current": B, "is_spac_sic": B,
    "is_fpi": B, "is_fund_or_bdc_edgar": B, "fund_bdc_evidence": LS,
    "recent_oldest_filing_date": D, "recent_filings_count": pl.Int32,
    "has_paginated_older_filings": B, "has_form_25": B, "first_form_25_date": D,
    "last_form_25_date": D, "has_form_15": B, "first_form_15_date": D, "last_10k_date": D,
    "last_10q_date": D, "last_any_filing_date": D, "form4_tickers": pl.List(_TICKER_SPAN),
    "form4_last_ticker": S, "ticker_mismatch_flag": B, "has_l5_cluster_3plus": B,
    "n_l5_rows": pl.Int32, "in_l5_universe": B, "form4_bdc_flag": B,
}
QUALITY_SCHEMA = {"issuer_cik": S, "code": S, "message": S}


def failed_row(u: IssuerUniverse, status: str) -> dict[str, Any]:
    """Row for an issuer whose submissions could not be read: EDGAR fields stay null."""
    return {"issuer_cik": u.issuer_cik, "fetch_status": status, "form4_name": u.form4_name,
            "form4_tickers": u.form4_tickers, "form4_last_ticker": u.form4_last_ticker,
            "has_l5_cluster_3plus": u.has_l5_cluster_3plus, "n_l5_rows": u.n_l5_rows,
            "in_l5_universe": u.in_l5_universe, "form4_bdc_flag": u.form4_bdc_flag}


# ----------------------------------------------------------------------------
# Batch
# ----------------------------------------------------------------------------


def submissions_relpath(cik: str) -> str:
    return f"submissions/CIK{cik10(cik)}.json"


def process_one(client: SecClient, u: IssuerUniverse
                ) -> tuple[dict[str, Any], list[dict[str, str]]]:
    url = SUBMISSIONS_URL.format(cik=cik10(u.issuer_cik))
    try:
        path = client.fetch(url, submissions_relpath(u.issuer_cik))
    except SecHttpError as exc:
        code = f"http_{exc.status_code}" if exc.status_code else "transport_error"
        return failed_row(u, code), [{"issuer_cik": u.issuer_cik, "code": code,
                                      "message": str(exc)}]
    try:
        sub = json.loads(path.read_bytes())
        if not isinstance(sub, dict):
            raise ValueError(f"top-level JSON is {type(sub).__name__}, not an object")
    except (ValueError, UnicodeDecodeError) as exc:
        return failed_row(u, "json_error"), [{"issuer_cik": u.issuer_cik, "code": "json_error",
                                              "message": f"{path}: {exc}"}]
    events = []
    if sub.get("cik") is not None and cik10(sub["cik"]) != cik10(u.issuer_cik):
        events.append({"issuer_cik": u.issuer_cik, "code": "cik_mismatch",
                       "message": f"submissions cik={sub.get('cik')}"})
    try:
        row = extract_master_row(sub, u)
    except (TypeError, AttributeError, KeyError) as exc:
        return failed_row(u, "json_unexpected_shape"), [
            *events, {"issuer_cik": u.issuer_cik, "code": "json_unexpected_shape",
                      "message": repr(exc)}]
    row["fetch_status"] = "ok"
    return row, events


def run_batch(client: SecClient, issuers: Sequence[IssuerUniverse], workers: int
              ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    rows: list[dict[str, Any]] = []
    events: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (row, ev) in enumerate(pool.map(lambda u: process_one(client, u), issuers), 1):
            rows.append(row)
            events.extend(ev)
            if i % 250 == 0:
                log.info("progress %d/%d (net %d, cache %d)", i, len(issuers),
                         client.network_requests, client.cache_hits)
    return rows, events


def write_outputs(rows: list[dict[str, Any]], events: list[dict[str, str]], out: Path,
                  meta: dict[str, Any]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    df = pl.DataFrame([{k: r.get(k) for k in MASTER_SCHEMA} for r in rows],
                      schema=MASTER_SCHEMA).sort("issuer_cik")
    for path, frame in ((out, df), (out.with_name(out.stem + "_quality.parquet"),
                                    pl.DataFrame(events, schema=QUALITY_SCHEMA))):
        tmp = path.with_name(path.name + ".tmp")
        frame.write_parquet(tmp, compression="zstd", statistics=True)
        tmp.replace(path)
    out.with_name(out.stem + "_run.json").write_text(
        json.dumps(meta, indent=1, default=str), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.market.edgar_master",
                                description="EDGAR submissions -> issuer security master "
                                            "(no prices).")
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN")
    p.add_argument("--limit", type=int, default=None,
                   help="smoke tests: first N issuers by md5(issuer_cik) + BDC controls")
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                   help=f"threads sharing ONE global rate limiter (1-{MAX_WORKERS})")
    p.add_argument("--rate", type=parse_rate, default=6.0, metavar="REQ_PER_S",
                   help=f"global req/s (hard maximum {MAX_REQUESTS_PER_SECOND})")
    p.add_argument("--root", type=Path, default=LAKEHOUSE_ROOT, help="lakehouse root")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    return p


def main(argv: Sequence[str] | None = None, client: SecClient | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    for noisy in ("httpx", "insider_intel.edgar.client"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if args.limit is not None and args.limit < 1:
        log.error("--limit must be >= 1")
        return 2
    if not 1 <= args.workers <= MAX_WORKERS:
        log.error("--workers must be in [1, %d]", MAX_WORKERS)
        return 2
    try:
        qs = check_quarters(args.quarters, allow_holdout_structure_only=False)
    except (HoldoutError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    missing = [q for q in qs if not partition_path(args.root, "filings", q).is_file()]
    if missing:
        log.error("no lakehouse partitions for %s; run ingest first", missing)
        return 2
    try:
        uni = load_universe(args.root, qs)
    except duckdb.Error as exc:
        log.error("lakehouse read failed: %s", exc)
        return 2
    selected = select_ciks((c for c, u in uni.items() if u.in_l5_universe), args.limit)
    issuers = [uni[c] for c in selected]
    log.info("universe: %d L5 issuers; selected %d (%s)",
             sum(u.in_l5_universe for u in uni.values()), len(issuers),
             f"md5 first {args.limit} + controls" if args.limit else "all + controls")
    t0 = time.monotonic()
    own = client is None
    client = client or SecClient(rate_limiter=RateLimiter.from_rate(args.rate))
    try:
        rows, events = run_batch(client, issuers, args.workers)
    finally:
        if own:
            client.close()
    meta = {"quarters": qs, "limit": args.limit, "workers": args.workers, "rate": args.rate,
            "selected": len(issuers), "controls": list(CONTROL_CIKS),
            "network_requests": client.network_requests, "cache_hits": client.cache_hits,
            "transport_errors": client.transport_errors,
            "duration_seconds": round(time.monotonic() - t0, 2),
            "status_counts": dict(pl.Series([r["fetch_status"] for r in rows]).value_counts()
                                  .iter_rows()),
            "run_at": datetime.now().astimezone().isoformat()}
    write_outputs(rows, events, args.out, meta)
    log.info("written %s: %d issuers, %d quality events, net %d, cache %d, %.1fs", args.out,
             len(rows), len(events), meta["network_requests"], meta["cache_hits"],
             meta["duration_seconds"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
