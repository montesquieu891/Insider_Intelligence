"""Atom 1.0 feed: latest Radar primary clusters + recent 13F-HR updates of the Superinvestors.

Served as ``GET /feed.xml`` by the API and written as ``dist/feed.xml`` by the static export
(same builder, same bytes). Deterministic: the feed ``updated`` is the newest entry, never the
wall clock. Links go only to ``PUBLIC_APP_URL`` (optional, https) and to ``www.sec.gov``; every
text node is escaped by the XML serializer. No scores and no performance claims.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

ATOM_NS = "http://www.w3.org/2005/Atom"
FEED_ID = "urn:insider-intel:feed"
FEED_TITLE = "Insider Intelligence — clusters primarios (Form 4) y 13F de Superinvestors"
FEED_SUBTITLE = ("Reglas publicadas sobre filings de SEC EDGAR. Sin scores ni promesas de "
                 "rendimiento; no es una recomendación de inversión.")
MAX_CLUSTERS = 40
MAX_13F = 60
EPOCH = "1970-01-01T00:00:00Z"


class FeedConfigError(ValueError):
    """``PUBLIC_APP_URL`` is not an https URL."""


def app_url_from_env() -> str | None:
    raw = (os.environ.get("PUBLIC_APP_URL") or "").strip()
    if not raw:
        return None
    u = urlparse(raw)
    if u.scheme != "https" or not u.netloc:
        raise FeedConfigError("PUBLIC_APP_URL must be an https:// URL")
    return raw.rstrip("/")


def _sec(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).hostname or ""
    return url if url.startswith("https://") and host in ("www.sec.gov", "data.sec.gov") \
        else None


def _iso(v: Any) -> str | None:
    """datetime / ISO string -> RFC 3339 UTC (``...Z``)."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        dt = v
    else:
        s = str(v).replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usd(x: float | None) -> str:
    if x is None:
        return "—"
    a = abs(x)
    if a >= 1e9:
        return f"US${x / 1e9:.2f}B"
    if a >= 1e6:
        return f"US${x / 1e6:.2f}M"
    if a >= 1e3:
        return f"US${x / 1e3:.1f}k"
    return f"US${x:,.0f}"


def cluster_entries(clusters: Sequence[dict[str, Any]], app_url: str | None
                    ) -> list[dict[str, Any]]:
    out = []
    prim = [c for c in clusters if c.get("tier") == "primary_cluster"]
    prim.sort(key=lambda c: (_iso(c.get("trigger_acceptance_utc")) or "", c["cluster_id"]),
              reverse=True)
    for c in prim[:MAX_CLUSTERS]:
        sec = _sec(c.get("trigger_sec_url"))
        alt = f"{app_url}/#/company/{c['issuer_cik']}" if app_url else sec
        buyers = ", ".join((c.get("buyer_names") or [])[:4])
        out.append({
            "id": f"urn:insider-intel:cluster:{c['cluster_id']}",
            "title": (f"Cluster primario · {c.get('ticker') or c.get('issuer_name')} · "
                      f"{_usd(c.get('total_usd'))} · {c.get('n_units_ge_10k')} compradores"),
            "updated": _iso(c.get("trigger_acceptance_utc")) or EPOCH,
            "alternate": alt, "related": sec if alt != sec else None,
            "category": "primary_cluster",
            "summary": (f"{c.get('edgar_name') or c.get('issuer_name')}: compras P limpias "
                        f"(L5) de {buyers or 'insiders'} entre {c.get('first_tx_date')} y "
                        f"{c.get('last_tx_date')}; publicado {c.get('trigger_acceptance_et')} "
                        f"({c.get('entry_window_label')}). Regla: {c.get('tier_rule')}."),
        })
    return out


def thirteenf_entries(si: dict[str, Any], app_url: str | None) -> list[dict[str, Any]]:
    out = []
    for f in (si.get("filings_recent") or [])[:MAX_13F]:
        sec = _sec(f.get("sec_url"))
        alt = f"{app_url}/#/superinvestors/{f['manager_cik']}" if app_url else sec
        k = f.get("counts") or {}
        amend = f" ({f['amendment_type']})" if f.get("amendment_type") else ""
        out.append({
            "id": f"urn:insider-intel:13f:{f['accession']}",
            "title": f"{f['form']}{amend} · {f['display_name']} · período {f['period']}",
            "updated": _iso(f.get("acceptance_utc")) or (f"{f['filing_date']}T00:00:00Z"
                                                         if f.get("filing_date") else EPOCH),
            "alternate": alt, "related": sec if alt != sec else None,
            "category": "13f",
            "summary": (f"Cartera 13F declarada {_usd(f.get('value_usd'))} en "
                        f"{f.get('n_positions')} posiciones al {f['period']}: "
                        f"{k.get('NEW', 0)} nuevas, {k.get('ADD', 0)} aumentos, "
                        f"{k.get('REDUCE', 0)} reducciones, {k.get('SOLD_OUT', 0)} salidas "
                        "vs. el trimestre anterior. El 13F se presenta hasta 45 días después "
                        "del cierre y sólo incluye posiciones largas en valores 13(f)."),
        })
    return out


def build_feed(clusters: Sequence[dict[str, Any]], si: dict[str, Any],
               app_url: str | None = None) -> str:
    entries = cluster_entries(clusters, app_url) + thirteenf_entries(si, app_url)
    entries.sort(key=lambda e: (e["updated"], e["id"]), reverse=True)
    ET.register_namespace("", ATOM_NS)

    def el(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
        e = ET.SubElement(parent, f"{{{ATOM_NS}}}{tag}", attrs)
        if text is not None:
            e.text = text
        return e

    feed = ET.Element(f"{{{ATOM_NS}}}feed", {"{http://www.w3.org/XML/1998/namespace}lang": "es"})
    el(feed, "id", f"{app_url}/feed.xml" if app_url else FEED_ID)
    el(feed, "title", FEED_TITLE)
    el(feed, "subtitle", FEED_SUBTITLE)
    el(feed, "updated", entries[0]["updated"] if entries else EPOCH)
    author = el(feed, "author")
    el(author, "name", "Insider Intelligence")
    if app_url:
        el(feed, "link", rel="self", type="application/atom+xml", href=f"{app_url}/feed.xml")
        el(feed, "link", rel="alternate", type="text/html", href=f"{app_url}/")
    else:
        el(feed, "link", rel="alternate", type="text/html",
           href="https://www.sec.gov/edgar/search/")
    el(feed, "generator", "insider_intel.live.feed")
    for e in entries:
        entry = el(feed, "entry")
        el(entry, "id", e["id"])
        el(entry, "title", e["title"])
        el(entry, "updated", e["updated"])
        if e["alternate"]:
            el(entry, "link", rel="alternate", href=e["alternate"])
        if e["related"]:
            el(entry, "link", rel="related", href=e["related"])
        el(entry, "category", term=e["category"])
        el(entry, "summary", e["summary"], type="text")
    ET.indent(feed, space=" ")
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            + ET.tostring(feed, encoding="unicode") + "\n")
