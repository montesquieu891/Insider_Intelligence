"""T7 — offline static export of the web MVP + the API payloads, ready for a CDN (Vercel).

Usage:
    python -m insider_intel.live.export_static --serving-dir data/live/serving \
        --web-dir web --out-dir dist

Output (``dist/`` is git-ignored and rebuilt from scratch on every run):
    index.html                 web/index.html with <meta name="insider-data-mode" content="static">
                               and relative asset paths (static/styles.css, static/app.js)
    static/                    every other file of web/ (app.js, styles.css, ...)
    data/health.json           == GET /health (age/status are recomputed in the browser)
    data/funnel.json           == GET /api/stats/funnel
    data/clusters.json         every cluster tier of the sync (items == GET /api/radar/clusters)
    data/singles.json          every large_single_buy (items == GET /api/radar/singles, any USD)
    data/companies/{cik}.json  == GET /api/companies/{cik}, one per issuer of the sync
    data/insiders/{cik}.json   == GET /api/insiders/{cik}, one per reporting owner of the sync
    data/research.json         == GET /api/research (frozen study 2016-2022, aggregates only; read
                               from the versioned src/insider_intel/api/research_2016_2022.json,
                               never from data/processed/)
    data/argentina.json        == GET /api/argentina (Argentina watchlist; ``no_data`` payload if
                               live/argentina.py has not run yet)
    data/superinvestors.json   == GET /api/superinvestors (curated 13F-HR managers, consensus and
                               the 13F x Form 4 cross with this sync; ``no_data`` before the
                               first live/superinvestors.py run)
    data/managers/{cik}.json   == GET /api/superinvestors/{cik}, one per manager with 13F data
    feed.xml                   == GET /feed.xml (Atom 1.0: primary clusters + recent 13F-HR;
                               links to ``PUBLIC_APP_URL`` if set, else to www.sec.gov)
    data/manifest.json         export metadata + the CIK lists (the SPA checks them first, so an
                               unknown CIK shows the empty state without a 404 in the console)
    vercel.json                cache + basic security headers
    (.vercel/ from a local ``vercel link --cwd dist`` is preserved across exports)

No network: it reads only ``--serving-dir`` and ``--web-dir``. The payloads come from the same
builders as ``insider_intel.api.app`` and are encoded like FastAPI does (pydantic JSON mode +
compact UTF-8 JSON), so the static site and the API share one contract.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
from pydantic import TypeAdapter

from insider_intel.api.app import (
    CLUSTER_TIERS,
    STALE_AFTER_HOURS,
    Store,
    _records,
    _sorted,
    argentina_payload,
    company_payload,
    feed_xml,
    funnel_payload,
    health_payload,
    insider_payload,
    manager13f_payload,
    research_payload,
    superinvestors_payload,
)
from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.live import LIVE_ROOT, superinvestors
from insider_intel.live.feed import FeedConfigError, app_url_from_env
from insider_intel.live.sync import SERVING_DIRNAME

log = logging.getLogger(__name__)

STATIC_MODE_META = '<meta name="insider-data-mode" content="static">'
EXPORT_MARKER = ".insider-intel-export"
# Local `vercel link --cwd dist` state: kept across exports (never generated, never deployed).
PRESERVED = frozenset({".vercel"})
# What `vercel link` leaves in a fresh dist/ (accepted as "ours" even without the marker).
VERCEL_LINK_FILES = frozenset({".vercel", ".env.local", ".gitignore"})
SCHEMA_VERSION = 1
CIK_RE = re.compile(r"^\d{10}$")
# web/index.html (served by FastAPI) -> dist/index.html (served from any static root)
ASSET_REWRITES = (('href="/static/', 'href="static/'), ('src="/static/', 'src="static/'))
REQUIRED_INDEX_SNIPPETS = ('<meta name="api-base" content="">', 'href="/static/styles.css"',
                           '<script type="module" src="/static/app.js">')

NO_CACHE = "no-cache, must-revalidate"
VERCEL_CONFIG: dict[str, Any] = {
    "cleanUrls": False,
    "trailingSlash": False,
    "headers": [
        {"source": "/(.*)", "headers": [
            {"key": "X-Content-Type-Options", "value": "nosniff"},
            {"key": "Referrer-Policy", "value": "no-referrer"},
            {"key": "X-Frame-Options", "value": "DENY"},
        ]},
        # Always revalidate the shell and the data so a visitor sees the latest sync.
        {"source": "/", "headers": [{"key": "Cache-Control", "value": NO_CACHE}]},
        {"source": "/index.html", "headers": [{"key": "Cache-Control", "value": NO_CACHE}]},
        {"source": "/data/(.*)", "headers": [{"key": "Cache-Control", "value": NO_CACHE}]},
        {"source": "/feed.xml", "headers": [
            {"key": "Content-Type", "value": "application/atom+xml; charset=utf-8"},
            {"key": "Cache-Control", "value": NO_CACHE}]},
        # Unbundled ES modules: short cache, then revalidate (a deploy is never half-cached
        # for more than a few minutes).
        {"source": "/static/(.*)", "headers": [
            {"key": "Cache-Control", "value": "public, max-age=300, must-revalidate"}]},
    ],
}


class ExportError(RuntimeError):
    """The export cannot run safely (no sync data, unexpected web/ shell, unsafe out dir)."""


@dataclass(frozen=True)
class ExportReport:
    out_dir: Path
    n_files: int
    total_bytes: int
    n_companies: int
    n_insiders: int
    n_clusters: int
    n_singles: int
    research_bytes: int
    argentina_transactions: int = 0
    superinvestors_managers: int = 0
    superinvestors_crosses: int = 0
    feed_entries: int = 0

    @property
    def total_mb(self) -> float:
        return self.total_bytes / 1_000_000


_ANY = TypeAdapter(Any)


def dumps(obj: Any) -> str:
    """Encode exactly like a FastAPI endpoint: pydantic JSON-mode serialization (datetimes as
    ``...Z``, dates as ``YYYY-MM-DD``) + Starlette's compact UTF-8 ``JSONResponse``."""
    return json.dumps(_ANY.dump_python(obj, mode="json"), ensure_ascii=False, allow_nan=False,
                      indent=None, separators=(",", ":"))


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def static_index(html: str) -> str:
    """web/index.html -> dist/index.html: static-mode marker + root-relative asset paths."""
    missing = [s for s in REQUIRED_INDEX_SNIPPETS if s not in html]
    if missing:
        raise ExportError(f"web/index.html is missing the expected snippets: {missing}")
    for old, new in ASSET_REWRITES:
        html = html.replace(old, new)
    api_meta = REQUIRED_INDEX_SNIPPETS[0]
    return html.replace(api_meta, f"{api_meta}\n  {STATIC_MODE_META}", 1)


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.abspath(p))


