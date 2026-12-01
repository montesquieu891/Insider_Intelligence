"""Structured data-quality events shared by all parsers (CLAUDE.md §6: zero silent errors)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Severity = Literal["info", "warning", "error"]


@dataclass(frozen=True)
class QualityEvent:
    accession_number: str | None
    severity: Severity
    code: str
    field: str | None
    message: str
