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
    DEFAULT_CACHE_ROOT,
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
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.lakehouse.tables import partition_path
from insider_intel.market.ff_factors import MARKET_DIR

log = logging.getLogger("insider_intel.edgar_master")

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
CONTROL_CIKS = ("0001747777", "0001702510")  # Owl Rock Tech Finance, TCG BDC II (BDCs)
DEFAULT_OUT = MARKET_DIR / "issuer_security_master.parquet"
DEFAULT_WORKERS = 4
MAX_WORKERS = 8

# Fixed by the T3b audit (docs/t3b_prices_smoke.md): exact EDGAR spellings, compared
# case-insensitively. Deliberately excluded: "TXSE" (Texas Stock Exchange, not operating in
# 2019-2022), "OTC", and the bare "CBOE" label (not literally "Cboe BZX").
MAJOR_US_EXCHANGE_NAMES = ("NYSE", "Nasdaq", "NYSE American", "Cboe BZX", "ARCA")
MAJOR_US_EXCHANGES = frozenset(x.upper() for x in MAJOR_US_EXCHANGE_NAMES)
FPI_FORMS = frozenset({"20-F", "20-F/A", "6-K"})
FUND_BDC_FORMS = frozenset({"N-54A", "N-54C", "N-2", "N-2/A", "N-CSR", "N-CSRS", "N-PORT",
                            "497"})
# N-54A opens / confirms the BDC election; N-54C WITHDRAWS it. N-54C stays as historical
# evidence of fund/BDC status but never extends the active fund/BDC date range.
FUND_BDC_ACTIVE_FORMS = FUND_BDC_FORMS - {"N-54C"}
ANNUAL_REPORT_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A"})
PILOT_START = date(2019, 1, 1)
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


_RE_YAHOO_SEP = re.compile(r"[./\s]+")
_PLACEHOLDER_TICKERS = frozenset({"NONE", "NA", "N/A", "N.A.", "-", ""})


def yahoo_symbols(raw: str | None) -> list[str]:
    """Raw ticker field -> Yahoo-style symbols ('NASDAQ: brk.b' -> ['BRK-B']).

    Upper-case, exchange prefix dropped, split on ',' / ';', class separators '.', '/' and
    spaces -> '-' (EDGAR and Yahoo both write class shares as 'BRK-B'); placeholders such as
    'NONE' are dropped.
    """
    if not raw:
        return []
    out: list[str] = []
    for part in re.split(r"[,;]", raw.upper()):
        p = _RE_EXCHANGE_PREFIX.sub("", part.strip()).strip()
        if p in _PLACEHOLDER_TICKERS:
            continue
        sym = _RE_YAHOO_SEP.sub("-", p).strip("-")
        if sym and sym not in _PLACEHOLDER_TICKERS and sym not in out:
            out.append(sym)
    return out


def build_lookup_tickers(edgar_tickers: Sequence[str], form4_tickers: Sequence[dict[str, Any]],
                         is_major_current: bool) -> list[str]:
    """Ordered, de-duplicated Yahoo candidates.

    Listed on a major exchange today: current EDGAR tickers first (Yahoo files the full history
    under the current symbol after renames such as NYCB -> FLG), then Form 4 tickers from the
    most recent to the oldest. Otherwise: only Form 4 tickers, most recent first (the current
    EDGAR symbol of a delisted issuer is usually empty or belongs to someone else).
    """
    f4 = [t["ticker"] for t in sorted(form4_tickers, key=lambda x: (x["last_seen"],
                                                                     x["first_seen"]),
                                      reverse=True)]
    raw = [*edgar_tickers, *f4] if is_major_current else f4
    out: list[str] = []
    for r in raw:
        for s in yahoo_symbols(r):
            if s not in out:
                out.append(s)
    return out


