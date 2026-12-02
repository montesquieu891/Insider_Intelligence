"""T5 — live incremental SEC EDGAR monitor, isolated in ``data/live/``.

Everything this package downloads or derives lives under ``LIVE_ROOT`` (git-ignored). It never
writes to the research stores (``data/raw/``, ``data/processed/``), and the research pipeline
(``lakehouse/``, ``quant/``, ``market/``) never reads ``data/live/``: current filings are holdout
by date and must not feed returns, thresholds or protocol amendments (CLAUDE.md §2).
"""

from __future__ import annotations

import os
from pathlib import Path

from insider_intel.edgar.client import PROJECT_ROOT

LIVE_ROOT = PROJECT_ROOT / "data" / "live"
RESEARCH_DIRS = (PROJECT_ROOT / "data" / "raw", PROJECT_ROOT / "data" / "processed",
                 PROJECT_ROOT / "data" / "golden")


class IsolationError(ValueError):
    """A T5 output path overlaps a research data directory."""


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.abspath(p))


def check_live_root(root: Path) -> Path:
    """Return ``root`` if it is disjoint from every research data directory, else raise."""
    r = _norm(root)
    for d in RESEARCH_DIRS:
        rd = _norm(d)
        try:
            common = os.path.commonpath([r, rd])
        except ValueError:  # different drives on Windows: disjoint by construction
            continue
        if common in (r, rd):
            raise IsolationError(f"T5 output root {root} overlaps research directory {d}")
    return Path(root)
