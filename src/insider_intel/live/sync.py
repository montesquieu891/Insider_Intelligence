"""T5 incremental sync: current EDGAR Form 4 / 4/A -> transparent serving tables.

Usage:
    python -m insider_intel.live.sync --days 10 [--intraday] [--limit N] [--workers 4]
        [--rate 6] [--end-date YYYY-MM-DD] [--index-kind master|form]
        [--submissions-max-age-days 30] [--ar-days 270] [--no-superinvestors]
        [--si-figi-max-requests 150] [--si-submissions-max-age-hours 24]

Pipeline (100 % resumable: every SEC resource is cached as-filed under ``data/live/``):

1. Discovery (``discovery.py``): daily indexes for the ``--days`` calendar days ending at
   ``--end-date`` (default: today, ET) + optional ``getcurrent`` Atom pages (``--intraday``)
   for filings not yet in a published daily index. Only forms ``4`` and ``4/A``.
2. Download ``<accession>.txt`` to ``data/live/raw/filings/`` (cache first; URL chain flat
   path under each filer CIK -> nested path, same fast-fallback policy as the backfill) and
   parse it with the FROZEN v3 parser. Filings without any non-derivative ``P`` row are
   dropped in memory after being counted (the raw file stays cached so re-runs are offline).
3. Issuer metadata from ``submissions/CIK{cik10}.json``: first the research cache
   ``data/raw/submissions/`` (read-only), else ``data/live/submissions/``. A cached JSON older
   than ``--submissions-max-age-days`` (file ``mtime``) is refreshed from ``data.sec.gov`` into
   ``data/live/submissions/`` only (the research cache is never overwritten); if the refresh
   fails, the stale copy is used and labelled ``stale_*``. Exchanges are re-evaluated with the
   product list ``rules.LIVE_MAJOR_US_EXCHANGES`` (adds ``TXSE``).
4. Transparent funnel (``rules.py``): L0 -> L5, common equity, ``0 <= lag <= 15`` and the 4/A
   bitemporal resolution (``quant/bitemporal.py``); every discarded P row keeps literal
   ``exclusion_reasons`` + evidence.
5. Episodes (protocol §1.3 greedy 7-day windows per issuer) over clean rows, economic units
   with joint-filing and shared-vehicle de-duplication (``quant/events.window_metrics``), and
   rule-based tiers with a point-in-time trigger acceptance.
6. Parquet tables + ``sync_meta.json`` in ``data/live/serving/`` (atomic replace per file).
7. Last step of the CLI (``main``): the independent Argentina watchlist monitor
   (``live/argentina.py`` -> ``serving/argentina.json``, ``--ar-days`` window, ``0`` skips it).
   It never changes the Radar tables; if it fails the Radar sync still succeeds (the previous
   ``argentina.json`` stays) and the error is logged.
8. Then the curated Superinvestors 13F-HR step (``live/superinvestors.py`` ->
   ``serving/superinvestors.json`` + ``serving/managers/``; ``--no-superinvestors`` skips it).
   13F filings change four times a year: manager submissions are refreshed only when older than
   ``--si-submissions-max-age-hours`` and OpenFIGI gets at most ``--si-figi-max-requests`` per
   run, so scheduled syncs stay short. Same failure isolation as the Argentina step.

Isolation: outputs only under ``--live-root`` (default ``data/live/``), checked to be disjoint
from ``data/raw``, ``data/processed`` and ``data/golden``. No market prices are read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time as _time
import traceback
from collections import Counter, defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.edgar.client import (
    DEFAULT_CACHE_ROOT,
    FAST_FALLBACK_POLICY,
    MissingUserAgentError,
    RateLimiter,
    SecClient,
    SecHttpError,
)
from insider_intel.live import LIVE_ROOT, IsolationError, check_live_root, rules
from insider_intel.live import discovery as disc
from insider_intel.market.edgar_master import SUBMISSIONS_URL, IssuerUniverse, extract_master_row
from insider_intel.parsers.footnote_flags import RULES_VERSION
from insider_intel.parsers.form4 import PARSER_VERSION, Form4Filing, parse_submission
from insider_intel.quant import bitemporal as bt
from insider_intel.quant import events as ev

log = logging.getLogger("insider_intel.live.sync")

DEFAULT_DAYS = 10
DEFAULT_WORKERS = 4
MAX_WORKERS = 8
DEFAULT_RATE = 6.0
DEFAULT_SUBMISSIONS_MAX_AGE_DAYS = 30
MAX_LIVE_RATE = 6.0  # T5 Fair Access ceiling (stricter than the research 8 req/s hard cap)
PERMANENT_STATUS = frozenset({400, 403, 404, 410})
RESEARCH_SUBMISSIONS_DIR = DEFAULT_CACHE_ROOT / "submissions"
SERVING_DIRNAME = "serving"
SERVING_TABLES = ("clusters", "transactions", "issuers", "insiders", "funnel_stats")
EDGAR_COMPANY_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}"
                     "&type=4&dateb=&owner=include&count=40")


# ----------------------------------------------------------------------------
# URLs
# ----------------------------------------------------------------------------


def sec_filing_url(cik: str, accession: str) -> str:
    """Official full-submission URL in the accession folder of ``cik``."""
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{accession}.txt")


def sec_index_url(cik: str, accession: str) -> str:
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{accession}-index.htm")


def filing_relpath(accession: str) -> str:
    return f"raw/filings/{accession[:10]}/{accession}.txt"


# ----------------------------------------------------------------------------
# Fetch + parse
# ----------------------------------------------------------------------------


@dataclass
class FilingResult:
    filing: disc.LiveFiling
    status: str  # ok | fetch_failed | parse_exception | xml_unusable
    url: str | None = None
    message: str | None = None
    parsed: Form4Filing | None = None  # kept only if it has >= 1 non-derivative P row
    n_p_rows: int = 0
    from_cache: bool = False
    fallback_failures: list[str] = field(default_factory=list)


def fetch_filing(client: SecClient, f: disc.LiveFiling, live_root: Path,
                 relpath: str | None = None) -> tuple[Path, str, list[str], bool]:
    """``relpath`` overrides the cache location (``live/argentina.py`` keeps its long window
    under ``raw/argentina/`` so the workflow's short-window prune never deletes it)."""
    rel = relpath or filing_relpath(f.accession)
    cached = (live_root / rel).is_file()
    urls = f.candidate_urls()
    failures: list[str] = []
    transient = False
    for url in urls:
        try:
            return client.fetch(url, rel, policy=FAST_FALLBACK_POLICY), url, failures, cached
        except SecHttpError as exc:
            failures.append(f"HTTP {exc.status_code or 'transport'} x{exc.attempts} on {url}")
            transient = transient or exc.status_code not in PERMANENT_STATUS
    if transient and urls:
        try:
            return client.fetch(urls[0], rel), urls[0], failures, cached
        except SecHttpError as exc:
            failures.append(f"long-backoff pass: HTTP {exc.status_code} on {urls[0]}")
    raise RuntimeError("; ".join(failures) or "no candidate URL")


def process_filing(client: SecClient, f: disc.LiveFiling, live_root: Path) -> FilingResult:
    """Never raises: every failure becomes a status + message."""
    try:
        path, url, failures, cached = fetch_filing(client, f, live_root)
    except Exception as exc:
        return FilingResult(f, "fetch_failed", message=f"{type(exc).__name__}: {exc}")
    try:
        parsed = parse_submission(path.read_bytes().decode("utf-8", errors="replace"),
                                  source=url)
    except Exception as exc:
        tb = traceback.format_exc(limit=3).replace("\n", " | ")
        return FilingResult(f, "parse_exception", url, f"{type(exc).__name__}: {exc} :: {tb}")
    if not parsed.xml_ok:
        return FilingResult(f, "xml_unusable", url, "ownership XML missing or corrupt",
                            from_cache=cached, fallback_failures=failures)
    n_p = sum(t.transaction_code == "P" for t in parsed.nonderiv_transactions)
    return FilingResult(f, "ok", url, None, parsed if n_p else None, n_p, cached, failures)


# ----------------------------------------------------------------------------
# Issuer metadata (submissions JSON)
# ----------------------------------------------------------------------------

_META_FIELDS = ("edgar_name", "entity_type", "sic", "sic_description", "edgar_exchanges",
                "edgar_tickers", "is_major_us_exchange_current", "is_fpi", "is_spac_sic",
                "is_fund_or_bdc_edgar", "fund_bdc_evidence")


def _age_days(path: Path, now: float) -> float:
    return (now - path.stat().st_mtime) / 86400


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def resolve_submissions(client: SecClient, cik: str, live_root: Path,
                        research_dir: Path = RESEARCH_SUBMISSIONS_DIR,
                        max_age_days: float = DEFAULT_SUBMISSIONS_MAX_AGE_DAYS,
                        now: float | None = None) -> tuple[Path | None, str]:
    """Pick the submissions JSON of ``cik``: fresh research cache -> fresh live cache -> network
    (written ONLY to ``live_root/submissions/``) -> stale copy if the refresh failed."""
    now = _time.time() if now is None else now
    research = research_dir / f"CIK{cik}.json"
    live = live_root / "submissions" / f"CIK{cik}.json"
    stale: tuple[Path, str] | None = None
    for path, label in ((research, "research_cache"), (live, "live_cache")):
        if path.is_file():
            if _age_days(path, now) <= max_age_days:
                return path, label
            if stale is None or path.stat().st_mtime > stale[0].stat().st_mtime:
                stale = (path, f"stale_{label}")  # keep the newest stale copy as fallback
    url = SUBMISSIONS_URL.format(cik=cik)
    try:
        if stale is not None:  # refresh: bypass the immutable cache, write only under live/
            _write_atomic(live, client.get_uncached(url))
            return live, "network_refresh"
        return client.fetch(url, f"submissions/CIK{cik}.json"), "network"
    except SecHttpError as exc:
        if stale is not None:
            return stale
        return None, f"failed_http_{exc.status_code or 'transport'}"


def issuer_metadata(client: SecClient, cik: str, live_root: Path,
                    research_dir: Path = RESEARCH_SUBMISSIONS_DIR,
                    max_age_days: float = DEFAULT_SUBMISSIONS_MAX_AGE_DAYS,
                    now: float | None = None) -> dict[str, Any]:
    path, source = resolve_submissions(client, cik, live_root, research_dir, max_age_days, now)
    if path is None:
        return {"submissions_source": source}
    try:
        sub = json.loads(path.read_bytes())
        row = extract_master_row(sub, IssuerUniverse(cik))
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        return {"submissions_source": f"failed_json_{type(exc).__name__}"}
    out = {k: row.get(k) for k in _META_FIELDS}
    # Product-only exchange list (adds TXSE); market/edgar_master.py stays frozen for research.
    if out.get("edgar_exchanges") is not None:
        out["is_major_us_exchange_current"] = rules.is_live_major_us_exchange(
            out["edgar_exchanges"])
    out["submissions_source"] = source
    return out


def universe_flags(meta: dict[str, Any]) -> list[str]:
    """Informative EDGAR flags (protocol §3 exclusions), shown next to a cluster, never hidden."""
    if str(meta.get("submissions_source") or "failed").startswith("failed"):
        return ["submissions_unavailable"]
    flags = []
    if meta.get("is_fpi"):
        flags.append("fpi_forms_20f_6k")
    if meta.get("is_spac_sic"):
        flags.append("spac_sic_6770")
    if meta.get("is_fund_or_bdc_edgar"):
        flags.append("fund_or_bdc_edgar")
    if meta.get("edgar_exchanges") is not None and not meta.get("is_major_us_exchange_current"):
        flags.append("not_major_us_exchange")
    return flags


# ----------------------------------------------------------------------------
# Rows, funnel and clusters
# ----------------------------------------------------------------------------


def _roles(o: Any) -> list[str]:
    out = []
    if o.is_director:
        out.append("Director")
    if o.is_officer:
        out.append("Officer")
    if o.is_ten_percent_owner:
        out.append("10% Owner")
    if o.is_other:
        out.append("Other")
    return out


def _owner_struct(o: Any) -> dict[str, Any]:
    return {"owner_cik": o.owner_cik, "owner_name": o.owner_name,
            "roles": _roles(o), "officer_title": o.officer_title,
            "is_director": bool(o.is_director), "is_officer": bool(o.is_officer),
            "is_ten_percent_owner": bool(o.is_ten_percent_owner),
            "is_c_level": bool(o.officer_title and rules.is_c_level(o.officer_title))}


_PLACEHOLDER_TICKERS = frozenset({"NONE", "NA", "N/A", "N.A.", "-", ""})


def _ticker(raw: str | None) -> str | None:
    t = (raw or "").strip().upper()
    return None if t in _PLACEHOLDER_TICKERS else t


def _dec_str(d: Decimal | None) -> str | None:
    return None if d is None else format(d.normalize(), "f")


def build_rows(results: Sequence[FilingResult], window: tuple[date, date]
               ) -> tuple[list[dict[str, Any]], dict[str, list[ev.Owner]], bt.AmendmentAudit]:
    """One record per non-derivative P row of every P filing, with reasons resolved."""
    rows: list[dict[str, Any]] = []
    owners_by_acc: dict[str, list[ev.Owner]] = {}
    infos: list[bt.FilingInfo] = []
    for r in results:
        p = r.parsed
        if p is None:
            continue
        m = p.filing
        acc = r.filing.accession
        issuer = m.issuer_cik or r.filing.issuer_cik_hint or r.filing.ciks[0]
        owners = [_owner_struct(o) for o in p.owners]
        owners_by_acc[acc] = [ev.Owner(o.owner_cik or f"acc:{acc}", o.is_director, o.is_officer,
                                       o.officer_title) for o in p.owners]
        utc = m.acceptance_datetime_utc
        et = m.acceptance_datetime_et
        if utc is not None:
            infos.append(bt.FilingInfo(acc, issuer, m.document_type,
                                       frozenset(o.owner_cik for o in p.owners if o.owner_cik),
                                       m.filed_as_of_date, m.date_of_original_submission, utc))
        for tx in p.nonderiv_transactions:
            if tx.transaction_code != "P":
                continue
            reasons, evidence = rules.row_reasons(tx, m)
            if utc is None:
                reasons.append("missing_acceptance_datetime")
                evidence.append("missing_acceptance_datetime: ACCEPTANCE-DATETIME absent")
            value = (float(tx.shares * tx.price_per_share)
                     if tx.has_valid_positive_shares and tx.has_valid_positive_price else None)
            fn = " | ".join(f"[{fid}] {txt}" for fid, txt in
                            zip(tx.transaction_footnote_ids, tx.transaction_footnote_texts,
                                strict=False))
            rows.append({
                "accession_number": acc, "line_number": tx.line_number,
                "row_key": f"{acc}#{tx.line_number}",
                "issuer_cik": issuer, "issuer_name": m.issuer_name,
                "ticker": _ticker(m.issuer_trading_symbol),
                "document_type": m.document_type, "index_form_type": r.filing.form_type,
                "index_sources": list(r.filing.sources),
                "security_title": tx.security_title, "transaction_date": tx.transaction_date,
                "shares": _dec_str(tx.shares), "price_per_share": _dec_str(tx.price_per_share),
                "shares_num": float(tx.shares) if tx.shares is not None else None,
                "price_num": (float(tx.price_per_share)
                              if tx.price_per_share is not None else None),
                "value_usd": value, "direct_or_indirect": tx.direct_or_indirect,
                "nature_of_ownership": tx.nature_of_ownership,
                "filing_lag_days": tx.filing_lag_days, "effective_lag_days": tx.filing_lag_days,
                "acceptance_datetime_utc": utc,
                "acceptance_datetime_et": et.isoformat() if et else None,
                "acceptance_date_et": et.date() if et else None,
                "filed_as_of_date": m.filed_as_of_date,
                "date_of_original_submission": m.date_of_original_submission,
                "filing_role_bucket": m.filing_role_bucket, "owners": owners,
                "owner_ciks": [o["owner_cik"] for o in owners if o["owner_cik"]],
                "owner_names": [o["owner_name"] for o in owners if o["owner_name"]],
                "is_joint_filing": len(owners) > 1,
                "has_c_level": any(o["is_c_level"] for o in owners),
                "c_level_titles": rules.c_level_titles([o["officer_title"] for o in owners]),
                "filing_aff_10b5_one": m.aff_10b5_one,
                "footnote_excerpt": rules.excerpt(fn, 400) if fn else None,
                "exclusion_reasons": reasons, "exclusion_evidence": evidence,
                "superseded_by_accession": None,
                "sec_url": sec_filing_url(issuer, acc), "sec_index_url": sec_index_url(issuer, acc),
            })
    superseded, original_of, audit = bt.resolve_amendments(
        infos, [bt.RowInfo(x["accession_number"], x["line_number"], x["transaction_date"],
                           x["shares"]) for x in rows if x["acceptance_datetime_utc"]],
        [window])
    # 4/A matched to its original: freshness uses the original row's lag (as in quant/events)
    lag_by_acc_date: dict[tuple[str, date], int] = {}
    for x in rows:
        if x["filing_lag_days"] is not None and x["transaction_date"] is not None:
            k = (x["accession_number"], x["transaction_date"])
            lag_by_acc_date[k] = min(lag_by_acc_date.get(k, x["filing_lag_days"]),
                                     x["filing_lag_days"])
    amend_by_orig_time: dict[tuple[str, datetime], str] = {}
    acc_time = {f.accession: f.acceptance_utc for f in infos}
    for amend, orig in original_of.items():
        amend_by_orig_time[(orig, acc_time[amend])] = amend
    for x in rows:
        lag = x["filing_lag_days"]
        orig = original_of.get(x["accession_number"])
        if orig is not None and (orig, x["transaction_date"]) in lag_by_acc_date:
            lag = min(lag if lag is not None else 10**6,
                      lag_by_acc_date[(orig, x["transaction_date"])])
        x["effective_lag_days"] = lag
        if lag is not None and lag > rules.MAX_LAG_DAYS and \
                "filing_lag_out_of_range" not in x["exclusion_reasons"]:
            x["exclusion_reasons"].append("stale_gt_15d")
            x["exclusion_evidence"].append(
                f"stale_gt_15d: lag={lag} días entre transactionDate {x['transaction_date']} "
                f"y la aceptación")
        sup = superseded.get((x["accession_number"], x["line_number"]))
        if sup is not None:
            amend = amend_by_orig_time.get((x["accession_number"], sup))
            x["superseded_by_accession"] = amend
            x["exclusion_reasons"].append("superseded_by_4a")
            x["exclusion_evidence"].append(
                f"superseded_by_4a: reemplazada por {amend} aceptado "
                f"{sup.astimezone(rules.ET).isoformat()}")
    for x in rows:
        x["funnel_step"] = rules.funnel_step(x["exclusion_reasons"])
        x["passed_l5"] = rules.FUNNEL_STEPS.index(x["funnel_step"]) >= \
            rules.FUNNEL_STEPS.index("L5")
        x["passed_l5_clean"] = not x["exclusion_reasons"]
    return rows, owners_by_acc, audit


def detect_clusters(rows: list[dict[str, Any]], owners_by_acc: dict[str, list[ev.Owner]],
                    issuer_meta: dict[str, dict[str, Any]]
                    ) -> tuple[list[dict[str, Any]], Counter[str]]:
    """Episodes over clean rows -> tiered clusters. Annotates rows in place."""
    by_key = {x["row_key"]: x for x in rows}
    clean: dict[str, list[ev.Purchase]] = defaultdict(list)
    for x in rows:
        x.update(episode_id=None, unit_id=None, cluster_id=None, cluster_tier=None,
                 is_shared_vehicle_duplicate=False)
        if x["passed_l5_clean"]:
            clean[x["issuer_cik"]].append(ev.Purchase(
                x["issuer_cik"], x["accession_number"], x["line_number"], x["transaction_date"],
                x["shares"], x["price_per_share"], x["direct_or_indirect"],
                x["acceptance_datetime_utc"]))
    clusters: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for issuer in sorted(clean):
        meta = issuer_meta.get(issuer, {})
        for ep in rules.greedy_episodes(clean[issuer]):
            counts["episodes"] += 1
            m = ev.window_metrics(ep, owners_by_acc)
            first, last = min(p.transaction_date for p in ep), max(p.transaction_date
                                                                     for p in ep)
            episode_id = f"{issuer}:{first:%Y%m%d}"
            for p in ep:
                rx = by_key[p.key]
                rx["episode_id"] = episode_id
                rx["unit_id"] = m.unit_of_row[p.key]
                rx["is_shared_vehicle_duplicate"] = p.key in m.dup_rows
            tier = rules.classify(m)
            if tier is None:
                counts["below_threshold"] += 1
                continue
            counts[tier] += 1
            trig = rules.first_trigger(ep, owners_by_acc, tier)
            trig_et = rules.acceptance_et(trig.at_utc)
            cluster_id = f"{episode_id}:{tier}"
            ep_rows = [by_key[p.key] for p in ep]
            for rx in ep_rows:
                rx["cluster_id"], rx["cluster_tier"] = cluster_id, tier
            buyers = []
            for unit, usd in sorted(m.unit_values.items(), key=lambda kv: -kv[1]):
                urows = [rx for rx in ep_rows if rx["unit_id"] == unit]
                owners: dict[str, dict[str, Any]] = {}
                for rx in urows:
                    for o in rx["owners"]:
                        owners.setdefault(o["owner_cik"] or o["owner_name"] or "?", o)
                buyers.append({
                    "unit_id": unit, "usd": usd, "n_rows": len(urows),
                    "owner_ciks": [o["owner_cik"] for o in owners.values() if o["owner_cik"]],
                    "owner_names": [o["owner_name"] for o in owners.values() if o["owner_name"]],
                    "roles": sorted({r for o in owners.values() for r in o["roles"]}),
                    "officer_titles": sorted({o["officer_title"] for o in owners.values()
                                              if o["officer_title"]}),
                    "has_c_level": any(o["is_c_level"] for o in owners.values()),
                    "prices": sorted({rx["price_per_share"] for rx in urows},
                                     key=lambda s: Decimal(s)),
                    "first_tx_date": min(rx["transaction_date"] for rx in urows),
                    "last_tx_date": max(rx["transaction_date"] for rx in urows),
                    "accessions": sorted({rx["accession_number"] for rx in urows}),
                    "is_joint_filing": any(rx["is_joint_filing"] for rx in urows),
                    "has_shared_vehicle_duplicate": any(rx["is_shared_vehicle_duplicate"]
                                                        for rx in urows),
                })
            all_owners = [o for rx in ep_rows for o in rx["owners"]]
            has_officer = any(o["is_officer"] for o in all_owners)
            latest = max(ep_rows, key=lambda rx: rx["acceptance_datetime_utc"])
            accs = sorted({rx["accession_number"] for rx in ep_rows})
            clusters.append({
                "cluster_id": cluster_id, "tier": tier, "tier_rule": rules.TIER_RULES[tier],
                "issuer_cik": issuer, "issuer_name": latest["issuer_name"],
                "ticker": latest["ticker"] or ((meta.get("edgar_tickers") or [None])[0]),
                "edgar_name": meta.get("edgar_name"),
                "sic_description": meta.get("sic_description"),
                "edgar_exchanges": meta.get("edgar_exchanges"),
                "edgar_tickers": meta.get("edgar_tickers"),
                "is_fpi": meta.get("is_fpi"), "is_spac_sic": meta.get("is_spac_sic"),
                "is_fund_or_bdc_edgar": meta.get("is_fund_or_bdc_edgar"),
                "universe_flags": universe_flags(meta),
                "n_units": m.n_units, "n_units_ge_10k": m.n_units_at_least(rules.UNIT_MIN_USD),
                "total_usd": m.total_usd,
                "unit_values_usd": sorted(m.unit_values.values(), reverse=True),
                "all_buyers_identical_price": m.identical_price,
                "distinct_prices": sorted({rx["price_per_share"] for rx in ep_rows
                                           if not rx["is_shared_vehicle_duplicate"]},
                                          key=lambda s: Decimal(s)),
                "buyers": buyers,
                "buyer_names": [n for b in buyers for n in b["owner_names"]],
                "c_level_titles": rules.c_level_titles([o["officer_title"]
                                                        for o in all_owners]),
                "has_c_level": any(o["is_c_level"] for o in all_owners),
                "only_directors": (not has_officer) and any(o["is_director"]
                                                            for o in all_owners),
                "first_tx_date": first, "last_tx_date": last,
                "tx_date_span_days": (last - first).days,
                "trigger_accession": trig.accession,
                "trigger_acceptance_utc": trig.at_utc,
                "trigger_acceptance_et": trig_et.isoformat(),
                "trigger_acceptance_date_et": trig_et.date(),
                "entry_window_label": rules.entry_window_label(trig_et),
                "latest_acceptance_et": latest["acceptance_datetime_et"],
                "n_filings": len(accs), "n_rows": len(ep_rows),
                "n_shared_vehicle_dup_rows": len(m.dup_rows),
                "accessions": accs,
                "sec_urls": [sec_filing_url(issuer, a) for a in accs],
                "trigger_sec_url": sec_index_url(issuer, trig.accession),
            })
    return clusters, counts


# ----------------------------------------------------------------------------
# Tables
# ----------------------------------------------------------------------------

S, F, I32, B, D = pl.Utf8, pl.Float64, pl.Int32, pl.Boolean, pl.Date
LS = pl.List(pl.Utf8)
DT = pl.Datetime("us", "UTC")
OWNER_T = pl.Struct({"owner_cik": S, "owner_name": S, "roles": LS, "officer_title": S,
                     "is_director": B, "is_officer": B, "is_ten_percent_owner": B,
                     "is_c_level": B})
BUYER_T = pl.Struct({"unit_id": S, "usd": F, "n_rows": I32, "owner_ciks": LS,
                     "owner_names": LS, "roles": LS, "officer_titles": LS, "has_c_level": B,
                     "prices": LS, "first_tx_date": D, "last_tx_date": D, "accessions": LS,
                     "is_joint_filing": B, "has_shared_vehicle_duplicate": B})
TX_SCHEMA: dict[str, Any] = {
    "accession_number": S, "line_number": I32, "row_key": S, "issuer_cik": S, "issuer_name": S,
    "ticker": S, "document_type": S, "index_form_type": S, "index_sources": LS,
    "security_title": S, "transaction_date": D, "shares": S, "price_per_share": S,
    "shares_num": F, "price_num": F, "value_usd": F, "direct_or_indirect": S,
    "nature_of_ownership": S, "filing_lag_days": I32, "effective_lag_days": I32,
    "acceptance_datetime_utc": DT, "acceptance_datetime_et": S, "acceptance_date_et": D,
    "filed_as_of_date": D, "date_of_original_submission": D, "filing_role_bucket": S,
    "owners": pl.List(OWNER_T), "owner_ciks": LS, "owner_names": LS, "is_joint_filing": B,
    "has_c_level": B, "c_level_titles": LS, "filing_aff_10b5_one": B, "footnote_excerpt": S,
    "funnel_step": S, "passed_l5": B, "passed_l5_clean": B, "exclusion_reasons": LS,
    "exclusion_evidence": LS, "superseded_by_accession": S, "episode_id": S, "unit_id": S,
    "is_shared_vehicle_duplicate": B, "cluster_id": S, "cluster_tier": S, "sec_url": S,
    "sec_index_url": S,
}
CLUSTER_SCHEMA: dict[str, Any] = {
    "cluster_id": S, "tier": S, "tier_rule": S, "issuer_cik": S, "issuer_name": S, "ticker": S,
    "edgar_name": S, "sic_description": S, "edgar_exchanges": LS, "edgar_tickers": LS,
    "is_fpi": B, "is_spac_sic": B, "is_fund_or_bdc_edgar": B, "universe_flags": LS,
    "n_units": I32, "n_units_ge_10k": I32, "total_usd": F, "unit_values_usd": pl.List(F),
    "all_buyers_identical_price": B, "distinct_prices": LS, "buyers": pl.List(BUYER_T),
    "buyer_names": LS, "c_level_titles": LS, "has_c_level": B, "only_directors": B,
    "first_tx_date": D, "last_tx_date": D, "tx_date_span_days": I32, "trigger_accession": S,
    "trigger_acceptance_utc": DT, "trigger_acceptance_et": S, "trigger_acceptance_date_et": D,
    "entry_window_label": S, "latest_acceptance_et": S, "n_filings": I32, "n_rows": I32,
    "n_shared_vehicle_dup_rows": I32, "accessions": LS, "sec_urls": LS, "trigger_sec_url": S,
}
ISSUER_SCHEMA: dict[str, Any] = {
    "issuer_cik": S, "issuer_name": S, "ticker": S, "edgar_name": S, "entity_type": S, "sic": S,
    "sic_description": S, "edgar_exchanges": LS, "edgar_tickers": LS,
    "is_major_us_exchange_current": B, "is_fpi": B, "is_spac_sic": B,
    "is_fund_or_bdc_edgar": B, "fund_bdc_evidence": LS, "submissions_source": S,
    "universe_flags": LS, "n_p_filings": I32, "n_p_rows": I32, "n_clean_rows": I32,
    "clean_usd": F, "n_excluded_rows": I32, "exclusion_reason_counts": LS,
    "n_primary_cluster": I32, "n_watch_cluster_2": I32, "n_flagged_identical_price": I32,
    "n_large_single_buy": I32, "last_acceptance_et": S, "sec_company_url": S,
}
INSIDER_SCHEMA: dict[str, Any] = {
    "owner_cik": S, "owner_name": S, "roles": LS, "officer_titles": LS, "is_c_level": B,
    "issuer_ciks": LS, "issuer_names": LS, "tickers": LS, "n_p_rows": I32, "n_clean_rows": I32,
    "clean_usd": F, "n_excluded_rows": I32, "exclusion_reason_counts": LS,
    "last_tx_date": D, "last_acceptance_et": S, "cluster_ids": LS,
}
FUNNEL_SCHEMA: dict[str, Any] = {"section": S, "order": I32, "step": S, "label": S,
                                 "n_rows": pl.Int64, "n_filings": pl.Int64,
                                 "n_issuers": pl.Int64}


def frame(rows: list[dict[str, Any]], schema: dict[str, Any]) -> pl.DataFrame:
    return pl.DataFrame([{k: r.get(k) for k in schema} for r in rows], schema=schema)


def _reason_counts(rows: Sequence[dict[str, Any]]) -> list[str]:
    c = Counter(r for x in rows for r in x["exclusion_reasons"])
    return [f"{k}: {v}" for k, v in c.most_common()]


def issuers_table(rows: list[dict[str, Any]], clusters: list[dict[str, Any]],
                  issuer_meta: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    by_issuer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for x in rows:
        by_issuer[x["issuer_cik"]].append(x)
    tiers = Counter((c["issuer_cik"], c["tier"]) for c in clusters)
    out = []
    for cik, xs in sorted(by_issuer.items()):
        latest = max(xs, key=lambda x: x["acceptance_datetime_et"] or "")
        clean = [x for x in xs if x["passed_l5_clean"]]
        meta = issuer_meta.get(cik, {})
        out.append({
            **meta, "issuer_cik": cik, "issuer_name": latest["issuer_name"],
            "ticker": latest["ticker"] or ((meta.get("edgar_tickers") or [None])[0]),
            "universe_flags": universe_flags(meta),
            "n_p_filings": len({x["accession_number"] for x in xs}), "n_p_rows": len(xs),
            "n_clean_rows": len(clean), "clean_usd": sum(x["value_usd"] or 0.0 for x in clean),
            "n_excluded_rows": len(xs) - len(clean),
            "exclusion_reason_counts": _reason_counts(xs),
            **{f"n_{t}": tiers[(cik, t)] for t in rules.TIERS},
            "last_acceptance_et": latest["acceptance_datetime_et"],
            "sec_company_url": EDGAR_COMPANY_URL.format(cik=cik),
        })
    return out


def insiders_table(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_owner: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for x in rows:
        for o in x["owners"]:
            if o["owner_cik"]:
                by_owner[o["owner_cik"]].append((x, o))
    out = []
    for cik, pairs in sorted(by_owner.items()):
        xs = [x for x, _ in pairs]
        os_ = [o for _, o in pairs]
        latest = max(pairs, key=lambda p: p[0]["acceptance_datetime_et"] or "")
        clean = [x for x in xs if x["passed_l5_clean"]]
        issuers = list(dict.fromkeys(x["issuer_cik"] for x in xs))
        names = {x["issuer_cik"]: x["issuer_name"] for x in xs}
        tickers = {x["issuer_cik"]: x["ticker"] for x in xs}
        out.append({
            "owner_cik": cik, "owner_name": latest[1]["owner_name"],
            "roles": sorted({r for o in os_ for r in o["roles"]}),
            "officer_titles": sorted({o["officer_title"] for o in os_ if o["officer_title"]}),
            "is_c_level": any(o["is_c_level"] for o in os_),
            "issuer_ciks": issuers, "issuer_names": [names[i] or "" for i in issuers],
            "tickers": [tickers[i] or "" for i in issuers],
            "n_p_rows": len(xs), "n_clean_rows": len(clean),
            "clean_usd": sum(x["value_usd"] or 0.0 for x in clean),
            "n_excluded_rows": len(xs) - len(clean),
            "exclusion_reason_counts": _reason_counts(xs),
            "last_tx_date": max((x["transaction_date"] for x in xs if x["transaction_date"]),
                                default=None),
            "last_acceptance_et": latest[0]["acceptance_datetime_et"],
            "cluster_ids": sorted({x["cluster_id"] for x in xs if x["cluster_id"]}),
        })
    return out


def funnel_table(n: dict[str, int], rows: list[dict[str, Any]],
                 cluster_counts: Counter[str], clusters: list[dict[str, Any]]
                 ) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(section: str, step: str, label: str, xs: Sequence[dict[str, Any]] | None = None,
            n_filings: int | None = None, n_rows: int | None = None) -> None:
        out.append({"section": section, "order": len(out), "step": step, "label": label,
                    "n_rows": n_rows if xs is None else len(xs),
                    "n_filings": n_filings if xs is None else
                    len({x["accession_number"] for x in xs}),
                    "n_issuers": None if xs is None else len({x["issuer_cik"] for x in xs})})

    for step, label in (
            ("discovered", "Form 4 / 4/A distintos descubiertos en la ventana"),
            ("from_daily_index", "… vía índices diarios"),
            ("from_atom_only", "… sólo vía feed Atom intradía"),
            ("selected", "Seleccionados (tras --limit)"),
            ("fetch_failed", "Descarga fallida"),
            ("xml_unusable", "XML ausente o corrupto"),
            ("parse_exception", "Excepción del parser"),
            ("inspected", "Form 4 / 4/A inspeccionados (parseados OK)"),
            ("without_p", "Sin compras P no-derivadas (descartados en memoria)"),
            ("with_p", "Con >= 1 compra P no-derivada")):
        add("filings", step, label, n_filings=n.get(step, 0))
    idx = rules.FUNNEL_STEPS.index
    for step in rules.FUNNEL_STEPS:
        add("p_rows", step, rules.FUNNEL_LABELS[step],
            [x for x in rows if idx(x["funnel_step"]) >= idx(step)])
    for reason, (lvl, label) in rules.REASONS.items():
        xs = [x for x in rows if reason in x["exclusion_reasons"]]
        add("exclusion_reason", reason, f"[{lvl}] {label}", xs)
    for tier in rules.TIERS:
        cs = [c for c in clusters if c["tier"] == tier]
        out.append({"section": "clusters", "order": len(out), "step": tier,
                    "label": rules.TIER_RULES[tier], "n_rows": len(cs),
                    "n_filings": sum(c["n_filings"] for c in cs),
                    "n_issuers": len({c["issuer_cik"] for c in cs})})
    add("clusters", "episodes", "Episodios de 7 días con compras limpias (todas las ventanas)",
        n_rows=cluster_counts.get("episodes", 0))
    add("clusters", "below_threshold", "Episodios sin nivel (no alcanzan ningún umbral)",
        n_rows=cluster_counts.get("below_threshold", 0))
    return out


def _write_parquet(df: pl.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.write_parquet(tmp)
    os.replace(tmp, path)


def _write_json(obj: Any, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------


def _md5(s: str) -> str:
    return hashlib.md5(s.encode(), usedforsecurity=False).hexdigest()


def parse_rate(value: str) -> float:
    rate = float(value)
    if not 0 < rate <= MAX_LIVE_RATE:
        raise argparse.ArgumentTypeError(f"--rate must be in (0, {MAX_LIVE_RATE}] req/s")
    return rate


def run(*, days: int = DEFAULT_DAYS, intraday: bool = False, limit: int | None = None,
        workers: int = DEFAULT_WORKERS, rate: float = DEFAULT_RATE,
        live_root: Path = LIVE_ROOT, end_date: date | None = None,
        today: date | None = None, index_kind: str = "master",
        client: SecClient | None = None,
        research_submissions_dir: Path = RESEARCH_SUBMISSIONS_DIR,
        submissions_max_age_days: float = DEFAULT_SUBMISSIONS_MAX_AGE_DAYS) -> dict[str, Any]:
    t0 = _time.monotonic()
    started = datetime.now(UTC)
    live_root = check_live_root(Path(live_root))
    if not 0 < rate <= MAX_LIVE_RATE:
        raise ValueError(f"rate must be in (0, {MAX_LIVE_RATE}] req/s")
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be in [1, {MAX_WORKERS}]")
    if submissions_max_age_days < 0:
        raise ValueError("submissions_max_age_days must be >= 0")
    today = today or datetime.now(rules.ET).date()
    end = end_date or today
    dates = disc.window_dates(end, days)
    own_client = client is None
    client = client or SecClient(cache_root=live_root, rate_limiter=RateLimiter.from_rate(rate))
    if Path(client.cache_root).resolve() != live_root.resolve():
        raise IsolationError(f"client cache_root {client.cache_root} is not {live_root}")
    try:
        entries, day_status = disc.discover_daily(client, dates, index_kind)
        daily_accs = {e.accession for e in entries}
        atom_status = disc.AtomStatus()
        if intraday:
            # Atom only has to cover the days after the latest PUBLISHED daily index (a holiday
            # inside the window has no filings and must not force deep pagination).
            published = [s.day for s in day_status if s.status == "ok"]
            need_from = (max(published) + timedelta(days=1)) if published else dates[0]
            need_from = min(need_from, today)
            stamp = started.strftime("%Y%m%dT%H%M%SZ")
            atom_entries, atom_status = disc.discover_atom(
                client, live_root, since=dates[0], need_from=need_from, run_stamp=stamp)
            entries.extend(e for e in atom_entries if e.date_filed <= end)
        filings = disc.group_filings(entries)
        n: dict[str, int] = {"discovered": len(filings),
                             "from_daily_index": sum(f.accession in daily_accs for f in filings)}
        n["from_atom_only"] = n["discovered"] - n["from_daily_index"]
        selected = filings
        if limit is not None:
            selected = sorted(filings, key=lambda f: _md5(f.accession))[:limit]
        n["selected"] = len(selected)
        log.info("discovered %d Form 4/4A accessions (%d selected) over %s..%s",
                 len(filings), len(selected), dates[0], dates[-1])

        results: list[FilingResult] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, r in enumerate(pool.map(lambda f: process_filing(client, f, live_root),
                                           selected), 1):
                results.append(r)
                if i % 250 == 0:
                    log.info("progress %d/%d (net %d, cache %d)", i, len(selected),
                             client.network_requests, client.cache_hits)
        status = Counter(r.status for r in results)
        for k in ("fetch_failed", "xml_unusable", "parse_exception"):
            n[k] = status.get(k, 0)
        n["inspected"] = status.get("ok", 0)
        n["with_p"] = sum(r.parsed is not None for r in results)
        n["without_p"] = n["inspected"] - n["with_p"]

        window = (dates[0] - timedelta(days=rules.MAX_LAG_DAYS), dates[-1])
        rows, owners_by_acc, audit = build_rows(results, window)
        issuers = sorted({x["issuer_cik"] for x in rows})
        with ThreadPoolExecutor(max_workers=workers) as pool:
            metas = list(pool.map(lambda c: issuer_metadata(
                client, c, live_root, research_submissions_dir, submissions_max_age_days),
                issuers))
        issuer_meta = dict(zip(issuers, metas, strict=True))
        clusters, cluster_counts = detect_clusters(rows, owners_by_acc, issuer_meta)
        net = {"network_requests": client.network_requests, "cache_hits": client.cache_hits,
               "transport_errors": client.transport_errors}
    finally:
        if own_client:
            client.close()

    serving = live_root / SERVING_DIRNAME
    serving.mkdir(parents=True, exist_ok=True)
    clusters.sort(key=lambda c: (c["trigger_acceptance_utc"], c["cluster_id"]), reverse=True)
    tables = {
        "clusters": frame(clusters, CLUSTER_SCHEMA),
        "transactions": frame(rows, TX_SCHEMA),
        "issuers": frame(issuers_table(rows, clusters, issuer_meta), ISSUER_SCHEMA),
        "insiders": frame(insiders_table(rows), INSIDER_SCHEMA),
        "funnel_stats": frame(funnel_table(n, rows, cluster_counts, clusters), FUNNEL_SCHEMA),
    }
    for name, df in tables.items():
        _write_parquet(df, serving / f"{name}.parquet")

    quality = Counter(f"{e.severity}:{e.code}" for r in results if r.parsed
                      for e in r.parsed.quality_events)
    finished = datetime.now(UTC)
    meta = {
        "phase": "T5", "status": "ok",
        "synced_at_utc": finished.isoformat(),
        "synced_at_et": finished.astimezone(rules.ET).isoformat(),
        "duration_seconds": round(_time.monotonic() - t0, 1),
        "window": {"start": dates[0].isoformat(), "end": dates[-1].isoformat(), "days": days,
                   "today_et": today.isoformat(), "index_kind": index_kind},
        "daily_index": [{"date": s.day.isoformat(), "status": s.status,
                         "http_status": s.http_status, "lines": s.n_lines,
                         "form4_lines": s.n_form4_lines,
                         "form4_accessions": s.n_form4_accessions,
                         "malformed_lines": s.n_malformed_lines, "url": s.url}
                        for s in day_status],
        "intraday_atom": atom_status.__dict__,
        "counts": {**n, "p_rows": len(rows),
                   "clean_rows": sum(x["passed_l5_clean"] for x in rows),
                   "issuers_with_p": len(issuers),
                   "clusters": {t: cluster_counts.get(t, 0) for t in rules.TIERS},
                   "episodes": cluster_counts.get("episodes", 0)},
        "filing_failures": [{"accession": r.filing.accession, "status": r.status,
                             "message": (r.message or "")[:500]}
                            for r in results if r.status not in ("ok",)],
        "fallback_url_filings": sum(bool(r.fallback_failures) for r in results),
        "amendments_4a": {"n_4a": audit.n_amendments, "matched": audit.matched,
                          "unmatched": audit.unmatched,
                          "unmatched_reasons": dict(audit.unmatched_reasons),
                          "rows_superseded": audit.rows_superseded},
        "submissions_sources": dict(Counter(m.get("submissions_source") for m in metas)),
        "submissions_max_age_days": submissions_max_age_days,
        "parser_quality_events_p_filings": dict(quality.most_common()),
        "network": net, "rate_req_per_s": rate, "workers": workers, "limit": limit,
        "parser": {"version": PARSER_VERSION, "footnote_rules": RULES_VERSION},
        "rules": {"tiers": rules.TIER_RULES,
                  "exclusion_reasons": {k: {"step": v[0], "label": v[1]}
                                        for k, v in rules.REASONS.items()},
                  "funnel_steps": rules.FUNNEL_LABELS,
                  "window_days": rules.WINDOW_DAYS, "max_lag_days": rules.MAX_LAG_DAYS,
                  "unit_min_usd": rules.UNIT_MIN_USD,
                  "large_single_min_usd": rules.LARGE_SINGLE_MIN_USD,
                  "live_major_us_exchanges": sorted(rules.LIVE_MAJOR_US_EXCHANGES),
                  "product_only_rules": {
                      "public_offering_live": "frases literales (price to the public, public "
                                              "offering, underwriting agreement, underwritten "
                                              "offering) en footnotes de transacción o de "
                                              "tenencia posterior; sólo capa de producto",
                      "live_major_us_exchanges": "lista de investigación 2016-2022 + TXSE"}},
        "not_applied": ["off_market_price_flag (Enmienda 03a.2): requiere precios de mercado; "
                        "la capa T5 usa sólo montos declarados en los Form 4",
                        "universo invertible §3 (precio, ADDV, historia): requiere precios; "
                        "los flags EDGAR (FPI, SPAC, fondo/BDC, mercado) se muestran como "
                        "universe_flags informativos"],
        "isolation": {"live_root": str(live_root), "tables": list(tables)},
    }
    _write_json(meta, serving / "sync_meta.json")
    return meta


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.live.sync",
                                description="T5 incremental EDGAR Form 4 monitor (data/live/).")
    p.add_argument("--days", type=int, default=DEFAULT_DAYS,
                   help="calendar days ending at --end-date (default %(default)s)")
    p.add_argument("--intraday", action="store_true",
                   help="also read the getcurrent Atom feed for not-yet-indexed filings")
    p.add_argument("--limit", type=int, default=None,
                   help="process only N accessions (deterministic md5 order)")
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--rate", type=parse_rate, default=DEFAULT_RATE,
                   help=f"global req/s (max {MAX_LIVE_RATE})")
    p.add_argument("--end-date", type=date.fromisoformat, default=None,
                   help="last calendar day of the window (default: today ET)")
    p.add_argument("--index-kind", choices=disc.INDEX_KINDS, default="master")
    p.add_argument("--live-root", type=Path, default=LIVE_ROOT)
    p.add_argument("--submissions-max-age-days", type=float,
                   default=DEFAULT_SUBMISSIONS_MAX_AGE_DAYS,
                   help="refresh cached submissions JSON older than this (by mtime) into "
                        "data/live/submissions/ (default %(default)s)")
    p.add_argument("--ar-days", type=int, default=270,
                   help="window of the Argentina watchlist step (live/argentina.py) in days; "
                        "0 skips it (default %(default)s)")
    p.add_argument("--no-superinvestors", action="store_true",
                   help="skip the curated 13F-HR step (live/superinvestors.py)")
    p.add_argument("--si-figi-max-requests", type=int, default=150,
                   help="OpenFIGI requests per run of the 13F step (default %(default)s)")
    p.add_argument("--si-submissions-max-age-hours", type=float, default=24.0,
                   help="refresh 13F manager submissions older than this (default %(default)s)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("insider_intel.edgar.client").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        meta = run(days=args.days, intraday=args.intraday, limit=args.limit,
                   workers=args.workers, rate=args.rate, live_root=args.live_root,
                   end_date=args.end_date, index_kind=args.index_kind,
                   submissions_max_age_days=args.submissions_max_age_days)
    except (MissingUserAgentError, IsolationError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    log.info("T5 sync done in %ss: %s", meta["duration_seconds"],
             json.dumps(meta["counts"], default=str))
    if args.ar_days > 0:
        from insider_intel.live import argentina  # imports this module: keep it lazy
        try:
            ar = argentina.run(days=args.ar_days, rate=args.rate, workers=args.workers,
                               live_root=args.live_root)
            log.info("%s", argentina.summary_line(ar))
        except Exception:  # the Radar sync above already succeeded and is never rolled back
            log.exception("argentina watchlist step failed; previous argentina.json kept")
    if not args.no_superinvestors:
        from insider_intel.live import superinvestors
        try:
            si = superinvestors.run(live_root=args.live_root, rate=args.rate,
                                    workers=args.workers,
                                    submissions_max_age_hours=args.si_submissions_max_age_hours,
                                    figi_max_requests=args.si_figi_max_requests,
                                    use_figi=args.si_figi_max_requests > 0)
            log.info("%s", superinvestors.summary_line(si))
        except Exception:  # same isolation: the Radar sync is never rolled back
            log.exception("superinvestors step failed; previous superinvestors.json kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