@dataclass
class IssuerUniverse:
    issuer_cik: str
    form4_name: str | None = None
    n_l5_rows: int = 0
    has_l5_cluster_2plus: bool = False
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
        if e.issuer_cik in uni and e.economic_units >= 2:
            uni[e.issuer_cik].has_l5_cluster_2plus = True
            if e.economic_units >= 3:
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
    fpi_d = dates_of(lambda f: f in FPI_FORMS)
    fund_d = dates_of(lambda f: f in FUND_BDC_ACTIVE_FORMS)
    n54a = dates_of(lambda f: f == "N-54A")
    n54c = dates_of(lambda f: f == "N-54C")
    k10_before = [d for d in dates_of(lambda f: f in {"10-K", "10-K/A"}) if d < PILOT_START]
    annual = sorted((d, f) for f, d in pairs if d is not None and f in ANNUAL_REPORT_FORMS)
    all_d = [d for _, d in pairs if d is not None]
    last_periodic = max([*k10[-1:], *q10[-1:]], default=None)
    exit_d = sorted([*f25, *f15])
    if not exit_d:
        terminal_date = None
    elif last_periodic is None:
        terminal_date = exit_d[-1]
    else:
        after = [d for d in exit_d if d >= last_periodic]
        terminal_date = after[0] if after else exit_d[-1]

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
    is_major = any(x.strip().upper() in MAJOR_US_EXCHANGES for x in exchanges)
    is_terminal = (not is_major and bool(exit_d)
                   and (last_periodic is None or last_periodic <= exit_d[-1]))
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
        "is_major_us_exchange_current": is_major,
        "is_spac_sic": sic == SPAC_SIC,
        "is_fpi": bool(form_set & FPI_FORMS),
        "first_fpi_form_date": fpi_d[0] if fpi_d else None,
        "last_fpi_form_date": fpi_d[-1] if fpi_d else None,
        "is_fund_or_bdc_edgar": bool(fund_evidence),
        "fund_bdc_evidence": fund_evidence,
        "first_fund_bdc_form_date": fund_d[0] if fund_d else None,
        "last_fund_bdc_form_date": fund_d[-1] if fund_d else None,
        "last_n54a_date": n54a[-1] if n54a else None,
        "last_n54c_date": n54c[-1] if n54c else None,
        "bdc_election_withdrawn": bool(n54c) and (not n54a or n54c[-1] >= n54a[-1]),
        "last_10k_before_2019": k10_before[-1] if k10_before else None,
        "annual_report_forms": [{"filing_date": d, "form": f} for d, f in annual],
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
        "last_periodic_report_date": last_periodic,
        "terminal_event_date": terminal_date,
        "is_terminal_delisted": is_terminal,
        "form25_but_still_reporting": bool(f25) and last_periodic is not None
                                      and last_periodic > f25[-1],
        "last_any_filing_date": max(all_d) if all_d else None,
        "form4_tickers": u.form4_tickers,
        "form4_last_ticker": u.form4_last_ticker,
        "ticker_mismatch_flag": mismatch,
        "lookup_tickers": build_lookup_tickers(tickers, u.form4_tickers, is_major),
        "has_l5_cluster_2plus": u.has_l5_cluster_2plus,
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
    "is_fpi": B, "first_fpi_form_date": D, "last_fpi_form_date": D,
    "is_fund_or_bdc_edgar": B, "fund_bdc_evidence": LS, "first_fund_bdc_form_date": D,
    "last_fund_bdc_form_date": D, "last_n54a_date": D, "last_n54c_date": D,
    "bdc_election_withdrawn": B, "last_10k_before_2019": D,
    "annual_report_forms": pl.List(pl.Struct({"filing_date": pl.Date, "form": pl.Utf8})),
    "recent_oldest_filing_date": D, "recent_filings_count": pl.Int32,
    "has_paginated_older_filings": B, "has_form_25": B, "first_form_25_date": D,
    "last_form_25_date": D, "has_form_15": B, "first_form_15_date": D, "last_10k_date": D,
    "last_10q_date": D, "last_periodic_report_date": D, "terminal_event_date": D,
    "is_terminal_delisted": B, "form25_but_still_reporting": B,
    "last_any_filing_date": D, "form4_tickers": pl.List(_TICKER_SPAN),
    "form4_last_ticker": S, "ticker_mismatch_flag": B, "lookup_tickers": LS,
    "has_l5_cluster_2plus": B, "has_l5_cluster_3plus": B,
    "n_l5_rows": pl.Int32, "in_l5_universe": B, "form4_bdc_flag": B,
}
QUALITY_SCHEMA = {"issuer_cik": S, "code": S, "message": S}


