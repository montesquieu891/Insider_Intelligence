"""Deterministic common-equity classifier for the raw Form 4 ``securityTitle`` (Amendment 03a).

Lives in ``market/`` (not ``parsers/``) so the frozen parser baseline (``t2-prereg-baseline``)
is untouched: it is a downstream analytic flag, never a parse-time filter.

Rules, evaluated on the lower-cased title:
1. Always NOT common: preferred / preference / pfd / depositary (incl. ADS), debt (note, debenture,
   bond), derivatives (warrant, right, option, phantom).
2. ``series <letter>`` and ``unit(s)`` are NOT common unless the title also says ``common``
   (keeps "Series A Common Stock" trackers and MLP "Common Units"; drops "Series A Preferred",
   "Class A Capital Units", "LLC Membership Units", "Units of Ltd Partnership Interest").
3. Everything else with a title is common ("Common Stock", "Class A Common Stock",
   "Ordinary Shares", "Common Shares of Beneficial Interest", "Restricted Stock").
4. Empty / missing title -> False (cannot be verified as common).
"""

from __future__ import annotations

import re

_ALWAYS_EXCLUDED = re.compile(
    r"\bpreferred\b|\bpreference\b|\bpref\b|\bpfd\b|\bdepositary\b|\bdepository\b|\bads\b|\badss\b"
    r"|\bnotes?\b|\bdebentures?\b|\bbonds?\b"
    r"|\bwarrants?\b|\brights?\b|\boptions?\b|\bphantom\b",
    re.IGNORECASE,
)
_EXCLUDED_UNLESS_COMMON = re.compile(r"\bseries\s+[a-z]\b|\bunits?\b", re.IGNORECASE)
_COMMON = re.compile(r"\bcommon\b", re.IGNORECASE)


def is_common_equity_title(title: str | None) -> bool:
    t = (title or "").strip()
    if not t:
        return False
    if _ALWAYS_EXCLUDED.search(t):
        return False
    return not (_EXCLUDED_UNLESS_COMMON.search(t) and not _COMMON.search(t))
