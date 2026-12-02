"""Transparent T5 rules: per-row exclusion reasons and cluster tiers (no scores).

Row funnel (same definitions as the research funnel of ``lakehouse/audit_pilot.py`` and
protocol §1.1 + 03a.1, evaluated on the frozen v3 parser output):

- L1 hygiene: acquisition (``A``), price > 0, shares > 0, ``0 <= filing_lag_days <= 365``
- L2: no ``811-`` / ``814-`` SEC file number in the Form 4 (fund / BDC)
- L3: filing role bucket in {officer_director, ten_percent_and_insider}
- L4: no 10b5-1 footnote, no ``aff10b5One = true`` checkbox, no automated-plan,
  no-discretion, private-placement/offering or units/NAV footnote (v3 rules)
- L5: whole shares
- then: common equity title (03a.1), freshness ``0 <= lag <= 15`` and the currently valid
  version of the row (not superseded by a later Form 4/A, ``quant/bitemporal.py``).

Every rule is evaluated (not short-circuited) so a discarded purchase lists ALL its reasons,
each with literal evidence (footnote text, checkbox raw value or field value).

Not applied in T5: ``off_market_price_flag`` (03a.2) needs market prices, and the product layer
uses only amounts declared in the Form 4.

Product-only rules (T5/T6, live layer ONLY — the frozen v3 parser, ``market/edgar_master.py`` and
the research funnel are untouched, and these rules never feed the 2016-2022 study):

- ``public_offering_live`` (L4): literal underwritten / public-offering phrases (``price to the
  public``, ``public offering``, ``underwriting agreement``, ``underwritten offering``) in the
  transaction OR post-transaction-holding footnotes. v3 only reads ``initial public offering`` /
  ``directed share program`` from holding footnotes, so a fund buying USD 625M in a follow-on
  offering (KYMR, 2026-11) passed as a clean open-market purchase.
- ``LIVE_MAJOR_US_EXCHANGES``: the research list (``MAJOR_US_EXCHANGE_NAMES``, valid for
  2016-2022) plus exchanges operating in 2026 (``TXSE``, Texas Stock Exchange: Energy Transfer).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from insider_intel.lakehouse.audit_pilot import is_c_level
from insider_intel.market.edgar_master import MAJOR_US_EXCHANGES
from insider_intel.market.security_class import is_common_equity_title
from insider_intel.parsers.form4 import FilingMeta, NonDerivTransaction
from insider_intel.quant import events as ev

ET = ZoneInfo("America/New_York")
WINDOW_DAYS = ev.WINDOW_DAYS  # 7 calendar days (protocol §1.3)
MAX_LAG_DAYS = ev.MAX_LAG_DAYS  # 15
UNIT_MIN_USD = ev.UNIT_MIN_USD  # 10,000 per economic unit
LARGE_SINGLE_MIN_USD = 100_000.0
CORPORATE_ROLES = frozenset({"officer_director", "ten_percent_and_insider"})
PREMARKET_CUTOFF_ET = time(9, 0)
MARKET_CLOSE_ET = time(16, 0)

# Product-only: research MAJOR_US_EXCHANGES (2016-2022, frozen in market/edgar_master.py) plus
# national exchanges operating in the live window.
LIVE_EXTRA_EXCHANGES = frozenset({"TXSE"})
LIVE_MAJOR_US_EXCHANGES = MAJOR_US_EXCHANGES | LIVE_EXTRA_EXCHANGES

# Product-only: underwritten / public offering wording (case-insensitive, tolerant to spaces).
PUBLIC_OFFERING_RE = re.compile(
    r"price\s+to\s+the\s+public|underwritten\s+(?:public\s+)?offering|public\s+offering"
    r"|underwriting\s+agreement", re.IGNORECASE)

# reason -> (funnel step that it fails, human-readable label)
REASONS: dict[str, tuple[str, str]] = {
    "not_acquisition": ("L1", "Código P con acquiredDisposedCode distinto de A"),
    "price_missing_or_non_positive": ("L1", "Precio por acción ausente o <= 0"),
    "shares_missing_or_non_positive": ("L1", "Cantidad de acciones ausente o <= 0"),
    "filing_lag_out_of_range": ("L1", "filing_lag_days ausente, < 0 o > 365"),
    "missing_acceptance_datetime": ("L1", "Sin ACCEPTANCE-DATETIME en el SGML (reloj τ = 0 "
                                          "indefinido)"),
    "bdc_or_fund": ("L2", "SEC file number 811-/814- en el Form 4 (fondo / BDC)"),
    "ten_percent_only": ("L3", "Reportante sólo 10% owner (no officer/director)"),
    "other_only": ("L3", "Reportante sólo 'Other' (no officer/director)"),
    "unknown_role": ("L3", "Rol del reportante no declarado"),
    "10b5-1": ("L4", "Footnote de transacción menciona un plan Rule 10b5-1"),
    "10b5-1_checkbox": ("L4", "Casilla aff10b5One = true en el Form 4"),
    "automated_plan": ("L4", "Footnote: plan automático (DRIP, ESPP, payroll, 16a-3(g)...)"),
    "no_discretion": ("L4", "Footnote: el reportante no tuvo discreción sobre la compra"),
    "private_placement_or_offering": ("L4", "Footnote: colocación privada u oferta (IPO, PIPE...)"),
    "units_or_nav": ("L4", "Footnote: unidades con warrants o compra a NAV"),
    "public_offering_live": ("L4", "Footnote: compra en oferta pública suscrita (price to the "
                                   "public, underwriting agreement...) — regla de producto"),
    "fractional_shares": ("L5", "Acciones fraccionarias (típico de planes sin footnote)"),
    "non_common_equity": ("common", "El título no es acción ordinaria (03a.1)"),
    "stale_gt_15d": ("fresh", "Presentado más de 15 días después de la transacción"),
    "superseded_by_4a": ("current", "Reemplazada por un Form 4/A posterior (bitemporal)"),
}
FLAG_REASON = {
    "fn_mentions_10b5_1": "10b5-1",
    "fn_mentions_automated_plan": "automated_plan",
    "fn_mentions_no_discretion": "no_discretion",
    "fn_mentions_private_placement_or_offering": "private_placement_or_offering",
    "fn_mentions_units_or_nav": "units_or_nav",
}
FUNNEL_STEPS = ("L0", "L1", "L2", "L3", "L4", "L5", "common", "fresh", "current")
FUNNEL_LABELS = {
    "L0": "L0 — compras P no-derivadas crudas",
    "L1": "L1 — higiene básica (A, precio > 0, acciones > 0, 0 <= lag <= 365)",
    "L2": "L2 — sin fondos / BDC (811-/814-)",
    "L3": "L3 — sólo officers / directors",
    "L4": "L4 — discrecionales (sin 10b5-1, planes, colocaciones, NAV)",
    "L5": "L5 — acciones enteras",
    "common": "L5 + acción ordinaria (03a.1)",
    "fresh": "+ frescura 0 <= lag <= 15 días",
    "current": "+ versión vigente (4/A resuelto) = compra limpia",
}

TIERS = ("primary_cluster", "watch_cluster_2", "flagged_identical_price", "large_single_buy")
TIER_RULES = {
    "primary_cluster": ">= 3 unidades económicas distintas con >= US$10.000 cada una en una "
                       "ventana de 7 días y precios no idénticos entre todos los compradores",
    "watch_cluster_2": "exactamente 2 unidades económicas con >= US$10.000 cada una y precios "
                       "no idénticos",
    "flagged_identical_price": ">= 2 unidades con >= US$10.000 cada una y TODAS las compras al "
                               "mismo precio exacto (patrón de plan / oferta: se muestra aparte)",
    "large_single_buy": "1 sola unidad económica en la ventana con compras limpias >= "
                        "US$100.000",
}


def excerpt(text: str, n: int = 240) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 1] + "…"


def is_live_major_us_exchange(exchanges: Iterable[str] | None) -> bool:
    return any(x.strip().upper() in LIVE_MAJOR_US_EXCHANGES for x in (exchanges or []) if x)


def live_public_offering_override(tx: NonDerivTransaction) -> list[tuple[str, str, str]]:
    """Product-only detector: ``(scope, matched phrase, footnote text)`` for every transaction or
    post-holding footnote with public-offering wording (empty list = no match)."""
    hits: list[tuple[str, str, str]] = []
    for scope, texts in (("transaction", tx.transaction_footnote_texts),
                         ("post_holding", tx.post_holding_footnote_texts)):
        for text in texts:
            m = PUBLIC_OFFERING_RE.search(text or "")
            if m:
                hits.append((scope, m.group(0), text))
    return hits


def row_reasons(tx: NonDerivTransaction, meta: FilingMeta) -> tuple[list[str], list[str]]:
    """Static reasons (everything but freshness / supersession) with literal evidence."""
    reasons: list[str] = []
    evidence: list[str] = []

    def add(reason: str, why: str) -> None:
        if reason not in reasons:
            reasons.append(reason)
        evidence.append(f"{reason}: {why}")

    if tx.is_acquisition is not True:
        add("not_acquisition", f"acquiredDisposedCode={tx.acquired_disposed_code!r}")
    if not tx.has_valid_positive_price:
        add("price_missing_or_non_positive", f"transactionPricePerShare={tx.price_per_share}")
    if not tx.has_valid_positive_shares:
        add("shares_missing_or_non_positive", f"transactionShares={tx.shares}")
    lag = tx.filing_lag_days
    if lag is None or not 0 <= lag <= 365:
        add("filing_lag_out_of_range", f"filing_lag_days={lag}")
    if tx.is_investment_company_or_bdc:
        add("bdc_or_fund", f"SEC FILE NUMBER={', '.join(meta.sec_file_numbers)}")
    if tx.filing_role_bucket not in CORPORATE_ROLES:
        bucket = tx.filing_role_bucket
        add(bucket if bucket in ("ten_percent_only", "other_only") else "unknown_role",
            f"filing_role_bucket={bucket}")
    for e in tx.flags.evidence:
        reason = FLAG_REASON.get(e.flag)
        if reason is not None:
            add(reason, f"[{e.scope}:{e.source}] «{e.matched}» — {excerpt(e.text)}")
    for flag, reason in FLAG_REASON.items():  # defensive: a flag is never silently dropped
        if getattr(tx.flags, flag) and reason not in reasons:
            add(reason, f"{flag}=True")
    for scope, matched, text in live_public_offering_override(tx):
        add("public_offering_live", f"[{scope}:footnote] «{matched}» — {excerpt(text)}")
    if meta.aff_10b5_one is True:
        add("10b5-1_checkbox", f"aff10b5One={meta.aff_10b5_one_raw!r}")
    if tx.is_fractional_shares is True:  # None (no shares) already fails L1
        add("fractional_shares", f"transactionShares={tx.shares}")
    if not is_common_equity_title(tx.security_title):
        add("non_common_equity", f"securityTitle={tx.security_title!r}")
    return reasons, evidence


def funnel_step(reasons: Sequence[str]) -> str:
    """Last funnel step passed cumulatively (L0 ... current)."""
    failed = {REASONS[r][0] for r in reasons}
    last = "L0"
    for step in FUNNEL_STEPS[1:]:
        if step in failed:
            break
        last = step
    return last


def entry_window_label(acceptance_et: datetime) -> str:
    """Acceptance clock bucket (protocol §2.1: before 09:00 ET on a weekday -> same-day open)."""
    t = acceptance_et.timetz().replace(tzinfo=None)
    if acceptance_et.weekday() < 5 and t < PREMARKET_CUTOFF_ET:
        return "Pre-market < 09:00 ET"
    if acceptance_et.weekday() < 5 and t < MARKET_CLOSE_ET:
        return "Intraday"
    return "Post-close"


# ----------------------------------------------------------------------------
# Episodes and tiers
# ----------------------------------------------------------------------------


def classify(m: ev.WindowMetrics) -> str | None:
    n10 = m.n_units_at_least(UNIT_MIN_USD)
    if n10 >= 2 and m.identical_price:
        return "flagged_identical_price"
    if n10 >= 3:
        return "primary_cluster"
    if n10 == 2:
        return "watch_cluster_2"
    if m.n_units == 1 and m.total_usd >= LARGE_SINGLE_MIN_USD:
        return "large_single_buy"
    return None


def greedy_episodes(purchases: Sequence[ev.Purchase]) -> list[list[ev.Purchase]]:
    """Protocol §1.3 episodes for ONE issuer: start at the earliest unassigned transaction date
    d0 and take every purchase with date <= d0 + 6 (non-overlapping)."""
    rows = sorted(purchases, key=lambda p: (p.transaction_date, p.available_at, p.key))
    span = timedelta(days=WINDOW_DAYS - 1)
    out: list[list[ev.Purchase]] = []
    i = 0
    while i < len(rows):
        start = rows[i].transaction_date
        j = i
        while j < len(rows) and rows[j].transaction_date <= start + span:
            j += 1
        out.append(rows[i:j])
        i = j
    return out


@dataclass
class Trigger:
    at_utc: datetime
    accession: str


def first_trigger(rows: Sequence[ev.Purchase], owners_by_acc: dict[str, list[ev.Owner]],
                  tier: str) -> Trigger:
    """Point-in-time trigger: the first acceptance instant at which the rows already public
    put the episode in ``tier`` (computed on the current version of each row)."""
    times = sorted({p.available_at for p in rows})
    for t in times:
        visible = [p for p in rows if p.available_at <= t]
        if classify(ev.window_metrics(visible, owners_by_acc)) == tier:
            return Trigger(t, min(p.accession for p in visible if p.available_at == t))
    last = times[-1]
    return Trigger(last, min(p.accession for p in rows if p.available_at == last))


def c_level_titles(titles: Sequence[str | None]) -> list[str]:
    return sorted({t for t in titles if t and is_c_level(t)})


def acceptance_et(utc: datetime) -> datetime:
    return utc.astimezone(ET)


def to_date(d: date | datetime) -> date:
    return d.date() if isinstance(d, datetime) else d
