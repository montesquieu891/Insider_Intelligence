"""Resumable historical ingestion: DERA discovery -> raw .txt cache -> 5 Parquet tables.

Usage:
    python -m insider_intel.lakehouse.ingest --quarters 2019q1 2019q2 [--limit N] [--workers 4]

- Holdout guardrail: quarters >= 2023q1 are refused unless --allow-holdout-structure-only.
- Concurrency: up to --workers threads share ONE SecClient, hence ONE thread-safe rate limiter
  (<= 8 req/s globally) and the immutable cache data/raw/filings/<issuer_cik>/<acc>.txt.
  Cached files never touch the rate limiter nor the network.
- Resumable: downloads are cached as they happen; re-running a quarter re-parses from cache
  and atomically rewrites its partitions (idempotent).
- Resilient: a permanent HTTP error (e.g. 404), a transport failure after retries or an
  unexpected parser exception never aborts the batch; it becomes an ``error`` quality event.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
import traceback
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import httpx
import polars as pl

from insider_intel.edgar.client import (
    DEFAULT_CACHE_ROOT,
    FAST_FALLBACK_POLICY,
    MAX_REQUESTS_PER_SECOND,
    PROJECT_ROOT,
    RateLimiter,
    SecClient,
    SecHttpError,
)
from insider_intel.lakehouse.discovery import (
    DiscoveredFiling,
    QuarterDiscovery,
    discover_quarter,
    filing_cache_relpath,
    filing_candidate_urls,
    filing_url,
    parse_quarter,
)
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.lakehouse.tables import TABLES, filing_rows, partition_path, write_partition
from insider_intel.parsers.form4 import PARSER_VERSION, parse_submission
from insider_intel.parsers.quality import QualityEvent

log = logging.getLogger("insider_intel.ingest")

LAKEHOUSE_ROOT = PROJECT_ROOT / "data" / "processed" / "lakehouse"
HOLDOUT_START = (2023, 1)
DEFAULT_WORKERS = 4
# Below the 8 req/s project ceiling (CLAUDE.md §4.1) to avoid saturating the CDN edge on
# 40k-filing runs; --rate may raise it up to MAX_REQUESTS_PER_SECOND, never above.
DEFAULT_RATE = 6.0
MAX_WORKERS = 8


class HoldoutError(ValueError):
    """A holdout quarter was requested without the explicit structure-only flag."""


def is_holdout(quarter: str) -> bool:
    return parse_quarter(quarter) >= HOLDOUT_START


def check_quarters(quarters: Sequence[str], allow_holdout_structure_only: bool) -> list[str]:
    qs = [q.strip().lower() for q in quarters]
    for q in qs:
        parse_quarter(q)
    blocked = [q for q in qs if is_holdout(q)]
    if blocked and not allow_holdout_structure_only:
        raise HoldoutError(
            f"refusing holdout quarters {blocked} (>= 2023q1 is the locked out-of-sample "
            "period, CLAUDE.md §5). Pass --allow-holdout-structure-only only to validate "
            "structure, never for returns/thresholds/features."
        )
    return list(dict.fromkeys(qs))


PERMANENT_STATUS = frozenset({400, 403, 404, 410})


class FilingFetchError(RuntimeError):
    def __init__(self, message: str, last_url: str) -> None:
        super().__init__(message)
        self.last_url = last_url


def _describe(exc: SecHttpError) -> str:
    kind = "transport error" if exc.status_code == 0 else f"HTTP {exc.status_code}"
    return f"{kind} x{exc.attempts} on {exc.url}"


def fetch_filing(client: SecClient, item: DiscoveredFiling) -> tuple[Path, str, list[str]]:
    """Cache-first download through the URL chain. Returns (path, url_used, failures).

    1. Each candidate (flat issuer -> nested issuer -> flat first owner) is tried with the
       FAST_FALLBACK_POLICY: <= 2 short retries (0.5 s, 1.5 s) on 500/502/504/transport,
       0 on 404; throttling (429/503) keeps the long Fair Access backoff.
    2. Only if some failure was transient (not 400/403/404/410), one final attempt on the
       primary URL with the default long exponential backoff.
    All candidates share one cache file, so whichever URL answers, the as-filed bytes land in
    data/raw/filings/<issuer_cik>/<accession>.txt.
    """
    rel = filing_cache_relpath(item.issuer_cik, item.accession_number)
    urls = filing_candidate_urls(item.issuer_cik, item.accession_number, item.owner_cik)
    failures: list[str] = []
    transient = False
    for url in urls:
        try:
            return client.fetch(url, rel, policy=FAST_FALLBACK_POLICY), url, failures
        except SecHttpError as exc:
            failures.append(_describe(exc))
            transient = transient or exc.status_code not in PERMANENT_STATUS
    if transient:
        try:
            return client.fetch(urls[0], rel), urls[0], failures
        except SecHttpError as exc:
            failures.append("long-backoff pass: " + _describe(exc))
    raise FilingFetchError("; ".join(failures), urls[-1])


def _process_one(
    client: SecClient, quarter: str, item: DiscoveredFiling
) -> tuple[dict[str, list[dict[str, Any]]], str]:
    """Fetch (cache-first) + parse one filing. Never raises. Returns (rows, outcome)."""
    url = filing_url(item.issuer_cik, item.accession_number)
    empty: dict[str, list[dict[str, Any]]] = {t: [] for t in TABLES}

    def fail(code: str, msg: str) -> tuple[dict[str, list[dict[str, Any]]], str]:
        empty["quality_events"].append({
            "quarter": quarter, "accession_number": item.accession_number, "source": "ingest",
            "severity": "error", "code": code, "field": None, "message": f"{msg} [{url}]",
        })
        return empty, code

    extra: list[QualityEvent] = []
    try:
        path, url, failures = fetch_filing(client, item)
    except FilingFetchError as exc:
        url = exc.last_url
        return fail("fetch_failed", str(exc))
    except Exception as exc:
        return fail("fetch_exception", f"{type(exc).__name__}: {exc}")
    if failures:
        extra.append(QualityEvent(item.accession_number, "warning", "fetch_fallback_url",
                                  "source_url", "; ".join(failures) + f"; served by {url}"))
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
        parsed = parse_submission(text, source=url)
        raw_path = path.relative_to(PROJECT_ROOT).as_posix() if path.is_relative_to(
            PROJECT_ROOT) else str(path)
        rows = filing_rows(parsed, quarter, url, raw_path, accession=item.accession_number)
    except Exception as exc:
        tb = traceback.format_exc(limit=3).replace("\n", " | ")
        return fail("parser_exception", f"{type(exc).__name__}: {exc} :: {tb}")

    m = parsed.filing
    if m.accession_number and m.accession_number != item.accession_number:
        extra.append(QualityEvent(item.accession_number, "error", "accession_mismatch",
                                  "accession_number", f"SGML says {m.accession_number}"))
    if not parsed.xml_ok:
        extra.append(QualityEvent(item.accession_number, "error", "xml_unusable",
                                  "ownershipDocument", "XML missing or corrupt; no rows"))
    elif not any(t.transaction_code == "P" for t in parsed.nonderiv_transactions):
        extra.append(QualityEvent(item.accession_number, "warning", "discovery_p_not_in_xml",
                                  "transactionCode", "DERA index lists a P row; XML has none"))
    if m.document_type and m.document_type != item.document_type:
        extra.append(QualityEvent(item.accession_number, "warning", "document_type_vs_index",
                                  "documentType",
                                  f"XML {m.document_type!r} vs DERA index {item.document_type!r}"))
    for e in extra:
        rows["quality_events"].append({
            "quarter": quarter, "accession_number": item.accession_number, "source": "ingest",
            "severity": e.severity, "code": e.code, "field": e.field, "message": e.message,
        })
    outcome = "ok" if parsed.xml_ok else "xml_unusable"
    if not parsed.xml_ok:  # keep the filings row for traceability, drop partial children
        rows = {**{t: [] for t in TABLES}, "filings": rows["filings"],
                "quality_events": rows["quality_events"]}
    return rows, outcome


def ingest_items(
    client: SecClient,
    quarter: str,
    items: Sequence[DiscoveredFiling],
    *,
    out_root: Path = LAKEHOUSE_ROOT,
    workers: int = DEFAULT_WORKERS,
    discovery_counts: dict[str, Any] | None = None,
    limit: int | None = None,
    zip_url: str | None = None,
    selection: str | None = None,
    rate: float | None = None,
) -> dict[str, Any]:
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be in [1, {MAX_WORKERS}]")
    started = time.monotonic()
    started_utc = datetime.now(UTC)
    net0, hit0, terr0 = client.network_requests, client.cache_hits, client.transport_errors
    tables: dict[str, list[dict[str, Any]]] = {t: [] for t in TABLES}
    outcomes: Counter[str] = Counter()
    done = 0
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ingest") as pool:
        for rows, outcome in pool.map(lambda it: _process_one(client, quarter, it), items):
            for t in TABLES:
                tables[t].extend(rows[t])
            outcomes[outcome] += 1
            done += 1
            if done % 250 == 0 or done == len(items):
                log.info("%s: %d/%d filings processed (%s)", quarter, done, len(items),
                         dict(outcomes))
    paths = {t: str(write_partition(out_root, t, quarter, tables[t])) for t in TABLES}
    sev = Counter(r["severity"] for r in tables["quality_events"])
    codes = Counter((r["severity"], r["code"]) for r in tables["quality_events"])
    meta = {
        "quarter": quarter,
        "started_utc": started_utc.isoformat(),
        "finished_utc": datetime.now(UTC).isoformat(),
        "duration_seconds": round(time.monotonic() - started, 2),
        "parser_version": PARSER_VERSION,
        "workers": workers,
        "rate_req_per_s": rate,
        "limit": limit,
        "selection": selection or selection_label(limit),
        "dera_zip_url": zip_url,
        "discovery_counts": discovery_counts or {},
        "filings_selected": len(items),
        "outcomes": dict(outcomes),
        "network_fetches": client.network_requests - net0,
        "cache_hits": client.cache_hits - hit0,
        "transport_errors": client.transport_errors - terr0,
        "rows": {t: len(tables[t]) for t in TABLES},
        "quality_events_by_severity": dict(sev),
        "quality_events_by_code": {f"{s}:{c}": n for (s, c), n in sorted(codes.items())},
        "errors": [r for r in tables["quality_events"] if r["severity"] == "error"][:200],
        "partitions": paths,
    }
    runs = out_root / "_runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / f"{quarter}.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return meta


def save_discovery(d: QuarterDiscovery, out_root: Path) -> Path:
    path = out_root / "_discovery" / f"{d.quarter}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame([asdict(f) for f in d.filings],
                 schema={"accession_number": pl.Utf8, "issuer_cik": pl.Utf8,
                         "document_type": pl.Utf8, "filing_date": pl.Utf8,
                         "owner_cik": pl.Utf8}
                 ).write_parquet(path)
    (path.with_suffix(".json")).write_text(
        json.dumps({"quarter": d.quarter, "zip_url": d.zip_url, "counts": d.counts},
                   indent=2) + "\n", encoding="utf-8")
    return path


def ingest_quarter(client: SecClient, quarter: str, *, limit: int | None, workers: int,
                   out_root: Path = LAKEHOUSE_ROOT, rate: float | None = None
                   ) -> dict[str, Any]:
    d = discover_quarter(client, quarter)
    save_discovery(d, out_root)
    log.info("%s discovery: %s", quarter, d.counts)
    items = select_items(d.filings, limit)
    return ingest_items(client, quarter, items, out_root=out_root, workers=workers,
                        discovery_counts=d.counts, limit=limit, zip_url=d.zip_url,
                        selection=selection_label(limit), rate=rate)


def parse_rate(value: str) -> float:
    """argparse type for --rate: 0 < rate <= 8 req/s (CLAUDE.md §4.1 ceiling)."""
    try:
        rate = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"--rate must be a number, got {value!r}") from exc
    if not 0 < rate <= MAX_REQUESTS_PER_SECOND:
        raise argparse.ArgumentTypeError(
            f"--rate must be in (0, {MAX_REQUESTS_PER_SECOND}] req/s, got {rate}")
    return rate


def md5_key(accession: str) -> str:
    """Same value as DuckDB ``md5(ACCESSION_NUMBER)`` (hex of the UTF-8 bytes)."""
    return hashlib.md5(accession.encode("utf-8"), usedforsecurity=False).hexdigest()


def select_items(filings: Sequence[DiscoveredFiling], limit: int | None
                 ) -> list[DiscoveredFiling]:
    """All filings (accession order) or, under --limit, the first N by md5(accession).

    Lexicographic accession order is biased: the accession prefix is the filer-agent CIK, so
    the first N rows over-represent old CIKs and specific agents. md5 ordering is a
    deterministic pseudo-random sample that is reproducible across runs and machines.
    """
    if not limit:
        return list(filings)
    return sorted(filings, key=lambda f: md5_key(f.accession_number))[:limit]


def selection_label(limit: int | None) -> str:
    return f"md5(accession_number) first {limit}" if limit else "all"


OFFLINE_USER_AGENT = "Offline Reparse offline@localhost.invalid"  # never sent: no network


def _offline_transport(request: httpx.Request) -> httpx.Response:
    """Cache miss during an offline re-parse: answer 404 (permanent) so the URL chain gives up
    immediately without retries or a long-backoff pass. No socket is involved."""
    return httpx.Response(404, text="offline re-parse: cache miss", request=request)


def cached_items(quarter: str, out_root: Path = LAKEHOUSE_ROOT) -> list[DiscoveredFiling]:
    """Accessions of the existing partition (rows + ingest failures), resolved against the
    saved discovery index to recover the issuer CIK used for the cache path."""
    disc = out_root / "_discovery" / f"{quarter}.parquet"
    filings = partition_path(out_root, "filings", quarter)
    events = partition_path(out_root, "quality_events", quarter)
    if not (disc.is_file() and filings.is_file()):
        raise FileNotFoundError(f"{quarter}: no existing partition/discovery to re-parse")
    con = duckdb.connect()
    cols = {r[0] for r in con.execute(
        f"describe select * from read_parquet('{disc.as_posix()}')").fetchall()}
    owner = "d.owner_cik" if "owner_cik" in cols else "null"  # pre-owner_cik discovery files
    rows = con.execute(
        f"""
        with prev as (
            select accession_number from read_parquet('{filings.as_posix()}')
            union
            select accession_number from read_parquet('{events.as_posix()}')
            where source = 'ingest'
        )
        select d.accession_number, d.issuer_cik, d.document_type, d.filing_date, {owner}
        from read_parquet('{disc.as_posix()}') d join prev using (accession_number)
        order by d.accession_number
        """
    ).fetchall()
    return [DiscoveredFiling(*r) for r in rows]


def reparse_cached(quarter: str, *, out_root: Path = LAKEHOUSE_ROOT,
                   workers: int = DEFAULT_WORKERS,
                   cache_root: Path = DEFAULT_CACHE_ROOT) -> dict[str, Any]:
    """Re-parse the existing partition's accessions from the raw cache only.

    A cache miss hits the offline transport (no socket is ever opened; it answers HTTP 404)
    and is recorded as ``fetch_failed``; in the run metadata each such attempt counts as a
    "network_fetch" although nothing left the machine.
    """
    items = cached_items(quarter, out_root)
    prev_path = out_root / "_runs" / f"{quarter}.json"
    prev = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.is_file() else {}
    client = SecClient(OFFLINE_USER_AGENT, cache_root=cache_root, env_file=None,
                       transport=httpx.MockTransport(_offline_transport),
                       max_retries=0, sleep=lambda s: None)
    with client:
        return ingest_items(
            client, quarter, items, out_root=out_root, workers=workers,
            discovery_counts=prev.get("discovery_counts"),
            limit=prev.get("limit"), zip_url=prev.get("dera_zip_url"),
            selection=f"reparse_cached({len(items)}) of previous run "
                      f"[{prev.get('selection') or 'unknown'}]",
        )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m insider_intel.lakehouse.ingest",
        description="Ingest Form 4/4A filings with P purchases into the Parquet lakehouse "
                    "(DERA = discovery index only; raw .txt = source of truth).",
    )
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN",
                   help="quarters to ingest, e.g. 2019q1 2019q2")
    p.add_argument("--limit", type=int, default=None,
                   help="smoke tests only: process N accessions per quarter chosen "
                        "deterministically by md5(accession_number) (unbiased vs. filer "
                        "agent); without --limit the whole quarter is processed")
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                   help=f"worker threads sharing ONE global rate limiter (1-{MAX_WORKERS}, "
                        f"default {DEFAULT_WORKERS})")
    p.add_argument("--rate", type=parse_rate, default=DEFAULT_RATE, metavar="REQ_PER_S",
                   help=f"global requests/second across all workers (default {DEFAULT_RATE}, "
                        f"hard maximum {MAX_REQUESTS_PER_SECOND:.1f} per SEC Fair Access); "
                        "lower it on long runs if the CDN edge starts answering 504s")
    p.add_argument("--out", type=Path, default=LAKEHOUSE_ROOT, help="lakehouse root")
    p.add_argument("--reparse-cached", action="store_true",
                   help="OFFLINE: re-parse exactly the accessions already in each quarter's "
                        "partition from data/raw/filings (sockets blocked; a cache miss is "
                        "recorded as fetch_failed, never downloaded). Use after parser changes")
    p.add_argument("--allow-holdout-structure-only", action="store_true",
                   help="allow quarters >= 2023q1 (locked holdout, CLAUDE.md §5) ONLY to "
                        "validate parser/schema structure; never for returns, thresholds or "
                        "feature selection")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("insider_intel.edgar.client").setLevel(logging.WARNING)
    try:
        quarters = check_quarters(args.quarters, args.allow_holdout_structure_only)
    except (HoldoutError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    if args.limit is not None and args.limit < 1:
        log.error("--limit must be >= 1")
        return 2
    if args.reparse_cached:
        if args.limit is not None:
            log.error("--reparse-cached re-processes the existing partition; drop --limit")
            return 2
        with no_network_guard() as guard:
            for q in quarters:
                try:
                    meta = reparse_cached(q, out_root=args.out, workers=args.workers)
                except FileNotFoundError as exc:
                    log.error("%s", exc)
                    return 2
                log.info("%s re-parsed offline in %.1fs: rows=%s outcomes=%s net=%d cache=%d "
                         "qe=%s", q, meta["duration_seconds"], meta["rows"], meta["outcomes"],
                         meta["network_fetches"], meta["cache_hits"],
                         meta["quality_events_by_severity"])
        log.info("socket guard: %d network attempts", guard["attempts"])
        return 0
    log.info("rate limit: %.2f req/s global, %d workers", args.rate, args.workers)
    with SecClient(rate_limiter=RateLimiter.from_rate(args.rate)) as client:
        for q in quarters:
            meta = ingest_quarter(client, q, limit=args.limit, workers=args.workers,
                                  out_root=args.out, rate=args.rate)
            log.info("%s done in %.1fs: rows=%s outcomes=%s net=%d cache=%d qe=%s", q,
                     meta["duration_seconds"], meta["rows"], meta["outcomes"],
                     meta["network_fetches"], meta["cache_hits"],
                     meta["quality_events_by_severity"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
