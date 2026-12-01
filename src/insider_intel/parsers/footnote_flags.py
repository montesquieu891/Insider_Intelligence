"""Deterministic footnote/remarks flags, rules v3 (no ML).

Scopes (CLAUDE.md §4.3):
- Purchase-nature flags (``10b5_1``, ``weighted_avg`` + price range,
  ``private_placement_or_offering``, ``automated_plan``, ``units_or_nav``) are evaluated ONLY
  on footnotes referenced from transaction elements. Footnotes referenced from
  ``<postTransactionAmounts>`` describe the resulting holding (DRIP shares, RSUs, aggregated
  accounts) and would create false positives on the purchase itself. Single exception (v3):
  ``directed share program`` / ``initial public offering`` in a post-holding footnote also set
  ``private_placement_or_offering`` (IPO allocations documented only there).
- Reporter/filing flags (``no_discretion``, ``amendment_reason``) are evaluated on transaction
  + post-holding footnotes + ``<remarks>``: they describe who reports or why the filing was
  amended, independently of which element the footnote is anchored to.
  ``amendment_reason`` only fires on 4/A filings.

Every flag keeps the literal evidence (scope, source, match, text) for human audit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Literal

# v2: Rule 16a-3(g) -> fn_mentions_automated_plan.
# v3 (docs/pilot_identical_price_inspection.md): "rights offering", "securities purchase
#     agreement" -> private_placement_or_offering; "directed share program" / "initial public
#     offering" also read from post-holding footnotes (Beyond Meat); "share ownership plan",
#     "stock purchase plan", "reinvestment of dividends" -> automated_plan.
RULES_VERSION = "v3"

Scope = Literal["transaction", "post_holding", "remarks"]

# Matches "10b5-1", "10b-5-1", "10b5 - 1"; deliberately NOT bare "Rule 10b5" / "10b-5"
# (anti-fraud rule) nor "10b5-2".
RE_10B5_1 = re.compile(r"\b10\s*b\s*-?\s*5\s*-\s*1\b", re.I)
RE_WEIGHTED_AVG = re.compile(r"\bweighted[\s-]+average\b", re.I)
RE_PRIVATE_OR_OFFERING = re.compile(
    r"private\s+placement|private\s+purchase|subscription\s+agreement|"
    r"initial\s+public\s+offering|public\s+offering|directed\s+share|"
    r"rights\s+offering|securities\s+purchase\s+agreement",  # v3 (Summit, Lyra)
    re.I,
)
# v3: the ONLY purchase-nature phrasings also read from post-holding footnotes. They state how
# the reported shares were obtained (IPO allocation), not what the resulting holding contains,
# e.g. Beyond Meat: "Represents shares acquired pursuant to a directed share program in
# connection with the Issuer's initial public offering". DRIP / 10b5-1 / RSU / plan wording in
# post-holding footnotes stays ignored for purchase-nature flags.
RE_OFFERING_POST_HOLDING = re.compile(
    r"directed\s+share\s+program|initial\s+public\s+offering", re.I)
RE_AUTOMATED_PLAN = re.compile(
    r"payroll\s+deduction|deferred\s+compensation|employee\s+stock\s+purchase|\bespp\b|"
    r"401\s*\(k\)|long[\s-]+term\s+incentive\s+plan|\bltip\b|dividend\s+reinvestment|\bdrip\b|"
    # v3: Farmers National, Mid Penn ("Director Stock Purchase Plan"), Simon Property
    r"share\s+ownership\s+plan|stock\s+purchase\s+plan|reinvestment\s+of\s+dividends|"
    # Rule 16a-3(g)(2)/(4): execution date deemed by the plan, not chosen by the insider
    # (ACNB in docs/smoke_l4_inspection.md). Tolerates "16a-3 (g)", "16a 3(g)", "16a-3( g )".
    r"\b16\s*a\s*-?\s*3\s*\(\s*g\s*\)",
    re.I,
)
RE_NO_DISCRETION = re.compile(
    r"does\s+not\s+exercise\s+investment\s+discretion|"
    r"does\s+not\s+participate\s+in\s+investment\s+decisions|"
    r"no\s+investment\s+discretion|not\s+the\s+reporting\s+person",
    re.I,
)
RE_UNITS = re.compile(r"\bunits?\b", re.I)
RE_UNIT_COMPANION = re.compile(r"\bwarrants?\b|\bunit\s+consists\s+of\b", re.I)
RE_NAV = re.compile(r"net\s+asset\s+value|\bnav\b", re.I)
RE_AMENDMENT_REASON = re.compile(
    r"\bamend(?:ed|ment|s|ing)?\b|\bcorrect(?:ed|s|ion|ly|ing)?\b|\brestat(?:e|ed|es|ement)\b|"
    r"updated\s+to\s+reflect|\binadvertent(?:ly)?\b|\berror\b|\bmistaken(?:ly)?\b|"
    r"\boriginally\s+(?:reported|filed)\b|\bpreviously\s+(?:reported|filed)\b|\bomitted\b",
    re.I,
)
# "$1.51 to $1.55", "$2.14 - $2.25", "$10.00 through $10.50", "$1.51 and $1.55".
_NUM = r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d*\.\d+|\d+)"
_EN_DASH = chr(0x2013)
RE_PRICE_RANGE = re.compile(
    _NUM + r"\s*(?:to|-|" + _EN_DASH + r"|through|and)\s*" + _NUM, re.I
)

PURCHASE_FLAGS = (
    "fn_mentions_10b5_1",
    "fn_mentions_weighted_avg",
    "fn_mentions_private_placement_or_offering",
    "fn_mentions_automated_plan",
    "fn_mentions_units_or_nav",
)
REPORTER_FLAGS = ("fn_mentions_no_discretion", "fn_mentions_amendment_reason")
ALL_FLAGS = PURCHASE_FLAGS + REPORTER_FLAGS


@dataclass(frozen=True)
class Evidence:
    flag: str
    scope: Scope
    source: str  # footnote id (e.g. "F1") or "remarks"
    matched: str
    text: str


@dataclass
class FootnoteFlags:
    rules_version: str = RULES_VERSION
    fn_mentions_10b5_1: bool = False
    fn_mentions_weighted_avg: bool = False
    price_range_low: Decimal | None = None
    price_range_high: Decimal | None = None
    fn_mentions_private_placement_or_offering: bool = False
    fn_mentions_automated_plan: bool = False
    fn_mentions_no_discretion: bool = False
    fn_mentions_units_or_nav: bool = False
    fn_mentions_amendment_reason: bool = False
    amendment_reason_texts: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


def _dec(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def extract_price_range(text: str) -> tuple[Decimal, Decimal] | None:
    """First "$X to $Y" range with X <= Y, else None."""
    for m in RE_PRICE_RANGE.finditer(text):
        lo, hi = _dec(m.group(1)), _dec(m.group(2))
        if lo is not None and hi is not None and lo <= hi:
            return lo, hi
    return None


def _units_or_nav(text: str) -> str | None:
    if (u := RE_UNITS.search(text)) and (c := RE_UNIT_COMPANION.search(text)):
        return f"{u.group(0)} + {c.group(0)}"
    if m := RE_NAV.search(text):
        return m.group(0)
    return None


def compute_flags(
    transaction_footnotes: Sequence[tuple[str, str]],
    post_holding_footnotes: Sequence[tuple[str, str]],
    remarks: str | None,
    document_type: str | None,
) -> FootnoteFlags:
    """Footnotes are [(footnote_id, unescaped_text), ...] attached to one transaction."""
    flags = FootnoteFlags()

    def hit(name: str, scope: Scope, src: str, matched: str, text: str) -> None:
        setattr(flags, name, True)
        flags.evidence.append(Evidence(name, scope, src, matched, text))

    tx_sources: list[tuple[Scope, str, str]] = [
        ("transaction", fid, txt) for fid, txt in transaction_footnotes if txt
    ]
    all_sources: list[tuple[Scope, str, str]] = tx_sources + [
        ("post_holding", fid, txt) for fid, txt in post_holding_footnotes if txt
    ]
    if remarks:
        all_sources.append(("remarks", "remarks", remarks))

    for scope, src, text in tx_sources:
        if m := RE_10B5_1.search(text):
            hit("fn_mentions_10b5_1", scope, src, m.group(0), text)
        if m := RE_WEIGHTED_AVG.search(text):
            hit("fn_mentions_weighted_avg", scope, src, m.group(0), text)
            # Range only from weighted-average texts (avoid "$0.001 per share" amounts).
            if flags.price_range_low is None and (rng := extract_price_range(text)):
                flags.price_range_low, flags.price_range_high = rng
        if m := RE_PRIVATE_OR_OFFERING.search(text):
            hit("fn_mentions_private_placement_or_offering", scope, src, m.group(0), text)
        if m := RE_AUTOMATED_PLAN.search(text):
            hit("fn_mentions_automated_plan", scope, src, m.group(0), text)
        if matched := _units_or_nav(text):
            hit("fn_mentions_units_or_nav", scope, src, matched, text)

    for fid, text in post_holding_footnotes:
        if text and (m := RE_OFFERING_POST_HOLDING.search(text)):
            hit("fn_mentions_private_placement_or_offering", "post_holding", fid, m.group(0),
                text)

    is_amendment = (document_type or "").upper().endswith("/A")
    seen_amend: set[str] = set()
    for scope, src, text in all_sources:
        if m := RE_NO_DISCRETION.search(text):
            hit("fn_mentions_no_discretion", scope, src, m.group(0), text)
        if is_amendment and (m := RE_AMENDMENT_REASON.search(text)):
            hit("fn_mentions_amendment_reason", scope, src, m.group(0), text)
            if text not in seen_amend:
                seen_amend.add(text)
                flags.amendment_reason_texts.append(text)
    return flags