def failed_row(u: IssuerUniverse, status: str) -> dict[str, Any]:
    """Row for an issuer whose submissions could not be read: EDGAR fields stay null."""
    return {"issuer_cik": u.issuer_cik, "fetch_status": status, "form4_name": u.form4_name,
            "form4_tickers": u.form4_tickers, "form4_last_ticker": u.form4_last_ticker,
            "lookup_tickers": build_lookup_tickers([], u.form4_tickers, False),
            "has_l5_cluster_2plus": u.has_l5_cluster_2plus,
            "has_l5_cluster_3plus": u.has_l5_cluster_3plus, "n_l5_rows": u.n_l5_rows,
            "in_l5_universe": u.in_l5_universe, "form4_bdc_flag": u.form4_bdc_flag}


# ----------------------------------------------------------------------------
# Batch
# ----------------------------------------------------------------------------


def submissions_relpath(cik: str) -> str:
    return f"submissions/CIK{cik10(cik)}.json"


def process_one(client: SecClient | None, u: IssuerUniverse, cache_root: Path = DEFAULT_CACHE_ROOT
                ) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """``client=None`` = offline re-parse: read only the cached JSON, never fetch."""
    url = SUBMISSIONS_URL.format(cik=cik10(u.issuer_cik))
    if client is None:
        path = cache_root / submissions_relpath(u.issuer_cik)
        if not path.is_file():
            return failed_row(u, "not_cached"), [{"issuer_cik": u.issuer_cik,
                                                  "code": "not_cached", "message": str(path)}]
    else:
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


def run_batch(client: SecClient | None, issuers: Sequence[IssuerUniverse], workers: int,
              cache_root: Path = DEFAULT_CACHE_ROOT
              ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    rows: list[dict[str, Any]] = []
    events: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (row, ev) in enumerate(
                pool.map(lambda u: process_one(client, u, cache_root), issuers), 1):
            rows.append(row)
            events.extend(ev)
            if i % 250 == 0 and client is not None:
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
    p.add_argument("--reparse-cached", action="store_true",
                   help="OFFLINE: rebuild the master from data/raw/submissions/ only (socket "
                        "guard active, no SecClient; a missing JSON is recorded as not_cached)")
    p.add_argument("--cache-root", type=Path, default=DEFAULT_CACHE_ROOT,
                   help=argparse.SUPPRESS)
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
    if args.reparse_cached:
        with no_network_guard() as guard:
            rows, events = run_batch(None, issuers, args.workers, args.cache_root)
        net = {"mode": "reparse_cached", "network_requests": 0,
               "socket_guard_attempts": guard["attempts"],
               "cache_hits": sum(r["fetch_status"] != "not_cached" for r in rows),
               "transport_errors": 0}
    else:
        own = client is None
        client = client or SecClient(rate_limiter=RateLimiter.from_rate(args.rate))
        try:
            rows, events = run_batch(client, issuers, args.workers)
        finally:
            if own:
                client.close()
        net = {"mode": "fetch", "network_requests": client.network_requests,
               "cache_hits": client.cache_hits, "transport_errors": client.transport_errors}
    meta = {"quarters": qs, "limit": args.limit, "workers": args.workers, "rate": args.rate,
            "selected": len(issuers), "controls": list(CONTROL_CIKS), **net,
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