def _inside(child: Path, parent: Path) -> bool:
    c, p = _norm(child), _norm(parent)
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:  # different drives
        return False


def _check_out_dir(out_dir: Path, inputs: Sequence[Path], project_root: Path) -> None:
    # out_dir is wiped on every run: it must never contain (or live inside) an input, nor
    # contain the repository itself.
    for p in inputs:
        if _inside(p, out_dir) or _inside(out_dir, p):
            raise ExportError(f"--out-dir {out_dir} overlaps {p}")
    if _inside(project_root, out_dir):
        raise ExportError(f"--out-dir {out_dir} contains the repository {project_root}")
    if out_dir.exists():
        if not out_dir.is_dir():
            raise ExportError(f"--out-dir {out_dir} exists and is not a directory")
        names = {p.name for p in out_dir.iterdir()}
        if names and not (out_dir / EXPORT_MARKER).is_file() and not names <= VERCEL_LINK_FILES:
            raise ExportError(f"--out-dir {out_dir} is not empty and was not created by this "
                              "exporter; refusing to delete it")


def export(serving_dir: Path, web_dir: Path, out_dir: Path,
           now: datetime | None = None, app_url: str | None = None) -> ExportReport:
    serving_dir, web_dir, out_dir = Path(serving_dir), Path(web_dir), Path(out_dir)
    now = now or datetime.now(UTC)
    if not (web_dir / "index.html").is_file():
        raise ExportError(f"{web_dir / 'index.html'} not found")
    _check_out_dir(out_dir, [serving_dir, web_dir], PROJECT_ROOT)
    store = Store(serving_dir)
    if not store.load() or store.meta is None:
        raise ExportError(f"no sync data in {serving_dir}: run "
                          "`python -m insider_intel.live.sync --days 14 --intraday` first")
    meta, t = store.meta, store.tables
    index_html = static_index((web_dir / "index.html").read_text(encoding="utf-8"))

    # Build next to the target first: a failed export never leaves a half-written dist/.
    tmp = out_dir.with_name(out_dir.name + ".tmp-export")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    (tmp / EXPORT_MARKER).write_text("generated by insider_intel.live.export_static\n",
                                     encoding="utf-8")
    _write(tmp / "index.html", index_html)
    for src in sorted(web_dir.rglob("*")):
        if src.is_file() and src != web_dir / "index.html":
            dst = tmp / "static" / src.relative_to(web_dir)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)

    data = tmp / "data"
    _write(data / "health.json", dumps(health_payload(meta, now)))
    _write(data / "funnel.json", dumps(funnel_payload(meta, t)))
    clusters = _sorted(t["clusters"].filter(pl.col("tier").is_in(list(CLUSTER_TIERS))),
                       "trigger_acceptance_utc", "desc")
    singles = _sorted(t["clusters"].filter(pl.col("tier") == "large_single_buy"),
                      "trigger_acceptance_utc", "desc")
    _write(data / "clusters.json", dumps({"tiers": list(CLUSTER_TIERS), "total": clusters.height,
                                          "items": _records(clusters)}))
    _write(data / "singles.json", dumps({"total": singles.height, "items": _records(singles)}))
    research = research_payload()
    _write(data / "research.json", dumps(research))
    ar = argentina_payload(serving_dir, t)
    _write(data / "argentina.json", dumps(ar))
    si = superinvestors_payload(serving_dir, t)
    _write(data / "superinvestors.json", dumps(si))
    mgr_ciks = superinvestors.manager_ciks(serving_dir)
    for cik in mgr_ciks:
        _write(data / "managers" / f"{cik}.json", dumps(manager13f_payload(serving_dir, cik, t)))
    atom = feed_xml(serving_dir, t, app_url)
    _write(tmp / "feed.xml", atom)

    issuer_ciks = sorted(c for c in t["issuers"]["issuer_cik"].drop_nulls().to_list()
                         if CIK_RE.match(c))
    owner_ciks = sorted(c for c in t["insiders"]["owner_cik"].drop_nulls().to_list()
                        if CIK_RE.match(c))
    for cik in issuer_ciks:
        _write(data / "companies" / f"{cik}.json", dumps(company_payload(t, cik)))
    for cik in owner_ciks:
        _write(data / "insiders" / f"{cik}.json", dumps(insider_payload(t, cik)))
    _write(data / "manifest.json", dumps({
        "mode": "static", "schema_version": SCHEMA_VERSION,
        "exported_at_utc": now.isoformat(), "last_sync_utc": meta["synced_at_utc"],
        "window": meta["window"], "stale_after_hours": STALE_AFTER_HOURS,
        "issuer_ciks": issuer_ciks, "owner_ciks": owner_ciks, "manager_ciks": mgr_ciks,
        "datasets": {"research": {
            "file": "research.json", "schema_version": research["schema_version"],
            "source_report": research["study"]["source_report"]},
            "argentina": {"file": "argentina.json", "schema_version": ar["schema_version"],
                          "status": ar["status"], "generated_at_utc": ar["generated_at_utc"],
                          "window_days": ar["window_days"],
                          "n_transactions": len(ar["transactions"])},
            "superinvestors": {"file": "superinvestors.json",
                               "schema_version": si["schema_version"], "status": si["status"],
                               "generated_at_utc": si["generated_at_utc"],
                               "latest_period": si["latest_period"],
                               "n_managers": len(mgr_ciks), "n_crosses": si["n_crosses"]},
            "feed": {"file": "feed.xml", "format": "atom", "app_url": app_url}},
    }))
    _write(tmp / "vercel.json", json.dumps(VERCEL_CONFIG, indent=2) + "\n")

    # Replace dist/ by copy, not by renaming the folder: a directory rename right after a
    # delete is unreliable on Windows/OneDrive (sync clients and indexers hold handles).
    if out_dir.exists():
        for child in out_dir.iterdir():
            if child.name in PRESERVED:
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    shutil.copytree(tmp, out_dir, dirs_exist_ok=True)
    shutil.rmtree(tmp)
    files = [p for p in out_dir.rglob("*")
             if p.is_file() and p.relative_to(out_dir).parts[0] not in PRESERVED]
    return ExportReport(out_dir=out_dir, n_files=len(files),
                        total_bytes=sum(p.stat().st_size for p in files),
                        n_companies=len(issuer_ciks), n_insiders=len(owner_ciks),
                        n_clusters=clusters.height, n_singles=singles.height,
                        research_bytes=(out_dir / "data" / "research.json").stat().st_size,
                        argentina_transactions=len(ar["transactions"]),
                        superinvestors_managers=len(mgr_ciks),
                        superinvestors_crosses=si["n_crosses"],
                        feed_entries=atom.count("<entry>"))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.live.export_static",
                                description="T7 offline static export of web/ + API payloads.")
    p.add_argument("--serving-dir", type=Path, default=LIVE_ROOT / SERVING_DIRNAME)
    p.add_argument("--web-dir", type=Path, default=Path("web"))
    p.add_argument("--out-dir", type=Path, default=Path("dist"))
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        r = export(args.serving_dir, args.web_dir, args.out_dir, app_url=app_url_from_env())
    except (ExportError, FeedConfigError) as exc:
        log.error("%s", exc)
        return 2
    print(f"static export -> {r.out_dir}: {r.n_files} files, {r.total_mb:.2f} MB "
          f"({r.n_companies} companies, {r.n_insiders} insiders, {r.n_clusters} clusters, "
          f"{r.n_singles} single buys, research study {r.research_bytes / 1000:.1f} kB, "
          f"{r.argentina_transactions} Argentina rows, {r.superinvestors_managers} 13F managers, "
          f"{r.superinvestors_crosses} 13F x Form 4 crosses, feed {r.feed_entries} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
