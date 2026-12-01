"""Offline classification of why a primary event has no executable price (feeds the Shumway
bounds of protocol §6.2). Reads only the cached ``data/raw/submissions/CIK{cik}.json``.

Labels, around ``terminal_event_date`` (window [-180, +60] days):
- ``likely_ma_or_buyout``: a merger / tender-offer form in the window (DEFM14A, PREM14A,
  SC TO-T, SC 13E3, SC 14D9, S-4, 425, F-4, incl. amendments).
- ``no_ma_filing_detected_potential_distress``: an exit (Form 25 / 15) without any M&A form in
  the window, or partial price coverage after a restructuring (``missing_dates_partial``:
  CRC, Expand Energy 2019, Gulfport). ``submissions`` only lists form TYPES: the text of an
  8-K Item 1.03 (bankruptcy) is not read, so this label means "no M&A filing detected", not a
  confirmed bankruptcy.
- ``other_or_unclassified``: no terminal event date, or the window lies outside
  ``filings.recent``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.edgar.client import DEFAULT_CACHE_ROOT
from insider_intel.market.edgar_master import DEFAULT_OUT as MASTER_PATH
from insider_intel.market.edgar_master import submissions_relpath

MA_FORMS = frozenset({"DEFM14A", "PREM14A", "SC TO-T", "SC 13E3", "SC 14D9", "S-4", "425",
                      "F-4", "DEFM14C", "PREM14C"})
WINDOW_BEFORE, WINDOW_AFTER = timedelta(days=180), timedelta(days=60)
LABELS = ("likely_ma_or_buyout", "no_ma_filing_detected_potential_distress",
          "other_or_unclassified")


def _base_form(f: str) -> str:
    f = f.strip().upper()
    return f[:-2] if f.endswith("/A") else f


def classify_exit(forms: Iterable[tuple[str, date | None]], terminal_event_date: date | None,
                  validation_status: str | None, recent_oldest: date | None = None
                  ) -> tuple[str, str, list[str]]:
    """-> (label, reason, M&A forms found in the window)."""
    if terminal_event_date is None:
        if validation_status == "missing_dates_partial":
            return LABELS[1], "partial_coverage_post_restructuring", []
        return LABELS[2], "no_terminal_event_date", []
    lo, hi = terminal_event_date - WINDOW_BEFORE, terminal_event_date + WINDOW_AFTER
    ma = sorted({f.strip().upper() for f, d in forms
                 if d is not None and lo <= d <= hi and _base_form(f) in MA_FORMS})
    if ma:
        return LABELS[0], "ma_form_in_window", ma
    if validation_status == "missing_dates_partial":
        return LABELS[1], "partial_coverage_post_restructuring", []
    if recent_oldest is not None and recent_oldest > hi:
        return LABELS[2], "window_outside_filings_recent", []
    return LABELS[1], "exit_filing_without_ma", []


def read_forms(cik: str, cache_root: Path = DEFAULT_CACHE_ROOT) -> list[tuple[str, date | None]]:
    p = cache_root / submissions_relpath(cik)
    if not p.is_file():
        return []
    rec = (json.loads(p.read_bytes()).get("filings") or {}).get("recent") or {}
    out = []
    for f, d in zip(rec.get("form") or [], rec.get("filingDate") or [], strict=False):
        try:
            out.append((f or "", date.fromisoformat(d[:10]) if d else None))
        except ValueError:
            out.append((f or "", None))
    return out


AUDIT_SCHEMA = {"event_id": pl.Utf8, "issuer_cik": pl.Utf8, "issuer_name": pl.Utf8,
                "validation_status": pl.Utf8, "terminal_event_date": pl.Date,
                "is_terminal_delisted": pl.Boolean, "exit_label": pl.Utf8,
                "exit_reason": pl.Utf8, "ma_forms": pl.List(pl.Utf8),
                "acceptance_date_et": pl.Date, "total_usd": pl.Float64}


def audit_events(events: pl.DataFrame, *, master_path: Path = MASTER_PATH,
                 cache_root: Path = DEFAULT_CACHE_ROOT) -> pl.DataFrame:
    master = {r["issuer_cik"]: r for r in pl.read_parquet(master_path).iter_rows(named=True)}
    forms_cache: dict[str, list[tuple[str, date | None]]] = {}
    out: list[dict[str, Any]] = []
    for e in events.iter_rows(named=True):
        cik = e["issuer_cik"]
        m = master.get(cik, {})
        if cik not in forms_cache:
            forms_cache[cik] = read_forms(cik, cache_root)
        label, reason, ma = classify_exit(forms_cache[cik], m.get("terminal_event_date"),
                                          e.get("validation_status"),
                                          m.get("recent_oldest_filing_date"))
        out.append({"event_id": e["event_id"], "issuer_cik": cik,
                    "issuer_name": m.get("edgar_name"),
                    "validation_status": e.get("validation_status"),
                    "terminal_event_date": m.get("terminal_event_date"),
                    "is_terminal_delisted": m.get("is_terminal_delisted"),
                    "exit_label": label, "exit_reason": reason, "ma_forms": ma,
                    "acceptance_date_et": e.get("acceptance_date_et"),
                    "total_usd": e.get("total_usd")})
    return pl.DataFrame(out, schema=AUDIT_SCHEMA)
