"""Read-only REST API (T5) over the serving tables written by ``insider_intel.live.sync``.

Run locally:
    uvicorn insider_intel.api.app:app --reload --port 8000
    # T6 web MVP at http://localhost:8000/ (static files of ``web/`` under ``/static``)

Design:
- Read-only: only ``GET`` routes; tables are read with Polars from ``data/live/serving/``
  (override with ``INSIDER_INTEL_SERVING_DIR``) and reloaded when ``sync_meta.json`` changes.
- No scores: every item exposes the literal rule of its tier, its buyers, the evidence of each
  exclusion and the official SEC URLs. No market prices are served (EDGAR data only).
- T6: ``GET /`` serves ``web/index.html`` and ``/static`` serves ``web/`` (override with
  ``INSIDER_INTEL_WEB_DIR``). The SPA only calls the ``/api/*`` and ``/health`` routes, so it can
  be moved to another host (e.g. Vercel) without touching the API.
- T7: the payload builders (``health_payload``, ``funnel_payload``, ``company_payload``,
  ``insider_payload``) are module-level so ``insider_intel.live.export_static`` can write the
  same JSON contracts as static files for a CDN (Vercel) without running this server.
- CORS for local development and Vercel previews (``INSIDER_INTEL_CORS_ORIGINS`` adds origins,
  comma-separated).
- ``GET /api/research`` serves the aggregated results of the frozen in-sample study 2016-2022
  from the versioned ``research_2016_2022.json`` next to this module (copied literally from
  ``docs/t4b_empirical_results_2016_2022.md``). It never reads ``data/processed/`` or
  ``data/live/`` and holds no per-ticker price series, so it also works in CI and needs no sync.
- ``GET /api/argentina`` serves the independent Argentina watchlist collection
  (``serving/argentina.json`` written by ``insider_intel.live.argentina``). Before its first run
  it answers 200 with ``status = "no_data"`` and the 19 monitored issuers (never a 5xx).
- ``GET /api/superinvestors`` and ``GET /api/superinvestors/{manager_cik}`` serve the curated
  13F-HR collection (``serving/superinvestors.json`` + ``serving/managers/{cik}.json`` written by
  ``insider_intel.live.superinvestors``) plus the live cross with the active Radar sync
  (computed here, at serve time). ``no_data`` with 200 before the first 13F run.
- ``GET /feed.xml``: Atom 1.0 feed (latest primary clusters + recent 13F-HR updates), the same
  bytes as ``dist/feed.xml`` (``insider_intel.live.feed``).
- Radar filter ``superinvestors_only`` (default ``false``): keeps the issuers held in Q_curr by
  at least one curated manager. It is a view filter only: tiers and L0-L5 rules are unchanged.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import polars as pl
from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.live import LIVE_ROOT, argentina, feed, superinvestors
from insider_intel.live.sync import EDGAR_COMPANY_URL, SERVING_DIRNAME, SERVING_TABLES

DEFAULT_SERVING_DIR = LIVE_ROOT / SERVING_DIRNAME
DEFAULT_WEB_DIR = PROJECT_ROOT / "web"
STALE_AFTER_HOURS = 48
DEFAULT_CORS_ORIGINS = ("http://localhost:3000", "http://127.0.0.1:3000",
                        "http://localhost:5173", "http://127.0.0.1:5173")
VERCEL_ORIGIN_REGEX = r"https://[a-z0-9-]+\.vercel\.app"
CLUSTER_TIERS = ("primary_cluster", "watch_cluster_2", "flagged_identical_price")
CLUSTER_SORTS = ("trigger_acceptance_utc", "total_usd", "n_units", "last_tx_date")
SINGLE_SORTS = ("trigger_acceptance_utc", "total_usd", "last_tx_date")
# Versioned study dataset (aggregates only; see the module docstring).
RESEARCH_PATH = Path(__file__).with_name("research_2016_2022.json")


class Store:
    """Lazy, thread-safe cache of the serving tables keyed on ``sync_meta.json`` mtime."""

    def __init__(self, serving_dir: Path) -> None:
        self.dir = Path(serving_dir)
        self._lock = threading.Lock()
        self._stamp: float | None = None
        self.meta: dict[str, Any] | None = None
        self.tables: dict[str, pl.DataFrame] = {}

    def load(self) -> bool:
        meta_path = self.dir / "sync_meta.json"
        if not meta_path.is_file():
            return False
        stamp = meta_path.stat().st_mtime
        with self._lock:
            if stamp != self._stamp:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                tables = {t: pl.read_parquet(self.dir / f"{t}.parquet") for t in SERVING_TABLES}
                self.meta, self.tables, self._stamp = meta, tables, stamp
        return True

    def require(self) -> tuple[dict[str, Any], dict[str, pl.DataFrame]]:
        if not self.load() or self.meta is None:
            raise HTTPException(503, detail="No sync data yet: run "
                                            "`python -m insider_intel.live.sync --days 7` first.")
        return self.meta, self.tables


def _cik(raw: str) -> str:
    s = raw.strip()
    if not s.isdigit() or len(s) > 10:
        raise HTTPException(422, detail=f"CIK must be 1-10 digits, got {raw!r}")
    return s.zfill(10)


def _records(df: pl.DataFrame) -> list[dict[str, Any]]:
    return df.to_dicts()


def _page(df: pl.DataFrame, limit: int, offset: int) -> dict[str, Any]:
    return {"total": df.height, "limit": limit, "offset": offset,
            "items": _records(df.slice(offset, limit))}


def _search(df: pl.DataFrame, q: str | None) -> pl.DataFrame:
    if not q:
        return df
    needle = q.strip().lower()
    return df.filter(
        pl.col("ticker").fill_null("").str.to_lowercase().str.contains(needle, literal=True)
        | pl.col("issuer_name").fill_null("").str.to_lowercase().str.contains(needle, literal=True)
        | pl.col("edgar_name").fill_null("").str.to_lowercase().str.contains(needle, literal=True)
        | (pl.col("issuer_cik") == needle.zfill(10)))


def _days(df: pl.DataFrame, meta: dict[str, Any], days: int | None) -> pl.DataFrame:
    if days is None:
        return df
    ref = date.fromisoformat(meta["window"]["end"])
    return df.filter(pl.col("trigger_acceptance_date_et") > ref - timedelta(days=days))


def _cluster_filters(df: pl.DataFrame, meta: dict[str, Any], *, min_usd: float | None,
                     c_level_only: bool, days: int | None, q: str | None,
                     exclude_fpi: bool = False,
                     si_keys: tuple[set[str], set[str]] | None = None) -> pl.DataFrame:
    if si_keys is not None:  # superinvestors_only: issuer_cik, else ticker (as in app.js)
        ciks, tickers = si_keys
        df = df.filter(pl.col("issuer_cik").is_in(list(ciks))
                       | pl.col("ticker").fill_null("").str.to_uppercase()
                       .str.replace_all(r"[/.]", "-").is_in(list(tickers)))
    if min_usd is not None:
        df = df.filter(pl.col("total_usd") >= min_usd)
    if c_level_only:
        df = df.filter(pl.col("has_c_level"))
    if exclude_fpi:  # unknown FPI status (submissions unavailable) is kept, never guessed
        df = df.filter(~pl.col("is_fpi").fill_null(False))
    return _search(_days(df, meta, days), q)


def _sorted(df: pl.DataFrame, sort: str, order: str) -> pl.DataFrame:
    return df.sort([sort, "cluster_id"], descending=[order == "desc", False], nulls_last=True)


# ---- Payload builders: shared by the endpoints and the T7 static exporter ----------------
# (``insider_intel.live.export_static`` writes these exact payloads to JSON files, so the static
# site and the API can never drift apart.)


def health_payload(meta: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    synced = datetime.fromisoformat(meta["synced_at_utc"])
    age_h = ((now or datetime.now(UTC)) - synced).total_seconds() / 3600
    c = meta["counts"]
    return {
        "status": "stale" if age_h > STALE_AFTER_HOURS else "ok",
        "last_sync_utc": meta["synced_at_utc"], "last_sync_et": meta["synced_at_et"],
        "age_hours": round(age_h, 2), "duration_seconds": meta.get("duration_seconds"),
        "window": meta["window"],
        "daily_index": meta["daily_index"], "intraday_atom": meta["intraday_atom"],
        "filings_discovered": c["discovered"], "filings_inspected": c["inspected"],
        "filings_with_p": c["with_p"], "p_rows": c["p_rows"],
        "clean_rows": c["clean_rows"], "clusters": c["clusters"],
        "filing_failures": len(meta.get("filing_failures", [])),
        "parser": meta["parser"], "not_applied": meta["not_applied"],
    }


def funnel_payload(meta: dict[str, Any], t: dict[str, pl.DataFrame]) -> dict[str, Any]:
    f = t["funnel_stats"].sort("order")
    sections: dict[str, list[dict[str, Any]]] = {}
    for r in _records(f):
        sections.setdefault(r.pop("section"), []).append(r)
    c = meta["counts"]
    raw_p, clean = c["p_rows"], c["clean_rows"]
    return {
        "window": meta["window"],
        "headline": {
            "form4_inspected": c["inspected"], "form4_with_p": c["with_p"],
            "p_rows_raw": raw_p, "p_rows_clean": clean,
            "p_rows_filtered": raw_p - clean,
            "noise_filtered_pct": round(100 * (raw_p - clean) / raw_p, 1) if raw_p else None,
            "clusters": c["clusters"],
        },
        "sections": sections,
        "rules": meta["rules"], "not_applied": meta["not_applied"],
    }


def company_payload(t: dict[str, pl.DataFrame], cik: str) -> dict[str, Any] | None:
    """Dossier of a 10-digit issuer CIK, or ``None`` if it has no P rows in the window."""
    issuer = t["issuers"].filter(pl.col("issuer_cik") == cik)
    if issuer.is_empty():
        return None
    tx = t["transactions"].filter(pl.col("issuer_cik") == cik).sort(
        ["acceptance_datetime_utc", "accession_number", "line_number"], descending=True)
    return {
        "issuer": _records(issuer)[0],
        "clusters": _records(t["clusters"].filter(pl.col("issuer_cik") == cik)),
        "clean_purchases": _records(tx.filter(pl.col("passed_l5_clean"))),
        "excluded_purchases": _records(tx.filter(~pl.col("passed_l5_clean"))),
        "sec_links": {"edgar_company_form4": EDGAR_COMPANY_URL.format(cik=cik),
                      "submissions_json": f"https://data.sec.gov/submissions/CIK{cik}.json"},
    }


def insider_payload(t: dict[str, pl.DataFrame], cik: str) -> dict[str, Any] | None:
    """Profile of a 10-digit reporting-owner CIK, or ``None`` if it has no P rows."""
    prof = t["insiders"].filter(pl.col("owner_cik") == cik)
    if prof.is_empty():
        return None
    tx = t["transactions"].filter(pl.col("owner_ciks").list.contains(cik)).sort(
        ["acceptance_datetime_utc", "accession_number", "line_number"], descending=True)
    return {
        "insider": _records(prof)[0],
        "clean_purchases": _records(tx.filter(pl.col("passed_l5_clean"))),
        "excluded_purchases": _records(tx.filter(~pl.col("passed_l5_clean"))),
        "sec_links": {"edgar_owner_filings": EDGAR_COMPANY_URL.format(cik=cik)},
    }


@lru_cache(maxsize=1)
def _research() -> dict[str, Any]:
    return json.loads(RESEARCH_PATH.read_text(encoding="utf-8"))


def research_payload() -> dict[str, Any]:
    """The frozen 2016-2022 study (``GET /api/research``): independent of any sync."""
    return copy.deepcopy(_research())


def argentina_payload(serving_dir: Path, t: dict[str, pl.DataFrame] | None
                      ) -> dict[str, Any]:
    """``GET /api/argentina`` (== ``dist/data/argentina.json``): the Argentina watchlist +
    ``has_dossier`` per issuer, true only if the active Radar sync has a dossier for it."""
    dossier: set[str] = set()
    if t and "issuers" in t:
        dossier = set(t["issuers"]["issuer_cik"].drop_nulls().to_list())
    return argentina.serve_payload(serving_dir, dossier)


def superinvestors_payload(serving_dir: Path, t: dict[str, pl.DataFrame] | None
                          ) -> dict[str, Any]:
    """``GET /api/superinvestors`` (== ``dist/data/superinvestors.json``)."""
    return superinvestors.serve_payload(serving_dir, t)


def manager13f_payload(serving_dir: Path, cik: str, t: dict[str, pl.DataFrame] | None
                       ) -> dict[str, Any] | None:
    """``GET /api/superinvestors/{cik}`` (== ``dist/data/managers/{cik}.json``) or ``None``."""
    return superinvestors.serve_manager(serving_dir, cik, t)


def feed_xml(serving_dir: Path, t: dict[str, pl.DataFrame] | None,
             app_url: str | None) -> str:
    """``GET /feed.xml`` (== ``dist/feed.xml``)."""
    clusters = _records(t["clusters"]) if t and "clusters" in t else []
    return feed.build_feed(clusters, superinvestors.load_payload(serving_dir), app_url)


def create_app(serving_dir: Path | None = None, web_dir: Path | None = None) -> FastAPI:
    serving = Path(serving_dir or os.environ.get("INSIDER_INTEL_SERVING_DIR")
                   or DEFAULT_SERVING_DIR)
    web = Path(web_dir or os.environ.get("INSIDER_INTEL_WEB_DIR") or DEFAULT_WEB_DIR)
    store = Store(serving)
    app = FastAPI(title="Insider Intelligence — T5 live API",
                  version="0.2.0",
                  description="Read-only, rule-based view of current SEC Form 4 open-market "
                              "purchases (EDGAR data only, no scores, no market prices).")
    extra = [o.strip() for o in os.environ.get("INSIDER_INTEL_CORS_ORIGINS", "").split(",")
             if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=[*DEFAULT_CORS_ORIGINS, *extra],
                       allow_origin_regex=VERCEL_ORIGIN_REGEX, allow_methods=["GET"],
                       allow_headers=["*"])
    app.state.store = store

    @app.get("/health")
    def health() -> dict[str, Any]:
        if not store.load() or store.meta is None:
            return {"status": "no_data", "serving_dir": str(serving)}
        return health_payload(store.meta)

    @app.get("/api/stats/funnel")
    def funnel() -> dict[str, Any]:
        meta, t = store.require()
        return funnel_payload(meta, t)

    @app.get("/api/radar/clusters")
    def radar_clusters(
        tier: Annotated[list[Literal[CLUSTER_TIERS]] | None,  # type: ignore[valid-type]
                        Query()] = None,
        min_usd: float | None = Query(None, ge=0),
        c_level_only: bool = False,
        days: int | None = Query(None, ge=1, le=366),
        q: str | None = Query(None, max_length=100),
        exclude_fpi: bool = False,
        superinvestors_only: bool = False,
        sort: Literal[CLUSTER_SORTS] = "trigger_acceptance_utc",  # type: ignore[valid-type]
        order: Literal["asc", "desc"] = "desc",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict[str, Any]:
        meta, t = store.require()
        tiers = tier or list(CLUSTER_TIERS)
        df = t["clusters"].filter(pl.col("tier").is_in(tiers))
        df = _cluster_filters(df, meta, min_usd=min_usd, c_level_only=c_level_only, days=days,
                              q=q, exclude_fpi=exclude_fpi,
                              si_keys=superinvestors.superinvestor_keys(serving)
                              if superinvestors_only else None)
        return {"tiers": tiers, **_page(_sorted(df, sort, order), limit, offset)}

    @app.get("/api/radar/singles")
    def radar_singles(
        min_usd: float = Query(100_000.0, ge=0),
        c_level_only: bool = False,
        days: int | None = Query(None, ge=1, le=366),
        q: str | None = Query(None, max_length=100),
        exclude_fpi: bool = False,
        superinvestors_only: bool = False,
        sort: Literal[SINGLE_SORTS] = "trigger_acceptance_utc",  # type: ignore[valid-type]
        order: Literal["asc", "desc"] = "desc",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict[str, Any]:
        meta, t = store.require()
        df = t["clusters"].filter(pl.col("tier") == "large_single_buy")
        df = _cluster_filters(df, meta, min_usd=min_usd, c_level_only=c_level_only, days=days,
                              q=q, exclude_fpi=exclude_fpi,
                              si_keys=superinvestors.superinvestor_keys(serving)
                              if superinvestors_only else None)
        return _page(_sorted(df, sort, order), limit, offset)

    @app.get("/api/companies/{issuer_cik}")
    def company(issuer_cik: str = PathParam(..., max_length=10)) -> dict[str, Any]:
        _, t = store.require()
        cik = _cik(issuer_cik)
        payload = company_payload(t, cik)
        if payload is None:
            raise HTTPException(404, detail=f"issuer {cik} has no Form 4 P rows in the window")
        return payload

    @app.get("/api/insiders/{owner_cik}")
    def insider(owner_cik: str = PathParam(..., max_length=10)) -> dict[str, Any]:
        _, t = store.require()
        cik = _cik(owner_cik)
        payload = insider_payload(t, cik)
        if payload is None:
            raise HTTPException(404, detail=f"insider {cik} has no Form 4 P rows in the window")
        return payload

    @app.get("/api/research")
    def research() -> dict[str, Any]:
        return research_payload()

    @app.get("/api/argentina")
    def argentina_watchlist() -> dict[str, Any]:
        loaded = store.load() and store.meta is not None
        return argentina_payload(serving, store.tables if loaded else None)

    def _tables() -> dict[str, pl.DataFrame] | None:
        return store.tables if store.load() and store.meta is not None else None

    @app.get("/api/superinvestors")
    def superinvestors_collection() -> dict[str, Any]:
        return superinvestors_payload(serving, _tables())

    @app.get("/api/superinvestors/{manager_cik}")
    def superinvestor(manager_cik: str = PathParam(..., max_length=10)) -> dict[str, Any]:
        cik = _cik(manager_cik)
        payload = manager13f_payload(serving, cik, _tables())
        if payload is None:
            raise HTTPException(404, detail=f"manager {cik} is not a curated 13F filer with data")
        return payload

    @app.get("/feed.xml", include_in_schema=False)
    def atom_feed() -> Response:
        try:
            app_url = feed.app_url_from_env()
        except feed.FeedConfigError:
            app_url = None
        return Response(feed_xml(serving, _tables(), app_url),
                        media_type="application/atom+xml; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})

    # ---- T6 web MVP (static SPA; registered after /api/* and /health) ----------------------
    if (web / "index.html").is_file():
        app.mount("/static", StaticFiles(directory=web), name="static")

        @app.middleware("http")
        async def revalidate_static(request: Any, call_next: Any) -> Any:
            # Unbundled ES modules: always revalidate (ETag) so a deploy is never half-cached.
            response = await call_next(request)
            if request.url.path.startswith("/static/"):
                response.headers["Cache-Control"] = "no-cache"
            return response

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(web / "index.html", media_type="text/html",
                                headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
