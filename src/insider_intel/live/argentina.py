"""Argentina watchlist: lightweight Form 4 monitor of Argentine issuers listed in the US.

Usage:
    python -m insider_intel.live.argentina --days 270 [--rate 6] [--workers 4]
    (also runs as the last step of ``python -m insider_intel.live.sync``; ``--ar-days 0`` skips it)

Independent of the Radar: it never touches ``rules.py`` nor the L0-L5 funnel and writes only its
own collection ``data/live/serving/argentina.json``, so the global Radar metrics stay untouched.

Pipeline (SEC EDGAR only, same ``SecClient``: ``SEC_USER_AGENT``, global rate limit, cache):

1. ``WATCHLIST``: 19 Argentine issuers with US listings. CIK, EDGAR name, exchange and regime
   were verified on 2026-12-03 against ``https://www.sec.gov/files/company_tickers.json`` and
   ``data.sec.gov/submissions/CIK{cik}.json`` (18 file 20-F -> ``FPI``; MercadoLibre files 10-K
   -> ``US-domiciled``). Since the HFIAA rule (March 2026) insiders of foreign private issuers
   also file Section 16 reports, so the ADRs now show Form 4s.
2. For each CIK, ``submissions`` JSON (``sync.resolve_submissions``: research cache read-only,
   refreshed into ``data/live/submissions/`` when older than ``--submissions-max-age-hours``)
   -> accessions of form ``4`` / ``4/A`` with ``filingDate`` inside the last ``--days`` days
   (older ``filings.files`` pages are read only if ``recent`` does not reach the window start).
3. Each ``<accession>.txt`` is read from the Radar cache (``raw/filings/``) when present, else
   downloaded once to ``raw/argentina/`` (kept apart so the workflow's short-window prune of
   ``raw/filings/`` never drops it) and parsed with the FROZEN v3 parser. A filing whose parsed
   issuer is not the watchlist company (it filed as a reporting owner) is skipped and counted.
4. Light rules (no clusters, no USD floor, FPIs included): every non-derivative row is kept with
   its ``transaction_code``; an open-market buy is ``P`` with ``shares > 0`` and ``price > 0``.
   4/A amendments are resolved with ``quant/bitemporal.resolve_amendments``: original rows
   restated by a matched 4/A are dropped (never counted twice) and the 4/A row carries
   ``is_amended_4a`` + ``amends_accession``. Plan / role / timing facts are informative flags,
   never filters.
5. Currency, from literal evidence only (observed 2026-12-03): most Argentine filers convert
   the peso price to USD and say so in a footnote ("converted to U.S. dollars", "USD
   equivalent of Argentine Pesos"), but some declare the peso price itself ("The price reported
   is in Argentine pesos", IRSA). A row whose transaction footnotes / remarks mention pesos
   without any conversion wording gets ``price_currency = "ARS"``: its amount goes to
   ``value_ars`` and never into a USD total. ``value_usd`` exists only for open-market ``P`` /
   ``S`` rows (an award or tax-withholding price is not a trade, and some carry an undeclared
   local price).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time as _time
from collections import Counter, defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from insider_intel.edgar.client import MissingUserAgentError, RateLimiter, SecClient, SecHttpError
from insider_intel.live import LIVE_ROOT, IsolationError, check_live_root, rules, sync
from insider_intel.live import discovery as disc
from insider_intel.parsers.form4 import PARSER_VERSION, Form4Filing, parse_submission
from insider_intel.quant import bitemporal as bt

log = logging.getLogger("insider_intel.live.argentina")

DEFAULT_DAYS = 270  # covers the HFIAA Section 16 regime for FPI insiders (March 2026 ->)
MAX_DAYS = 1100
DEFAULT_SUBMISSIONS_MAX_AGE_HOURS = 6.0
SERVING_FILE = "argentina.json"
RAW_DIRNAME = "raw/argentina"
SCHEMA_VERSION = 1
FOOTNOTE_MAX_CHARS = 700
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
MARKET_CODES = frozenset({"P", "S"})
ARS_RE = re.compile(r"argentine\s+pesos?|pesos\s+argentinos|\bARS\b|\bAR\s?\$", re.IGNORECASE)
CONVERTED_RE = re.compile(r"convert|equivalent|exchange\s+rate|tipo\s+de\s+cambio",
                          re.IGNORECASE)


@dataclass(frozen=True)
class ArIssuer:
    ticker: str
    cik: str  # 10 digits, verified in EDGAR
    company_name: str  # EDGAR conformed name (company_tickers.json title)
    display_name: str
    sector: str  # key of SECTORS
    regime: str  # "FPI" (files 20-F / 6-K) | "US-domiciled" (files 10-K / 10-Q)


SECTORS: dict[str, str] = {
    "energy": "Energía",
    "banks": "Bancos",
    "agro_real_estate": "Agro / Real Estate",
    "industry_telecom": "Industria / Telecom",
    "tech": "Tech",
}

# Verified 2026-12-03 (company_tickers.json + submissions JSON; see the module docstring).
WATCHLIST: tuple[ArIssuer, ...] = (
    ArIssuer("YPF", "0000904851", "YPF SOCIEDAD ANONIMA", "YPF", "energy", "FPI"),
    ArIssuer("PAM", "0001469395", "Pampa Energy Inc.", "Pampa Energía", "energy", "FPI"),
    ArIssuer("VIST", "0001762506", "Vista Energy, S.A.B. de C.V.", "Vista Energy", "energy",
             "FPI"),
    ArIssuer("TGS", "0000931427", "GAS TRANSPORTER OF THE SOUTH INC",
             "Transportadora de Gas del Sur", "energy", "FPI"),
    ArIssuer("EDN", "0001395213", "EDENOR", "Edenor", "energy", "FPI"),
    ArIssuer("CEPU", "0001717161", "CENTRAL PUERTO S.A.", "Central Puerto", "energy", "FPI"),
    ArIssuer("GGAL", "0001114700", "GRUPO FINANCIERO GALICIA SA", "Grupo Financiero Galicia",
             "banks", "FPI"),
    ArIssuer("BMA", "0001347426", "Macro Bank Inc.", "Banco Macro", "banks", "FPI"),
    ArIssuer("BBAR", "0000913059", "Banco BBVA Argentina S.A.", "BBVA Argentina", "banks",
             "FPI"),
    ArIssuer("SUPV", "0001517399", "Grupo Supervielle S.A.", "Grupo Supervielle", "banks",
             "FPI"),
    ArIssuer("CRESY", "0001034957", "CRESUD INC", "Cresud", "agro_real_estate", "FPI"),
    ArIssuer("IRS", "0000933267", "IRSA INVESTMENTS & REPRESENTATIONS INC", "IRSA",
             "agro_real_estate", "FPI"),
    ArIssuer("AGRO", "0001499505", "Adecoagro S.A.", "Adecoagro", "agro_real_estate", "FPI"),
    ArIssuer("BIOX", "0001769484", "Bioceres Crop Solutions Corp.", "Bioceres Crop Solutions",
             "agro_real_estate", "FPI"),
    ArIssuer("LOMA", "0001711375",
             "Loma Negra Compania Industrial Argentina Sociedad Anonima", "Loma Negra",
             "industry_telecom", "FPI"),
    ArIssuer("TEO", "0000932470", "TELECOM ARGENTINA SA", "Telecom Argentina",
             "industry_telecom", "FPI"),
    ArIssuer("CAAP", "0001717393", "CORPORACION AMERICA AIRPORTS S.A.",
             "Corporación América Airports", "industry_telecom", "FPI"),
    ArIssuer("MELI", "0001099590", "MERCADOLIBRE INC", "MercadoLibre", "tech", "US-domiciled"),
    ArIssuer("GLOB", "0001557860", "Globant S.A.", "Globant", "tech", "FPI"),
)
WATCH_BY_CIK: dict[str, ArIssuer] = {w.cik: w for w in WATCHLIST}

# Official SEC transaction codes (Form 4 General Instructions 8), short Spanish labels.
CODE_LABELS: dict[str, str] = {
    "P": "Compra en mercado abierto o privada", "S": "Venta en mercado abierto o privada",
    "V": "Reporte voluntario anticipado", "A": "Otorgamiento / premio del emisor",
    "D": "Disposición al emisor", "F": "Pago de precio o impuestos con acciones",
    "I": "Transacción discrecional (plan del emisor)", "M": "Ejercicio o conversión de derivado",
    "C": "Conversión de derivado", "E": "Vencimiento de posición corta en derivado",
    "H": "Vencimiento o cancelación de posición larga en derivado",
    "O": "Ejercicio de derivado fuera del dinero", "X": "Ejercicio de derivado en el dinero",
    "G": "Donación (bona fide gift)", "L": "Adquisición pequeña (Rule 16a-6)",
    "W": "Adquisición o disposición por herencia", "Z": "Depósito o retiro de un trust de voto",
    "J": "Otra adquisición o disposición (ver footnote)",
    "K": "Swap de acciones o instrumento similar", "U": "Disposición por oferta de adquisición",
}
RULES_TEXT: dict[str, str] = {
    "open_market_buy": "transactionCode = P, acciones > 0 y precio > 0 (tabla no derivada); sin "
                       "cluster, sin monto mínimo y sin excluir FPIs",
    "amendments_4a": "un Form 4/A emparejado con su original (quant/bitemporal) reemplaza las "
                     "filas de las fechas que corrige: nunca se cuentan dos veces",
    "flags": "is_10b5_1, is_amended_4a, is_ten_percent_only, is_c_level, is_director y "
             "pre_market_et son etiquetas informativas: nunca ocultan una fila",
    "window": "filingDate de submissions dentro de los últimos window_days días",
    "currency": "value_usd sólo para P y S; si una footnote o los remarks mencionan pesos "
                "argentinos sin ninguna conversión, el precio es ARS: el monto va a value_ars "
                "y queda fuera de los totales en USD",
}
SCOPE_NOTE = ("Datos directos de Form 4 en SEC EDGAR (incluye ADRs de emisores privados "
              "extranjeros bajo la regla HFIAA vigente desde marzo de 2026) con filtrado mínimo. "
              "Las tenencias locales informadas a CNV/BYMA quedan fuera hasta su apertura "
              "pública en la AIF.")


# ----------------------------------------------------------------------------
# Submissions -> Form 4 accessions in the window
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ListedFiling:
    accession: str
    form: str
    filing_date: date
    listed_by: str  # watchlist CIK whose submissions listed it


def _recent_form4s(block: dict[str, Any], since: date, listed_by: str) -> list[ListedFiling]:
    out = []
    for acc, form, fd in zip(block.get("accessionNumber", []), block.get("form", []),
                             block.get("filingDate", []), strict=False):
        if form not in disc.FORM_TYPES or not fd:
            continue
        d = date.fromisoformat(fd)
        if d >= since:
            out.append(ListedFiling(acc, form, d, listed_by))
    return out


def form4_listing(client: SecClient, sub: dict[str, Any], since: date, cik: str
                  ) -> tuple[list[ListedFiling], int]:
    """Form 4 / 4/A of ``sub`` filed on/after ``since`` -> (filings, extra pages read)."""
    filings = sub.get("filings") or {}
    recent = filings.get("recent") or {}
    out = _recent_form4s(recent, since, cik)
    dates = [date.fromisoformat(d) for d in recent.get("filingDate", []) if d]
    pages = 0
    if dates and min(dates) > since:  # `recent` (1000 filings) does not reach the window start
        for f in filings.get("files") or []:
            if f.get("filingTo") and date.fromisoformat(f["filingTo"]) < since:
                continue
            name = f["name"]
            page = json.loads(client.fetch(SUBMISSIONS_PAGE_URL.format(name=name),
                                           f"submissions/{name}").read_bytes())
            out.extend(_recent_form4s(page, since, cik))
            pages += 1
    return out, pages


# ----------------------------------------------------------------------------
# Fetch + parse
# ----------------------------------------------------------------------------


def raw_relpath(accession: str) -> str:
    return f"{RAW_DIRNAME}/{accession[:10]}/{accession}.txt"


@dataclass
class ArResult:
    listed: ListedFiling
    status: str  # ok | fetch_failed | parse_exception | xml_unusable | not_issuer
    url: str | None = None
    message: str | None = None
    parsed: Form4Filing | None = None
    from_radar_cache: bool = False
    fallback_failures: list[str] = field(default_factory=list)


def fetch_parse(client: SecClient, lf: ListedFiling, live_root: Path) -> ArResult:
    """Never raises: every failure becomes a status + message."""
    radar = live_root / sync.filing_relpath(lf.accession)
    failures: list[str] = []
    try:
        if radar.is_file():  # already downloaded by the Radar sync: read-only reuse
            path, from_radar = radar, True
            url = sync.sec_filing_url(lf.listed_by, lf.accession)
        else:
            f = disc.LiveFiling(lf.accession, lf.form, lf.filing_date, ciks=[lf.listed_by])
            path, url, failures, _ = sync.fetch_filing(client, f, live_root,
                                                       raw_relpath(lf.accession))
            from_radar = False
    except Exception as exc:
        return ArResult(lf, "fetch_failed", message=f"{type(exc).__name__}: {exc}")
    try:
        parsed = parse_submission(path.read_bytes().decode("utf-8", errors="replace"),
                                  source=url)
    except Exception as exc:
        return ArResult(lf, "parse_exception", url, f"{type(exc).__name__}: {exc}")
    if not parsed.xml_ok:
        return ArResult(lf, "xml_unusable", url, "ownership XML missing or corrupt",
                        from_radar_cache=from_radar, fallback_failures=failures)
    if (parsed.filing.issuer_cik or "") not in WATCH_BY_CIK:
        return ArResult(lf, "not_issuer", url,
                        f"issuer {parsed.filing.issuer_cik} is not on the watchlist "
                        f"({lf.listed_by} filed as a reporting owner)", from_radar_cache=from_radar)
    return ArResult(lf, "ok", url, None, parsed, from_radar, failures)


# ----------------------------------------------------------------------------
# Rows
# ----------------------------------------------------------------------------


def _num(d: Any) -> float | None:
    return None if d is None else float(d)


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def price_currency(texts: Sequence[str]) -> tuple[str, bool, str | None]:
    """-> (``"USD"`` | ``"ARS"``, converted_from_ars, literal evidence). Never guessed: ARS only
    if the filer mentions pesos without any conversion wording."""
    joined = " ".join(t for t in texts if t)
    if not ARS_RE.search(joined):
        return "USD", False, None
    ev = rules.excerpt(joined, 300)
    return ("USD", True, ev) if CONVERTED_RE.search(joined) else ("ARS", False, ev)


def _ten_percent_only(o: Any) -> bool:
    return bool(o.is_ten_percent_owner) and not (o.is_director or o.is_officer)


def build_rows(results: Sequence[ArResult], window: tuple[date, date]
               ) -> tuple[list[dict[str, Any]], bt.AmendmentAudit]:
    """One record per non-derivative row of every parsed watchlist filing (4/A resolved)."""
    rows: list[dict[str, Any]] = []
    infos: list[bt.FilingInfo] = []
    for r in results:
        p = r.parsed
        if p is None:
            continue
        m = p.filing
        acc = r.listed.accession
        w = WATCH_BY_CIK[m.issuer_cik or ""]
        utc = m.acceptance_datetime_utc
        et = m.acceptance_datetime_et
        if utc is not None:
            infos.append(bt.FilingInfo(acc, w.cik, m.document_type,
                                       frozenset(o.owner_cik for o in p.owners if o.owner_cik),
                                       m.filed_as_of_date, m.date_of_original_submission, utc))
        owners = [{"owner_cik": o.owner_cik, "owner_name": o.owner_name,
                   "roles": sync._roles(o), "officer_title": o.officer_title,
                   "is_c_level": bool(o.officer_title and rules.is_c_level(o.officer_title))}
                  for o in p.owners]
        first = owners[0] if owners else {"owner_cik": None, "owner_name": None}
        session = rules.entry_window_label(et) if et is not None else None
        is_amend = bt.is_amendment(m.document_type)
        for tx in p.nonderiv_transactions:
            code = (tx.transaction_code or "").strip().upper() or None
            shares, price = _num(tx.shares), _num(tx.price_per_share)
            valid = tx.has_valid_positive_shares and tx.has_valid_positive_price
            currency, converted, cur_ev = price_currency(
                [*tx.transaction_footnote_texts, m.remarks or ""])
            amount = round(shares * price, 2) if valid and shares and price else None
            fn_10b5 = bool(tx.flags.fn_mentions_10b5_1)
            box_10b5 = m.aff_10b5_one is True
            rows.append({
                "row_key": f"{acc}#{tx.line_number}", "accession_number": acc,
                "line_number": tx.line_number,
                "ticker": w.ticker, "issuer_cik": w.cik, "company": w.display_name,
                "edgar_issuer_name": m.issuer_name, "sector": w.sector,
                "sector_label": SECTORS[w.sector], "regime": w.regime,
                "owner_name": first["owner_name"], "owner_cik": first["owner_cik"],
                "owners": owners, "roles": sorted({x for o in owners for x in o["roles"]}),
                "officer_titles": sorted({o["officer_title"] for o in owners
                                          if o["officer_title"]}),
                "transaction_code": code,
                "transaction_label": CODE_LABELS.get(code or "", "Código no estándar"),
                "acquired_disposed": tx.acquired_disposed_code,
                "security_title": tx.security_title,
                "shares": shares, "price": price,
                "price_currency": currency, "price_converted_from_ars": converted,
                "price_currency_evidence": cur_ev,
                "value_usd": amount if currency == "USD" and code in MARKET_CODES else None,
                "value_ars": amount if currency == "ARS" else None,
                "shares_owned_following": _num(tx.shares_owned_following),
                "direct_or_indirect": tx.direct_or_indirect,
                "nature_of_ownership": tx.nature_of_ownership,
                "transaction_date": _iso(tx.transaction_date),
                "filing_date": r.listed.filing_date.isoformat(),
                "acceptance_utc": utc.isoformat() if utc else None,
                "acceptance_et": et.isoformat() if et else None,
                "session_label": session,
                "pre_market": session == "Pre-market < 09:00 ET",
                "document_type": m.document_type,
                "is_open_market_buy": code == "P" and valid,
                "is_open_market_sell": code == "S" and valid,
                "is_10b5_1": fn_10b5 or box_10b5,
                "is_10b5_1_checkbox": box_10b5, "is_10b5_1_footnote": fn_10b5,
                "is_amended_4a": is_amend, "amends_accession": None,
                "is_ten_percent_only": bool(p.owners) and all(_ten_percent_only(o)
                                                              for o in p.owners),
                "is_c_level": any(o["is_c_level"] for o in owners),
                "is_director": any(o.is_director for o in p.owners),
                "is_officer": any(o.is_officer for o in p.owners),
                "is_joint_filing": len(owners) > 1,
                "missing_acceptance_datetime": utc is None,
                "footnotes": [{"id": fid, "text": rules.excerpt(txt, FOOTNOTE_MAX_CHARS)}
                              for fid, txt in zip(tx.transaction_footnote_ids,
                                                  tx.transaction_footnote_texts, strict=False)],
                "remarks": rules.excerpt(m.remarks, FOOTNOTE_MAX_CHARS) if m.remarks else None,
                "sec_url": sync.sec_index_url(w.cik, acc),
                "sec_txt_url": sync.sec_filing_url(w.cik, acc),
            })
    superseded, original_of, audit = bt.resolve_amendments(
        infos, [bt.RowInfo(x["accession_number"], x["line_number"],
                           date.fromisoformat(x["transaction_date"]) if x["transaction_date"]
                           else None, bt.norm_decimal(None if x["shares"] is None
                                                      else str(x["shares"])))
                for x in rows if x["acceptance_utc"]], [window])
    for x in rows:
        x["amends_accession"] = original_of.get(x["accession_number"])
    kept = [x for x in rows if (x["accession_number"], x["line_number"]) not in superseded]
    kept.sort(key=lambda x: (x["acceptance_utc"] or "", x["accession_number"],
                             -x["line_number"]), reverse=True)
    return kept, audit


# ----------------------------------------------------------------------------
# Payloads
# ----------------------------------------------------------------------------


def watchlist_entry(w: ArIssuer) -> dict[str, Any]:
    return {"ticker": w.ticker, "cik": w.cik, "company_name": w.company_name,
            "display_name": w.display_name, "sector": w.sector,
            "sector_label": SECTORS[w.sector], "regime": w.regime,
            "sec_company_url": sync.EDGAR_COMPANY_URL.format(cik=w.cik)}


def no_data_payload(window_days: int = DEFAULT_DAYS) -> dict[str, Any]:
    """What the API / static site serve before the first Argentina run (never a 5xx)."""
    return {
        "schema_version": SCHEMA_VERSION, "status": "no_data", "generated_at_utc": None,
        "window_days": window_days, "window_start": None, "window_end": None,
        "issuers_monitored": len(WATCHLIST), "issuers_with_buys": 0, "total_buys_p": 0,
        "total_buys_usd": 0.0, "total_sells_s": 0, "total_sells_usd": 0.0,
        "total_form4_filings": 0, "total_transactions": 0, "n_rows_price_in_ars": 0,
        "n_buys_price_in_ars": 0, "n_sells_price_in_ars": 0, "last_form4": None,
        "scope_note": SCOPE_NOTE, "rules": RULES_TEXT, "sectors": SECTORS,
        "code_labels": CODE_LABELS,
        "watchlist": [{**watchlist_entry(w), "n_buys_p": 0, "buys_usd": 0.0, "n_sells_s": 0,
                       "sells_usd": 0.0, "n_form4_filings": 0, "n_transactions": 0,
                       "last_form4_date": None, "last_form4_acceptance_et": None,
                       "last_buy_acceptance_et": None, "submissions_source": None,
                       "is_fpi_edgar": None, "n_failed_filings": 0} for w in WATCHLIST],
        "transactions": [],
    }


def build_payload(rows: list[dict[str, Any]], results: Sequence[ArResult],
                  subs: dict[str, tuple[str, dict[str, Any] | None]], *, days: int,
                  since: date, today: date, generated: datetime,
                  audit: bt.AmendmentAudit, extra: dict[str, Any]) -> dict[str, Any]:
    by_issuer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for x in rows:
        by_issuer[x["issuer_cik"]].append(x)
    ok = [r for r in results if r.status == "ok" and r.parsed is not None]
    filings_by_issuer: dict[str, list[ArResult]] = defaultdict(list)
    for r in ok:
        filings_by_issuer[r.parsed.filing.issuer_cik or ""].append(r)  # type: ignore[union-attr]
    failed = Counter(r.listed.listed_by for r in results
                     if r.status not in ("ok", "not_issuer"))
    watch = []
    for w in WATCHLIST:
        xs = by_issuer.get(w.cik, [])
        buys = [x for x in xs if x["is_open_market_buy"]]
        sells = [x for x in xs if x["is_open_market_sell"]]
        fs = filings_by_issuer.get(w.cik, [])
        last = max(fs, key=lambda r: r.parsed.filing.acceptance_datetime_utc  # type: ignore
                   or datetime.min.replace(tzinfo=UTC), default=None)
        last_et = last.parsed.filing.acceptance_datetime_et if last else None  # type: ignore
        source, sub = subs.get(w.cik, ("not_requested", None))
        is_fpi = None
        if sub is not None:
            forms = set((sub.get("filings") or {}).get("recent", {}).get("form", []))
            is_fpi = bool(forms & {"20-F", "20-F/A", "6-K"}) and not (forms & {"10-K", "10-Q"})
        watch.append({
            **watchlist_entry(w), "n_buys_p": len(buys),
            "buys_usd": round(sum(x["value_usd"] or 0.0 for x in buys), 2),
            "n_sells_s": len(sells),
            "sells_usd": round(sum(x["value_usd"] or 0.0 for x in sells), 2),
            "n_form4_filings": len(fs), "n_transactions": len(xs),
            "last_form4_date": last.listed.filing_date.isoformat() if last else None,
            "last_form4_acceptance_et": last_et.isoformat() if last_et else None,
            "last_buy_acceptance_et": max((x["acceptance_et"] for x in buys
                                           if x["acceptance_et"]), default=None),
            "submissions_source": source, "is_fpi_edgar": is_fpi,
            "n_failed_filings": failed.get(w.cik, 0),
        })
    buys = [x for x in rows if x["is_open_market_buy"]]
    sells = [x for x in rows if x["is_open_market_sell"]]
    last_w = max((w for w in watch if w["last_form4_acceptance_et"]),
                 key=lambda w: datetime.fromisoformat(w["last_form4_acceptance_et"]),
                 default=None)
    return {
        "schema_version": SCHEMA_VERSION, "status": "ok",
        "generated_at_utc": generated.isoformat(), "window_days": days,
        "window_start": since.isoformat(), "window_end": today.isoformat(),
        "issuers_monitored": len(WATCHLIST),
        "issuers_with_buys": len({x["issuer_cik"] for x in buys}),
        "total_buys_p": len(buys),
        "total_buys_usd": round(sum(x["value_usd"] or 0.0 for x in buys), 2),
        "total_sells_s": len(sells),
        "total_sells_usd": round(sum(x["value_usd"] or 0.0 for x in sells), 2),
        "total_form4_filings": len(ok), "total_transactions": len(rows),
        "n_rows_price_in_ars": sum(x["price_currency"] == "ARS" for x in rows),
        "n_buys_price_in_ars": sum(x["price_currency"] == "ARS" for x in buys),
        "n_sells_price_in_ars": sum(x["price_currency"] == "ARS" for x in sells),
        "last_form4": ({"ticker": last_w["ticker"], "acceptance_et":
                        last_w["last_form4_acceptance_et"], "filing_date":
                        last_w["last_form4_date"]} if last_w else None),
        "scope_note": SCOPE_NOTE, "rules": RULES_TEXT, "sectors": SECTORS,
        "code_labels": CODE_LABELS,
        "amendments_4a": {"n_4a": audit.n_amendments, "matched": audit.matched,
                          "unmatched": audit.unmatched, "rows_superseded": audit.rows_superseded,
                          "pairs": [list(p) for p in audit.pairs]},
        "codes": dict(Counter(x["transaction_code"] or "?" for x in rows).most_common()),
        "failures": [{"accession": r.listed.accession, "listed_by": r.listed.listed_by,
                      "status": r.status, "message": (r.message or "")[:300]}
                     for r in results if r.status not in ("ok", "not_issuer")],
        "skipped_as_reporting_owner": sum(r.status == "not_issuer" for r in results),
        "parser": PARSER_VERSION, **extra,
        "watchlist": watch, "transactions": rows,
    }


def load_payload(serving_dir: Path) -> dict[str, Any]:
    """The last ``argentina.json`` of ``serving_dir``, or the ``no_data`` payload."""
    path = Path(serving_dir) / SERVING_FILE
    if not path.is_file():
        return no_data_payload()
    return json.loads(path.read_text(encoding="utf-8"))


def serve_payload(serving_dir: Path, dossier_ciks: set[str]) -> dict[str, Any]:
    """``GET /api/argentina`` == ``dist/data/argentina.json``: the stored payload + whether each
    issuer has a Radar dossier in the active sync (so the SPA never links to a 404)."""
    payload = load_payload(serving_dir)
    for w in payload["watchlist"]:
        w["has_dossier"] = w["cik"] in dossier_ciks
    for x in payload["transactions"]:
        x["has_dossier"] = x["issuer_cik"] in dossier_ciks
    return payload


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------


def _write_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, path)


def run(*, days: int = DEFAULT_DAYS, rate: float = sync.DEFAULT_RATE,
        workers: int = sync.DEFAULT_WORKERS, live_root: Path = LIVE_ROOT,
        today: date | None = None, client: SecClient | None = None,
        research_submissions_dir: Path = sync.RESEARCH_SUBMISSIONS_DIR,
        submissions_max_age_hours: float = DEFAULT_SUBMISSIONS_MAX_AGE_HOURS,
        now: datetime | None = None) -> dict[str, Any]:
    t0 = _time.monotonic()
    live_root = check_live_root(Path(live_root))
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be in [1, {MAX_DAYS}]")
    if not 0 < rate <= sync.MAX_LIVE_RATE:
        raise ValueError(f"rate must be in (0, {sync.MAX_LIVE_RATE}] req/s")
    if not 1 <= workers <= sync.MAX_WORKERS:
        raise ValueError(f"workers must be in [1, {sync.MAX_WORKERS}]")
    if submissions_max_age_hours < 0:
        raise ValueError("submissions_max_age_hours must be >= 0")
    today = today or datetime.now(rules.ET).date()
    since = today - timedelta(days=days - 1)
    own_client = client is None
    client = client or SecClient(cache_root=live_root, rate_limiter=RateLimiter.from_rate(rate))
    if Path(client.cache_root).resolve() != live_root.resolve():
        raise IsolationError(f"client cache_root {client.cache_root} is not {live_root}")
    subs: dict[str, tuple[str, dict[str, Any] | None]] = {}
    listed: dict[str, ListedFiling] = {}
    pages = 0
    try:
        for w in WATCHLIST:
            path, source = sync.resolve_submissions(
                client, w.cik, live_root, research_submissions_dir,
                submissions_max_age_hours / 24)
            if path is None:
                subs[w.cik] = (source, None)
                log.warning("%s: submissions unavailable (%s)", w.ticker, source)
                continue
            try:
                sub = json.loads(path.read_bytes())
                found, n_pages = form4_listing(client, sub, since, w.cik)
            except (ValueError, KeyError, TypeError, SecHttpError) as exc:
                subs[w.cik] = (f"failed_{type(exc).__name__}", None)
                log.warning("%s: submissions unreadable: %s", w.ticker, exc)
                continue
            subs[w.cik] = (source, sub)
            pages += n_pages
            for lf in found:  # an accession listed by two watchlist CIKs is processed once
                listed.setdefault(lf.accession, lf)
        todo = sorted(listed.values(), key=lambda lf: (lf.filing_date, lf.accession))
        log.info("argentina: %d Form 4/4A accessions over %s..%s for %d issuers",
                 len(todo), since, today, len(WATCHLIST))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda lf: fetch_parse(client, lf, live_root), todo))
        net = {"network_requests": client.network_requests, "cache_hits": client.cache_hits,
               "transport_errors": client.transport_errors}
    finally:
        if own_client:
            client.close()
    rows, audit = build_rows(results, (since, today))
    generated = now or datetime.now(UTC)
    status = Counter(r.status for r in results)
    payload = build_payload(rows, results, subs, days=days, since=since, today=today,
                            generated=generated, audit=audit, extra={
                                "duration_seconds": round(_time.monotonic() - t0, 1),
                                "filing_status": dict(status),
                                "from_radar_cache": sum(r.from_radar_cache for r in results),
                                "submissions_pages_read": pages,
                                "submissions_max_age_hours": submissions_max_age_hours,
                                "network": net})
    _write_json(payload, live_root / sync.SERVING_DIRNAME / SERVING_FILE)
    return payload


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.live.argentina",
                                description="Argentina watchlist Form 4 monitor (data/live/).")
    p.add_argument("--days", type=int, default=DEFAULT_DAYS,
                   help="window of filingDate in calendar days (default %(default)s)")
    p.add_argument("--rate", type=sync.parse_rate, default=sync.DEFAULT_RATE)
    p.add_argument("--workers", type=int, default=sync.DEFAULT_WORKERS)
    p.add_argument("--live-root", type=Path, default=LIVE_ROOT)
    p.add_argument("--submissions-max-age-hours", type=float,
                   default=DEFAULT_SUBMISSIONS_MAX_AGE_HOURS)
    return p


def summary_line(p: dict[str, Any]) -> str:
    return (f"argentina: {p['total_form4_filings']} Form 4/4A, {p['total_transactions']} rows, "
            f"{p['total_buys_p']} P buys (US${p['total_buys_usd']:,.0f}) in "
            f"{p['issuers_with_buys']} issuers, {p['total_sells_s']} S sells, "
            f"{len(p['failures'])} failures, {p['duration_seconds']}s")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("insider_intel.edgar.client").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        payload = run(days=args.days, rate=args.rate, workers=args.workers,
                      live_root=args.live_root,
                      submissions_max_age_hours=args.submissions_max_age_hours)
    except (MissingUserAgentError, IsolationError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    log.info("%s", summary_line(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
