"""Superinvestors (13F-HR): curated managers, quarter-over-quarter deltas and 13F x Form 4 crosses.

Usage:
    python -m insider_intel.live.superinvestors [--rate 6] [--workers 4]
        [--submissions-max-age-hours 24] [--figi-max-requests 150]
    (also runs as an automatic step of ``python -m insider_intel.live.sync``;
    ``--no-superinvestors`` skips it)

Independent of the Radar: it never touches ``rules.py`` nor the L0-L5 funnel. It writes only
``data/live/13f/`` (raw filings, submissions, ``cusip_map.json``) and two serving artefacts:
``serving/superinvestors.json`` (summary + consensus + managers) and
``serving/managers/{manager_cik}.json`` (one per manager, loaded on demand). The cross with the
Radar (issuers with clean L5 Form 4 buys / clusters) is computed when the payload is SERVED
(``serve_payload``), so it always reflects the active Radar sync.

Pipeline (SEC EDGAR through the same ``SecClient``: ``SEC_USER_AGENT``, global rate limit):

1. ``REGISTRY``: 50 managers verified on 2026-12-05 against ``data.sec.gov/submissions`` (every
   CIK has 13F-HR filings for periods 2026-03-31, 2026-06-30 and 2026-09-30) and the 2026 QTR3 /
   QTR4 ``full-index/form.idx``. Corrections found while verifying: Pershing Square files as
   ``PERSHING SQUARE INC.`` (CIK 2026053; the old 1336528 stopped at 2026-03-31) and David
   Einhorn's 13F comes from ``DME Capital Management, LP`` (1489933; Greenlight Capital Inc.,
   1079114, has no 13F-HR since 2024-02).
2. ``submissions/CIK{cik}.json`` of each manager, cached in ``data/live/13f/submissions/`` and
   refreshed only when older than ``--submissions-max-age-hours`` (13F filings change four
   times a year). The two most recent ``periodOfReport`` with an original ``13F-HR`` are kept.
3. For each accession of those periods (``13F-HR`` and every ``13F-HR/A``): ``index.json`` ->
   ``primary_doc.xml`` (cover page: ``isAmendment`` / ``amendmentType``) + the information table
   XML, cached as-filed under ``data/live/13f/raw/{cik}/{accession}/``. Amendments are applied in
   acceptance order: ``RESTATEMENT`` replaces everything before it, ``NEW HOLDINGS`` adds rows.
4. Information table (namespace-agnostic, entities disabled): option rows (``putCall``) and
   principal amounts (``PRN``) are counted apart, never as shares; rows of the same CUSIP are
   consolidated (``sshPrnamt`` and ``value`` summed: filers split one stock across voting /
   ``otherManager`` lines). Values are in exact dollars (SEC schema since 2023); a row with no
   CUSIP or ``shares <= 0`` is dropped and logged as a quality event, never silently.
5. ``CUSIP -> ticker`` via OpenFIGI (``ID_CUSIP`` + ``exchCode: US``, fallback without exchange),
   persisted in ``data/live/13f/cusip_map.json`` (misses are cached too and retried after 30
   days). Free tier: <= 25 requests/min, 10 jobs each (``OPENFIGI_API_KEY`` lifts it to 100 jobs
   and 25 requests / 6 s); a per-run request budget keeps scheduled syncs short. ``ticker ->
   issuer_cik`` uses the SEC ``company_tickers.json``. If OpenFIGI fails, rows keep
   ``nameOfIssuer`` + ``cusip`` and the pipeline goes on.
6. Q-o-Q deltas per manager and CUSIP on shares: ``NEW`` (0 -> >0), ``SOLD_OUT`` (>0 -> 0),
   ``ADD`` (> +0.5 %), ``REDUCE`` (< -0.5 %), ``HOLD``; plus the consensus ("Grand Portfolio").
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import sys
import time as _time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx
from lxml import etree

from insider_intel.edgar.client import MissingUserAgentError, RateLimiter, SecClient, SecHttpError
from insider_intel.live import LIVE_ROOT, IsolationError, check_live_root

log = logging.getLogger("insider_intel.live.superinvestors")

SCHEMA_VERSION = 1
SERVING_DIRNAME = "serving"  # == sync.SERVING_DIRNAME (not imported: sync imports are heavy)
SERVING_FILE = "superinvestors.json"
MANAGERS_DIRNAME = "managers"
ROOT_DIRNAME = "13f"
RAW_DIRNAME = f"{ROOT_DIRNAME}/raw"
SUBMISSIONS_DIRNAME = f"{ROOT_DIRNAME}/submissions"
CUSIP_MAP_FILE = f"{ROOT_DIRNAME}/cusip_map.json"
COMPANY_TICKERS_FILE = f"{ROOT_DIRNAME}/company_tickers.json"
DEFAULT_RATE = 6.0
MAX_RATE = 6.0
DEFAULT_WORKERS = 4
MAX_WORKERS = 8
DEFAULT_SUBMISSIONS_MAX_AGE_HOURS = 24.0
COMPANY_TICKERS_MAX_AGE_DAYS = 7.0
DEFAULT_FIGI_MAX_REQUESTS = 150
FIGI_RETRY_MISS_DAYS = 30
N_QUARTERS = 2
CHANGE_THRESHOLD = 0.005  # +-0.5 % of shares
RECENT_FILINGS_DAYS = 120
NEW_HOLDINGS_OVERLAP = 0.5  # share of a NEW HOLDINGS amendment's CUSIPs already reported
THOUSANDS_MEDIAN_PRICE = 1.0  # median implied price (value / shares) below this -> suspect
THOUSANDS_RATIO = (500.0, 2000.0)  # cross-manager confirmation band for a x1000 rescale

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
EDGAR_13F_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}"
                 "&type=13F-HR&dateb=&owner=include&count=40")
OPENFIGI_URL = "https://api.openfigi.com/v3/mapping"
# A generic client name: no personal data is ever sent to OpenFIGI.
OPENFIGI_USER_AGENT = "insider-intel/0.1 (13F CUSIP mapping)"
US_EXCH_CODES = frozenset({"US", "UN", "UW", "UQ", "UA", "UR", "UP", "UF", "UV", "UD", "UT"})
ACTIONS = ("NEW", "ADD", "HOLD", "REDUCE", "SOLD_OUT")
FORMS_13F = frozenset({"13F-HR", "13F-HR/A"})


# ----------------------------------------------------------------------------
# Registry (verified 2026-12-05, see the module docstring)
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Manager:
    cik: str  # 10 digits
    edgar_name: str  # EDGAR conformed name (submissions ``name``)
    display_name: str
    known_for: str  # public reference (portfolio manager or flagship strategy)
    focus: str  # key of FOCUS


FOCUS: dict[str, str] = {
    "us": "Value / alta convicción EE. UU.",
    "global": "Global / internacional",
    "latam": "LatAm / emergentes",
}

REGISTRY: tuple[Manager, ...] = (
    Manager("0001067983", "BERKSHIRE HATHAWAY INC", "Berkshire Hathaway",
            "Warren Buffett · Greg Abel", "us"),
    Manager("0002026053", "PERSHING SQUARE INC.", "Pershing Square", "Bill Ackman", "us"),
    Manager("0001112520", "AKRE CAPITAL MANAGEMENT LLC", "Akre Capital Management",
            "Akre Focus", "us"),
    Manager("0001061768", "BAUPOST GROUP LLC/MA", "Baupost Group", "Seth Klarman", "us"),
    Manager("0001656456", "Appaloosa LP", "Appaloosa", "David Tepper", "us"),
    Manager("0001709323", "Himalaya Capital Management LLC", "Himalaya Capital", "Li Lu",
            "us"),
    Manager("0001569205", "Fundsmith LLP", "Fundsmith", "Terry Smith", "global"),
    Manager("0001040273", "Third Point LLC", "Third Point", "Dan Loeb", "us"),
    Manager("0001489933", "DME Capital Management, LP", "Greenlight (DME Capital)",
            "David Einhorn", "us"),
    Manager("0001096343", "MARKEL GROUP INC.", "Markel Group", "Tom Gayner", "us"),
    Manager("0001418814", "ValueAct Holdings, L.P.", "ValueAct Capital", "Mason Morfit",
            "us"),
    Manager("0001720792", "Ruane, Cunniff & Goldfarb L.P.", "Ruane, Cunniff & Goldfarb",
            "Sequoia Fund", "us"),
    Manager("0000732905", "Tweedy, Browne Co LLC", "Tweedy, Browne", "Tweedy, Browne Value",
            "global"),
    Manager("0001325447", "First Eagle Investment Management, LLC", "First Eagle",
            "First Eagle Global Value", "global"),
    Manager("0001115373", "SEMPER AUGUSTUS INVESTMENTS GROUP LLC", "Semper Augustus",
            "Chris Bloomstran", "us"),
    Manager("0000813917", "HARRIS ASSOCIATES L P", "Harris Associates (Oakmark)",
            "Bill Nygren", "us"),
    Manager("0000860643", "GARDNER RUSSO & QUINN LLC", "Gardner Russo & Quinn", "Tom Russo",
            "global"),
    Manager("0001549575", "Dalal Street, LLC", "Pabrai (Dalal Street)", "Mohnish Pabrai",
            "global"),
    Manager("0001165797", "CAUSEWAY CAPITAL MANAGEMENT LLC", "Causeway Capital",
            "Causeway International Value", "global"),
    Manager("0000936753", "ARIEL INVESTMENTS, LLC", "Ariel Investments", "John W. Rogers Jr.",
            "us"),
    Manager("0001358706", "ABRAMS CAPITAL MANAGEMENT, L.P.", "Abrams Capital", "David Abrams",
            "us"),
    Manager("0001553733", "Brave Warrior Advisors, LLC", "Brave Warrior Advisors",
            "Glenn Greenberg", "us"),
    Manager("0001389403", "Chou Associates Management Inc.", "Chou Associates", "Francis Chou",
            "global"),
    Manager("0000200217", "DODGE & COX", "Dodge & Cox", "Dodge & Cox Stock Fund", "us"),
    Manager("0000807985", "SOUTHEASTERN ASSET MANAGEMENT INC/TN/", "Southeastern (Longleaf)",
            "Mason Hawkins", "us"),
    Manager("0000883965", "WEITZ INVESTMENT MANAGEMENT, INC.", "Weitz Investment Management",
            "Wally Weitz", "us"),
    Manager("0000915191", "FAIRFAX FINANCIAL HOLDINGS LTD/ CAN", "Fairfax Financial",
            "Prem Watsa", "global"),
    Manager("0001034524", "POLEN CAPITAL MANAGEMENT LLC", "Polen Capital", "Polen Focus Growth",
            "us"),
    Manager("0001484150", "Lindsell Train Ltd", "Lindsell Train", "Nick Train", "global"),
    Manager("0000905567", "YACKTMAN ASSET MANAGEMENT LP", "Yacktman Asset Management",
            "Yacktman Focused", "us"),
    Manager("0000783412", "DAILY JOURNAL CORP", "Daily Journal", "Cartera legado de Charlie Munger",
            "us"),
    Manager("0001345471", "TRIAN FUND MANAGEMENT, L.P.", "Trian Fund Management",
            "Nelson Peltz", "us"),
    Manager("0001647251", "TCI Fund Management Ltd", "TCI Fund Management", "Chris Hohn",
            "global"),
    Manager("0000921669", "ICAHN CARL C", "Carl Icahn", "Carl Icahn", "us"),
    Manager("0001759760", "H&H International Investment, LLC", "H&H International",
            "Duan Yongping", "us"),
    Manager("0001697868", "Valley Forge Capital Management, LP", "Valley Forge Capital",
            "Dev Kantesaria", "us"),
    Manager("0001641864", "Giverny Capital Inc.", "Giverny Capital", "François Rochon",
            "global"),
    Manager("0001454502", "Triple Frond Partners LLC", "Triple Frond Partners",
            "Cartera concentrada", "us"),
    Manager("0001631014", "ALTAROCK PARTNERS LP", "AltaRock Partners", "Mark Massey", "us"),
    Manager("0001135778", "MILLER VALUE PARTNERS, LLC", "Miller Value Partners", "Bill Miller",
            "us"),
    Manager("0001766504", "GREENLEA LANE CAPITAL MANAGEMENT, LLC", "Greenlea Lane Capital",
            "Josh Tarasoff", "us"),
    Manager("0001377581", "First Pacific Advisors, LP", "FPA", "Steven Romick", "us"),
    Manager("0001036325", "DAVIS SELECTED ADVISERS", "Davis Advisors", "Chris Davis", "us"),
    Manager("0001854794", "Patient Capital Management, LLC", "Patient Capital Management",
            "Samantha McLemore", "us"),
    Manager("0001953324", "Aquamarine Zurich AG", "Aquamarine", "Guy Spier", "global"),
    Manager("0001832439", "ATMOS CAPITAL GESTAO DE RECURSOS LTDA.", "Atmos Capital", "Brasil",
            "latam"),
    Manager("0001577806", "SQUADRA INVESTMENTS - GESTAO DE RECURSOS LTDA.",
            "Squadra Investimentos", "Brasil", "latam"),
    Manager("0001546790", "DYNAMO INTERNACIONAL GESTAO DE RECURSOS LTDA.", "Dynamo", "Brasil",
            "latam"),
    Manager("0001536361", "Moneda S.A. Administradora General de Fondos", "Moneda", "Chile",
            "latam"),
    Manager("0001953154", "Investidor Profissional Gestao de Recursos Ltda.",
            "IP Capital Partners", "Brasil", "latam"),
)
REGISTRY_BY_CIK: dict[str, Manager] = {m.cik: m for m in REGISTRY}

LIMITATIONS = ("El 13F-HR se presenta hasta 45 días después del cierre de cada trimestre y sólo "
               "incluye posiciones largas en valores 13(f) de EE. UU. (acciones, ADRs, opciones "
               "y algunos convertibles): no muestra posiciones cortas, efectivo, bonos ni "
               "activos fuera de EE. UU. Los valores son los declarados al cierre del período.")
RULES_TEXT: dict[str, str] = {
    "quarters": "por gestor, los 2 períodos (periodOfReport) más recientes con un 13F-HR "
                "original; Q_curr se compara con Q_prev",
    "amendments": "13F-HR/A en orden de aceptación: RESTATEMENT reemplaza todo lo anterior del "
                  "período y NEW HOLDINGS agrega filas; un NEW HOLDINGS que repite >= 50 % de "
                  "CUSIPs ya declarados se trata como RESTATEMENT (evento de calidad); un tipo "
                  "desconocido se ignora y se registra como evento de calidad",
    "value_units": "value en dólares exactos (esquema SEC desde 2023); si el precio implícito "
                   "mediano (value / acciones) es < 1 USD y el precio implícito de los mismos "
                   "CUSIPs en los 13F de otros gestores del período es 500-2000 veces mayor, el "
                   "filer declaró miles: se aplica x1000 y se marca value_scale = 1000; sin "
                   "confirmación sólo se registra el evento",
    "positions": "acciones = filas SH sin putCall; filas del mismo CUSIP se suman (sshPrnamt y "
                 "value). Opciones (putCall) y montos de principal (PRN) se cuentan aparte",
    "actions": "por CUSIP sobre acciones: NEW (0 -> >0), SOLD_OUT (>0 -> 0), ADD (> +0,5 %), "
               "REDUCE (< -0,5 %), HOLD (resto). Un split puede aparecer como ADD: se marca "
               "possible_split cuando el cociente de acciones es entero",
    "weights": "peso % = valor declarado de la posición / valor total de acciones del 13F",
    "consensus": "consenso = acciones en cartera de Q_curr de al menos un gestor, ordenadas por "
                 "cantidad de gestores y valor agregado; sin scores",
    "cross": "cruce 13F x Form 4 = emisor (issuer_cik, o ticker si falta) en cartera de "
             "Q_curr de un gestor y con compras limpias L5 en la ventana del Radar activo",
    "mapping": "CUSIP -> ticker por OpenFIGI (exchCode US, luego sin bolsa); ticker -> "
               "issuer_cik por company_tickers.json de la SEC; sin mapeo se muestra el "
               "nameOfIssuer y el CUSIP declarados",
}


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------


def _write_json(obj: Any, path: Path, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=indent,
                              separators=None if indent else (",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _write_bytes_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def _event(code: str, detail: str, *, accession: str | None = None, cik: str | None = None,
           severity: str = "warning") -> dict[str, Any]:
    return {"code": code, "severity": severity, "accession": accession, "manager_cik": cik,
            "detail": detail[:300]}


def norm_ticker(t: str | None) -> str | None:
    """OpenFIGI ``BRK/B`` / class dots -> SEC ``BRK-B``."""
    if not t:
        return None
    s = t.strip().upper().replace("/", "-").replace(".", "-")
    return s or None


def norm_cusip(raw: str | None) -> str | None:
    s = (raw or "").strip().upper().replace(" ", "")
    if not s or len(s) > 9 or not s.isalnum():
        return None
    return s.zfill(9)  # spreadsheets drop leading zeros ("37833100" -> "037833100")


def _int(raw: str | None) -> int | None:
    s = (raw or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return int(Decimal(s).to_integral_value())
    except (InvalidOperation, ValueError):
        return None


def sec_index_url(cik: str, accession: str) -> str:
    return (ARCHIVE_BASE.format(cik=int(cik), acc=accession.replace("-", ""))
            + f"{accession}-index.htm")


# ----------------------------------------------------------------------------
# XML parsing (namespace-agnostic, no entity expansion, no network)
# ----------------------------------------------------------------------------


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True,
                           remove_pis=True, load_dtd=False)


def _root(content: bytes) -> etree._Element:
    data = content.lstrip(b"\xef\xbb\xbf").lstrip()  # BOM / whitespace before <?xml
    return etree.fromstring(data, parser=_parser())


def _ln(el: Any) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _find(el: etree._Element, name: str) -> etree._Element | None:
    for c in el.iter():
        if _ln(c) == name:
            return c
    return None


def _text(el: etree._Element, name: str) -> str | None:
    f = _find(el, name)
    if f is None or f.text is None:
        return None
    return f.text.strip() or None


@dataclass(frozen=True)
class CoverPage:
    report_type: str | None
    is_amendment: bool
    amendment_type: str | None  # RESTATEMENT | NEW HOLDINGS | None
    amendment_no: str | None
    period_of_report: str | None  # as filed: MM-DD-YYYY
    table_entry_total: int | None
    table_value_total: int | None
    filing_manager: str | None


def parse_primary_doc(content: bytes) -> CoverPage:
    root = _root(content)
    amend = (_text(root, "isAmendment") or "").lower() in {"true", "1", "y", "yes"}
    atype = _text(root, "amendmentType")
    fm = _find(root, "filingManager")
    return CoverPage(
        report_type=_text(root, "reportType"), is_amendment=amend,
        amendment_type=atype.upper() if atype else None,
        amendment_no=_text(root, "amendmentNo"),
        period_of_report=_text(root, "periodOfReport") or _text(root, "reportCalendarOrQuarter"),
        table_entry_total=_int(_text(root, "tableEntryTotal")),
        table_value_total=_int(_text(root, "tableValueTotal")),
        filing_manager=_text(fm, "name") if fm is not None else None)


@dataclass(frozen=True)
class InfoRow:
    name_of_issuer: str
    title_of_class: str
    cusip: str | None
    value: int | None
    shares: int | None
    shares_type: str  # SH | PRN
    put_call: str | None  # Put | Call | None


def is_information_table(content: bytes) -> bool:
    try:
        return _ln(_root(content)) == "informationTable"
    except etree.XMLSyntaxError:
        return False


def parse_info_table(content: bytes) -> list[InfoRow]:
    root = _root(content)
    rows = []
    for el in root.iter():
        if _ln(el) != "infoTable":
            continue
        pc = _text(el, "putCall")
        rows.append(InfoRow(
            name_of_issuer=_text(el, "nameOfIssuer") or "",
            title_of_class=_text(el, "titleOfClass") or "",
            cusip=norm_cusip(_text(el, "cusip")),
            value=_int(_text(el, "value")), shares=_int(_text(el, "sshPrnamt")),
            shares_type=(_text(el, "sshPrnamtType") or "SH").upper(),
            put_call=pc.capitalize() if pc else None))
    return rows


@dataclass
class Position:
    cusip: str
    name: str
    title: str
    shares: int
    value: int
    n_rows: int


@dataclass
class Consolidated:
    positions: dict[str, Position]
    options: dict[str, Any]
    principal: dict[str, Any]
    events: list[dict[str, Any]]
    n_rows: int


def consolidate(rows: Sequence[tuple[str, InfoRow]], cik: str | None = None) -> Consolidated:
    """``(accession, row)`` pairs -> common-stock positions by CUSIP (shares and value summed).

    Options (``putCall``) and principal amounts (``PRN``) never become shares: they are only
    counted. Rows with no CUSIP, no value or ``shares <= 0`` are dropped with a quality event.
    """
    pos: dict[str, Position] = {}
    titles: dict[str, list[str]] = defaultdict(list)
    events: list[dict[str, Any]] = []
    opt = {"n_rows": 0, "value_usd": 0, "put_value_usd": 0, "call_value_usd": 0}
    prn = {"n_rows": 0, "value_usd": 0}
    for acc, r in rows:
        if r.put_call:
            opt["n_rows"] += 1
            opt["value_usd"] += r.value or 0
            if r.put_call in ("Put", "Call"):
                opt[f"{r.put_call.lower()}_value_usd"] += r.value or 0
            continue
        if r.shares_type == "PRN":
            prn["n_rows"] += 1
            prn["value_usd"] += r.value or 0
            continue
        if r.cusip is None:
            events.append(_event("missing_cusip", f"{r.name_of_issuer!r}: CUSIP vacío o "
                                 "inválido", accession=acc, cik=cik))
            continue
        if r.shares is None or r.shares <= 0:
            events.append(_event("non_positive_shares", f"{r.cusip} {r.name_of_issuer!r}: "
                                 f"sshPrnamt={r.shares}", accession=acc, cik=cik))
            continue
        if r.value is None or r.value < 0:
            events.append(_event("missing_value", f"{r.cusip} {r.name_of_issuer!r}: "
                                 f"value={r.value}", accession=acc, cik=cik))
            continue
        p = pos.get(r.cusip)
        if p is None:
            pos[r.cusip] = Position(r.cusip, r.name_of_issuer, r.title_of_class, r.shares,
                                    r.value, 1)
        else:
            p.shares += r.shares
            p.value += r.value
            p.n_rows += 1
        if r.title_of_class and r.title_of_class not in titles[r.cusip]:
            titles[r.cusip].append(r.title_of_class)
    for c, ts in titles.items():
        pos[c].title = " / ".join(ts)
    return Consolidated(pos, opt, prn, events, len(rows))


# ----------------------------------------------------------------------------
# Submissions -> 13F filings -> periods
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Listed13F:
    accession: str
    form: str
    filing_date: str
    period: str  # YYYY-MM-DD (submissions ``reportDate``)
    acceptance: str  # submissions ``acceptanceDateTime`` (UTC, ISO)


def _listed(block: dict[str, Any]) -> list[Listed13F]:
    out = []
    keys = ("accessionNumber", "form", "filingDate", "reportDate", "acceptanceDateTime")
    cols = [block.get(k) or [] for k in keys]
    for acc, form, fd, rd, acc_dt in zip(*cols, strict=False):
        if form in FORMS_13F and rd:
            out.append(Listed13F(acc, form, fd, rd, acc_dt or ""))
    return out


def list_13f(sub: dict[str, Any], page_loader: Callable[[str], dict[str, Any]] | None = None
             ) -> tuple[list[Listed13F], int]:
    """13F-HR and 13F-HR/A of a submissions JSON (older pages only if ``recent`` lacks
    ``N_QUARTERS`` periods with an original 13F-HR) -> (filings, extra pages read)."""
    filings = sub.get("filings") or {}
    out = _listed(filings.get("recent") or {})
    pages = 0
    if page_loader is not None:
        for f in filings.get("files") or []:
            if len({x.period for x in out if x.form == "13F-HR"}) >= N_QUARTERS:
                break
            out.extend(_listed(page_loader(f["name"])))
            pages += 1
    seen: set[str] = set()
    uniq = []
    for x in out:
        if x.accession not in seen:
            seen.add(x.accession)
            uniq.append(x)
    return uniq, pages


def select_periods(filings: Sequence[Listed13F], n: int = N_QUARTERS) -> list[str]:
    """Most recent ``n`` periods with an original 13F-HR (newest first)."""
    return sorted({f.period for f in filings if f.form == "13F-HR"}, reverse=True)[:n]


@dataclass
class FilingDocs:
    listed: Listed13F
    cover: CoverPage | None = None
    rows: list[InfoRow] | None = None
    info_name: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PeriodHoldings:
    period: str
    positions: dict[str, Position]
    options: dict[str, Any]
    principal: dict[str, Any]
    sources: list[dict[str, Any]]
    events: list[dict[str, Any]]
    base: Listed13F | None
    last_acceptance: str
    value_scale: int = 1  # 1000 when the filer's values were confirmed to be in thousands


def resolve_period(cik: str, period: str, docs: Sequence[FilingDocs]) -> PeriodHoldings:
    """Apply 13F-HR + 13F-HR/A of one period in acceptance order (RESTATEMENT replaces,
    NEW HOLDINGS adds) and consolidate the resulting rows by CUSIP."""
    ordered = sorted(docs, key=lambda d: (d.listed.acceptance, d.listed.accession))
    rows: list[tuple[str, InfoRow]] = []
    sources: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    base: Listed13F | None = None
    for d in ordered:
        events.extend(d.events)
        f = d.listed
        amend = f.form == "13F-HR/A" or bool(d.cover and d.cover.is_amendment)
        atype = d.cover.amendment_type if d.cover else None
        src = {"accession": f.accession, "form": f.form, "filing_date": f.filing_date,
               "acceptance_utc": f.acceptance or None, "amendment_type": atype if amend else None,
               "report_type": d.cover.report_type if d.cover else None,
               "n_rows": len(d.rows) if d.rows is not None else None,
               "table_entry_total": d.cover.table_entry_total if d.cover else None,
               "table_value_total": d.cover.table_value_total if d.cover else None,
               "sec_url": sec_index_url(cik, f.accession), "role": "skipped"}
        sources.append(src)
        if d.rows is None:
            continue  # no information table (13F NOTICE or fetch failure, already logged)
        tagged = [(f.accession, r) for r in d.rows]
        if not amend or atype == "RESTATEMENT":
            for s in sources[:-1]:
                if s["role"] in ("base", "added"):
                    s["role"] = "superseded"
            rows, base = tagged, f
            src["role"] = "base"
        elif atype == "NEW HOLDINGS":
            have = {r.cusip for _, r in rows if r.cusip}
            new = {r.cusip for r in d.rows if r.cusip}
            overlap = len(new & have)
            if new and overlap >= 2 and overlap / len(new) >= NEW_HOLDINGS_OVERLAP:
                events.append(_event(
                    "new_holdings_treated_as_restatement",
                    f"13F-HR/A NEW HOLDINGS repite {overlap} de {len(new)} CUSIPs ya "
                    "declarados: se trata como RESTATEMENT (sumarlo duplicaría el período)",
                    accession=f.accession, cik=cik))
                for s in sources[:-1]:
                    if s["role"] in ("base", "added"):
                        s["role"] = "superseded"
                rows, base = tagged, f
                src["role"], src["inferred_restatement"] = "base", True
            else:
                rows.extend(tagged)
                src["role"] = "added"
        else:
            events.append(_event("amendment_type_unknown",
                                 f"13F-HR/A con amendmentType={atype!r}: no aplicado",
                                 accession=f.accession, cik=cik))
        if d.cover and d.cover.table_entry_total is not None and \
                d.cover.table_entry_total != len(d.rows):
            events.append(_event("entry_total_mismatch",
                                 f"tableEntryTotal={d.cover.table_entry_total} vs "
                                 f"{len(d.rows)} filas", accession=f.accession, cik=cik,
                                 severity="info"))
    c = consolidate(rows, cik)
    return PeriodHoldings(period, c.positions, c.options, c.principal, sources,
                          events + c.events, base,
                          max((d.listed.acceptance for d in ordered), default=""))


def _implied(p: Position) -> float | None:
    return p.value / p.shares if p.shares > 0 and p.value > 0 else None


def reconcile_value_units(results: Sequence[ManagerResult]) -> None:
    """Detect filers that still report ``value`` in thousands and, only when the 13F filings of
    OTHER managers confirm it, rescale x1000 (``value_scale``) with a quality event."""
    def median_price(ph: PeriodHoldings) -> float | None:
        xs = [x for x in map(_implied, ph.positions.values()) if x is not None]
        return statistics.median(xs) if len(xs) >= 3 else None

    suspect = [(r, ph) for r in results for ph in r.periods
               if (m := median_price(ph)) is not None and m < THOUSANDS_MEDIAN_PRICE]
    ids = {id(ph) for _, ph in suspect}
    ref: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in results:
        for ph in r.periods:
            if id(ph) in ids:
                continue
            for c, p in ph.positions.items():
                if (x := _implied(p)) is not None:
                    ref[(ph.period, c)].append(x)
    for r, ph in suspect:
        ratios = [statistics.median(ref[(ph.period, c)]) / x for c, p in ph.positions.items()
                  if (ph.period, c) in ref and (x := _implied(p)) is not None]
        acc = ph.base.accession if ph.base else None
        med = median_price(ph)
        if len(ratios) >= 2 and THOUSANDS_RATIO[0] <= statistics.median(ratios) \
                <= THOUSANDS_RATIO[1]:
            for p in ph.positions.values():
                p.value *= 1000
            for bucket in (ph.options, ph.principal):
                for k in bucket:
                    if k.endswith("value_usd"):
                        bucket[k] *= 1000
            ph.value_scale = 1000
            r.events.append(_event(
                "value_in_thousands_rescaled",
                f"{ph.period}: precio implícito mediano {med:.4f} USD; cociente mediano vs. "
                f"otros 13F {statistics.median(ratios):.0f} en {len(ratios)} CUSIPs: x1000",
                accession=acc, cik=r.manager.cik))
        else:
            r.events.append(_event(
                "value_possibly_in_thousands",
                f"{ph.period}: precio implícito mediano {med:.4f} USD sin confirmación "
                f"cruzada suficiente ({len(ratios)} CUSIPs comparables): sin reescalar",
                accession=acc, cik=r.manager.cik))


# ----------------------------------------------------------------------------
# Deltas
# ----------------------------------------------------------------------------


def classify(prev_shares: int, curr_shares: int, threshold: float = CHANGE_THRESHOLD) -> str:
    if prev_shares <= 0 and curr_shares > 0:
        return "NEW"
    if prev_shares > 0 and curr_shares <= 0:
        return "SOLD_OUT"
    change = (curr_shares - prev_shares) / prev_shares
    if change > threshold:
        return "ADD"
    if change < -threshold:
        return "REDUCE"
    return "HOLD"


def _possible_split(prev: int, curr: int) -> bool:
    if prev <= 0 or curr <= 0:
        return False
    r = curr / prev if curr >= prev else prev / curr
    return r >= 1.9 and abs(r - round(r)) <= 0.002 * r


def compute_deltas(curr: PeriodHoldings, prev: PeriodHoldings | None) -> list[dict[str, Any]]:
    """One row per CUSIP of Q_curr (+ SOLD_OUT rows of Q_prev), largest weight first."""
    tot_c = sum(p.value for p in curr.positions.values())
    tot_p = sum(p.value for p in prev.positions.values()) if prev else 0
    out = []
    keys = list(curr.positions)
    if prev is not None:
        keys += [k for k in prev.positions if k not in curr.positions]
    for k in keys:
        c = curr.positions.get(k)
        p = prev.positions.get(k) if prev else None
        cs, ps = (c.shares if c else 0), (p.shares if p else 0)
        action = classify(ps, cs) if prev is not None else None
        ref = c or p
        assert ref is not None
        out.append({
            "cusip": k, "name": ref.name, "title": ref.title,
            "shares": cs, "value_usd": c.value if c else 0,
            "weight_pct": round(100 * c.value / tot_c, 4) if c and tot_c else 0.0,
            "prev_shares": ps if prev is not None else None,
            "prev_value_usd": (p.value if p else 0) if prev is not None else None,
            "prev_weight_pct": (round(100 * p.value / tot_p, 4) if p and tot_p else 0.0)
            if prev is not None else None,
            "action": action,
            "shares_change_pct": round(100 * (cs - ps) / ps, 2) if prev is not None and ps
            else None,
            "possible_split": _possible_split(ps, cs) if action in ("ADD", "REDUCE") else False,
            "n_rows": c.n_rows if c else 0,
        })
    out.sort(key=lambda x: (-x["weight_pct"], -(x["prev_weight_pct"] or 0), x["cusip"]))
    return out


# ----------------------------------------------------------------------------
# EDGAR fetch (submissions, company_tickers, accession documents)
# ----------------------------------------------------------------------------


def _age_hours(path: Path, now_ts: float) -> float:
    return (now_ts - path.stat().st_mtime) / 3600


def resolve_submissions(client: SecClient, cik: str, live_root: Path, max_age_hours: float,
                        now_ts: float | None = None) -> tuple[dict[str, Any] | None, str]:
    """``data/live/13f/submissions/CIK{cik}.json``: fresh cache -> network refresh (written
    atomically) -> stale copy if the refresh fails."""
    now_ts = _time.time() if now_ts is None else now_ts
    path = live_root / SUBMISSIONS_DIRNAME / f"CIK{cik}.json"
    cached = path.is_file()
    if cached and _age_hours(path, now_ts) <= max_age_hours:
        return json.loads(path.read_bytes()), "cache"
    try:
        content = client.get_uncached(SUBMISSIONS_URL.format(cik=cik))
        sub = json.loads(content)
        _write_bytes_atomic(path, content)
        return sub, "network_refresh" if cached else "network"
    except (SecHttpError, ValueError) as exc:
        if cached:
            return json.loads(path.read_bytes()), "stale_cache"
        code = getattr(exc, "status_code", None)
        return None, f"failed_{'http_' + str(code) if code is not None else type(exc).__name__}"


def load_company_tickers(client: SecClient | None, live_root: Path,
                         now_ts: float | None = None) -> tuple[dict[str, str], str]:
    """SEC ``company_tickers.json`` -> {normalized ticker: issuer_cik}, refreshed weekly."""
    now_ts = _time.time() if now_ts is None else now_ts
    path = live_root / COMPANY_TICKERS_FILE
    source = "cache"
    if client is not None and (not path.is_file()
                               or _age_hours(path, now_ts) > 24 * COMPANY_TICKERS_MAX_AGE_DAYS):
        try:
            content = client.get_uncached(COMPANY_TICKERS_URL)
            json.loads(content)
            _write_bytes_atomic(path, content)
            source = "network"
        except (SecHttpError, ValueError) as exc:
            source = f"stale_cache ({type(exc).__name__})" if path.is_file() else "unavailable"
    if not path.is_file():
        return {}, "unavailable"
    raw = json.loads(path.read_bytes())
    out: dict[str, str] = {}
    for row in raw.values() if isinstance(raw, dict) else raw:
        t = norm_ticker(row.get("ticker"))
        if t and t not in out:  # first entry wins (company_tickers lists the primary first)
            out[t] = f"{int(row['cik_str']):010d}"
    return out, source


def raw_relpath(cik: str, accession: str, name: str) -> str:
    return f"{RAW_DIRNAME}/{cik}/{accession}/{name}"


def fetch_docs(client: SecClient, cik: str, f: Listed13F) -> FilingDocs:
    """index.json -> primary_doc.xml + information table XML (all cached as-filed).
    Never raises: failures become quality events."""
    d = FilingDocs(f)
    base = ARCHIVE_BASE.format(cik=int(cik), acc=f.accession.replace("-", ""))
    try:
        idx = json.loads(client.fetch(base + "index.json",
                                      raw_relpath(cik, f.accession, "index.json")).read_bytes())
        names = [it["name"] for it in (idx.get("directory") or {}).get("item", [])
                 if isinstance(it, dict) and it.get("name")]
    except (SecHttpError, ValueError, KeyError) as exc:
        d.events.append(_event("index_unavailable", f"{type(exc).__name__}: {exc}",
                               accession=f.accession, cik=cik, severity="error"))
        return d
    lower = {n.lower(): n for n in names}
    primary = lower.get("primary_doc.xml")
    if primary:
        try:
            d.cover = parse_primary_doc(client.fetch(
                base + primary, raw_relpath(cik, f.accession, primary)).read_bytes())
        except (SecHttpError, etree.XMLSyntaxError, ValueError) as exc:
            d.events.append(_event("primary_doc_unreadable", f"{type(exc).__name__}: {exc}",
                                   accession=f.accession, cik=cik))
    xmls = [n for n in names if n.lower().endswith(".xml") and n != primary]
    xmls.sort(key=lambda n: (0 if "info" in n.lower() else 1, n))
    for name in xmls:
        try:
            content = client.fetch(base + name, raw_relpath(cik, f.accession, name)).read_bytes()
        except SecHttpError as exc:
            d.events.append(_event("infotable_fetch_failed", f"{name}: HTTP {exc.status_code}",
                                   accession=f.accession, cik=cik))
            continue
        if is_information_table(content):
            try:
                d.rows, d.info_name = parse_info_table(content), name
            except etree.XMLSyntaxError as exc:
                d.events.append(_event("infotable_unparseable", f"{name}: {exc}",
                                       accession=f.accession, cik=cik, severity="error"))
            break
    if d.rows is None:
        rt = d.cover.report_type if d.cover else None
        notice = bool(rt and "NOTICE" in rt.upper())
        d.events.append(_event("infotable_missing",
                               f"sin tabla de tenencias (reportType={rt!r})",
                               accession=f.accession, cik=cik,
                               severity="info" if notice else "error"))
    return d


@dataclass
class ManagerResult:
    manager: Manager
    status: str  # ok | no_13f | failed
    message: str | None = None
    submissions_source: str | None = None
    edgar_name_now: str | None = None
    periods: list[PeriodHoldings] = field(default_factory=list)
    filings: list[Listed13F] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    pages_read: int = 0


def process_manager(client: SecClient, m: Manager, live_root: Path,
                    max_age_hours: float) -> ManagerResult:
    """Never raises."""
    try:
        sub, source = resolve_submissions(client, m.cik, live_root, max_age_hours)
        if sub is None:
            return ManagerResult(m, "failed", f"submissions unavailable ({source})", source)

        def page(name: str) -> dict[str, Any]:
            return json.loads(client.fetch(SUBMISSIONS_PAGE_URL.format(name=name),
                                           f"{SUBMISSIONS_DIRNAME}/pages/{name}").read_bytes())

        filings, pages = list_13f(sub, page)
        periods = select_periods(filings)
        res = ManagerResult(m, "ok", None, source, sub.get("name"), filings=filings,
                            pages_read=pages)
        if not periods:
            res.status, res.message = "no_13f", "sin 13F-HR original en submissions"
            return res
        for period in periods:
            docs = [fetch_docs(client, m.cik, f) for f in filings if f.period == period]
            res.periods.append(resolve_period(m.cik, period, docs))
        for ph in res.periods:
            res.events.extend(ph.events)
        if len(res.periods) == 2 and not _consecutive(res.periods[1].period,
                                                      res.periods[0].period):
            res.events.append(_event("period_gap", f"Q_prev {res.periods[1].period} no es el "
                                     f"trimestre anterior a {res.periods[0].period}",
                                     cik=m.cik, severity="info"))
        return res
    except Exception as exc:  # one manager never breaks the run
        log.exception("13F %s failed", m.display_name)
        return ManagerResult(m, "failed", f"{type(exc).__name__}: {exc}"[:300])


def _consecutive(prev: str, curr: str) -> bool:
    py, pm = int(prev[:4]), int(prev[5:7])
    cy, cm = int(curr[:4]), int(curr[5:7])
    return (cy * 12 + cm) - (py * 12 + pm) == 3


# ----------------------------------------------------------------------------
# CUSIP -> ticker (OpenFIGI) -> issuer_cik (SEC company_tickers.json)
# ----------------------------------------------------------------------------


class OpenFigi:
    """Minimal, polite OpenFIGI v3 mapping client (free tier unless an API key is given)."""

    def __init__(self, api_key: str | None = None, *, max_requests: int = DEFAULT_FIGI_MAX_REQUESTS,
                 transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = _time.sleep,
                 clock: Callable[[], float] = _time.monotonic, timeout: float = 30.0) -> None:
        self.has_key = bool(api_key)
        self.batch_size = 100 if api_key else 10
        self.interval = 0.25 if api_key else 2.5  # 25 req / 6 s with key, 25 req / min without
        self.max_requests = max_requests
        self.requests = 0
        self.status = "ok"
        self._sleep, self._clock = sleep, clock
        self._last: float | None = None
        headers = {"Content-Type": "application/json", "User-Agent": OPENFIGI_USER_AGENT}
        if api_key:
            headers["X-OPENFIGI-APIKEY"] = api_key
        self._http = httpx.Client(headers=headers, timeout=timeout, transport=transport)

    def close(self) -> None:
        self._http.close()

    def _pace(self) -> None:
        if self._last is not None:
            wait = self.interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def map_jobs(self, jobs: list[dict[str, str]]) -> list[dict[str, Any]] | None:
        """One POST of <= ``batch_size`` jobs; ``None`` (and ``status`` set) if unavailable.

        A request-level error (HTTP 200 with a single ``{"error": ...}`` for a multi-job batch,
        seen in production) is retried once; if it persists, every job gets that error so the
        caller can bisect the batch instead of aborting the whole run."""
        request_errors = 0
        for _ in range(3):
            if self.requests >= self.max_requests:
                self.status = "budget_exhausted"
                return None
            self._pace()
            try:
                r = self._http.post(OPENFIGI_URL, json=jobs)
            except httpx.HTTPError as exc:
                self.status = f"unavailable ({type(exc).__name__})"
                return None
            self.requests += 1
            if r.status_code == 429:
                reset = r.headers.get("ratelimit-reset", "")
                self._sleep(min(65.0, float(reset)) if reset.isdigit() else 60.0)
                continue
            if r.status_code >= 400:
                self.status = f"http_{r.status_code}"
                return None
            try:
                data = r.json()
            except ValueError:
                data = None
            if (isinstance(data, list) and len(data) == 1 and len(jobs) > 1
                    and isinstance(data[0], dict) and data[0].get("error")):
                request_errors += 1
                if request_errors < 2:
                    continue
                log.info("OpenFIGI request-level error for %d jobs: bisecting", len(jobs))
                return [dict(data[0]) for _ in jobs]
            if not isinstance(data, list) or len(data) != len(jobs):
                log.warning("OpenFIGI unexpected response (HTTP %s): %.200s", r.status_code, r.text)
                self.status = "bad_response"
                return None
            return data
        self.status = "rate_limited"
        return None


def _pick_figi(items: list[dict[str, Any]]) -> dict[str, Any]:
    eq = [x for x in items if x.get("marketSector") == "Equity"] or items
    us = [x for x in eq if x.get("exchCode") == "US"]
    return (us or eq)[0]


def _needs_lookup(entry: dict[str, Any] | None, now: datetime) -> bool:
    if entry is None:
        return True
    if entry.get("status") == "mapped":
        return False
    try:
        when = datetime.fromisoformat(entry.get("resolved_at") or "")
    except ValueError:
        return True
    return now - when > timedelta(days=FIGI_RETRY_MISS_DAYS)


def resolve_cusips(cusips: Sequence[str], cmap: dict[str, dict[str, Any]], figi: OpenFigi | None,
                   now: datetime) -> dict[str, Any]:
    """Fill ``cmap`` for ``cusips`` (priority order) within the OpenFIGI budget. Never raises."""
    todo = [c for c in dict.fromkeys(cusips) if _needs_lookup(cmap.get(c), now)]
    stats = {"to_lookup": len(todo), "mapped_us": 0, "mapped_any": 0, "not_found": 0,
             "job_errors": 0, "pending": len(todo)}
    if figi is None or not todo:
        return stats
    stamp = now.isoformat()

    def store(c: str, item: dict[str, Any], source: str) -> None:
        cmap[c] = {"status": "mapped", "ticker": item.get("ticker"),
                   "figi_name": item.get("name"), "exch_code": item.get("exchCode"),
                   "figi": item.get("figi"), "composite_figi": item.get("compositeFIGI"),
                   "security_type": item.get("securityType"),
                   "market_sector": item.get("marketSector"), "source": source,
                   "resolved_at": stamp}

    def run_pass(batch: list[str], us_only: bool) -> tuple[list[str], bool]:
        jobs = [{"idType": "ID_CUSIP", "idValue": c, **({"exchCode": "US"} if us_only else {})}
                for c in batch]
        res = figi.map_jobs(jobs)
        if res is None:
            return [], False
        if len(batch) > 1 and all(isinstance(r, dict) and r.get("error") and not r.get("data")
                                  for r in res):  # request-level error: isolate the bad job
            half = len(batch) // 2
            m1, ok1 = run_pass(batch[:half], us_only)
            if not ok1:
                return m1, False
            m2, ok2 = run_pass(batch[half:], us_only)
            return m1 + m2, ok2
        misses = []
        for c, r in zip(batch, res, strict=True):
            data = r.get("data") if isinstance(r, dict) else None
            if data:
                store(c, _pick_figi(data), "openfigi_us" if us_only else "openfigi_any")
                stats["mapped_us" if us_only else "mapped_any"] += 1
            elif isinstance(r, dict) and r.get("error"):
                stats["job_errors"] += 1  # not cached: retried next run
            else:
                misses.append(c)
        return misses, True

    done = 0
    for i in range(0, len(todo), figi.batch_size):
        batch = todo[i:i + figi.batch_size]
        misses, ok = run_pass(batch, True)
        if not ok:
            break
        done += len(batch)
        for j in range(0, len(misses), figi.batch_size):
            sub = misses[j:j + figi.batch_size]
            still, ok2 = run_pass(sub, False)
            if not ok2:  # budget / outage mid-fallback: retried next run (not cached)
                done -= len(sub)
                break
            for c in still:
                cmap[c] = {"status": "not_found", "resolved_at": stamp}
                stats["not_found"] += 1
        if figi.status != "ok":
            break
    stats["pending"] = len(todo) - done
    return stats


def load_cusip_map(live_root: Path) -> dict[str, dict[str, Any]]:
    path = live_root / CUSIP_MAP_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        log.warning("cusip_map.json unreadable: starting a new map (old file kept as .bad)")
        os.replace(path, path.with_suffix(".json.bad"))
        return {}
    return data.get("cusips", {}) if isinstance(data, dict) else {}


def security_ids(cusip: str, cmap: dict[str, dict[str, Any]], ticker_ciks: dict[str, str]
                 ) -> dict[str, Any]:
    e = cmap.get(cusip)
    if not e:
        return {"ticker": None, "issuer_cik": None, "mapping": "pending"}
    if e.get("status") != "mapped":
        return {"ticker": None, "issuer_cik": None, "mapping": e.get("status", "pending")}
    t = norm_ticker(e.get("ticker"))
    us = e.get("exch_code") in US_EXCH_CODES
    return {"ticker": t, "issuer_cik": ticker_ciks.get(t) if t and us else None,
            "mapping": "mapped" if us else "mapped_non_us"}


# ----------------------------------------------------------------------------
# Payloads
# ----------------------------------------------------------------------------


def manager_entry(m: Manager) -> dict[str, Any]:
    return {"cik": m.cik, "edgar_name": m.edgar_name, "display_name": m.display_name,
            "known_for": m.known_for, "focus": m.focus, "focus_label": FOCUS[m.focus],
            "sec_filings_url": EDGAR_13F_URL.format(cik=m.cik)}


def _counts(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    c = Counter(r["action"] for r in rows if r["action"])
    return {a: c.get(a, 0) for a in ACTIONS}


def manager_detail(res: ManagerResult, cmap: dict[str, dict[str, Any]],
                   ticker_ciks: dict[str, str]) -> dict[str, Any]:
    m = res.manager
    out: dict[str, Any] = {**manager_entry(m), "schema_version": SCHEMA_VERSION,
                           "status": res.status, "message": res.message,
                           "edgar_name_now": res.edgar_name_now,
                           "submissions_source": res.submissions_source}
    curr = res.periods[0] if res.periods else None
    prev = res.periods[1] if len(res.periods) > 1 else None
    holdings = compute_deltas(curr, prev) if curr else []
    for h in holdings:
        h.update(security_ids(h["cusip"], cmap, ticker_ciks))
    held = [h for h in holdings if h["shares"] > 0]
    base = curr.base if curr else None
    out.update({
        "period": curr.period if curr else None, "prev_period": prev.period if prev else None,
        "periods_consecutive": bool(curr and prev and _consecutive(prev.period, curr.period)),
        "filing_date": base.filing_date if base else None,
        "acceptance_utc": (base.acceptance or None) if base else None,
        "accession": base.accession if base else None,
        "sec_url": sec_index_url(m.cik, base.accession) if base else None,
        "last_acceptance_utc": (curr.last_acceptance or None) if curr else None,
        "value_usd": sum(h["value_usd"] for h in held),
        "prev_value_usd": sum(p.value for p in prev.positions.values()) if prev else None,
        "n_positions": len(held),
        "n_positions_mapped": sum(h["ticker"] is not None for h in held),
        "counts": _counts(holdings),
        "options": curr.options if curr else None, "principal": curr.principal if curr else None,
        "value_scale": curr.value_scale if curr else 1,
        "prev_value_scale": prev.value_scale if prev else None,
        "amendments_applied": sum(1 for ph in res.periods for s in ph.sources
                                  if s["form"] == "13F-HR/A" and s["role"] in ("base", "added")),
        "filings": [{"period": ph.period, "sources": ph.sources} for ph in res.periods],
        "quality_events": res.events,
        "holdings": holdings,
    })
    return out


def manager_summary(d: dict[str, Any]) -> dict[str, Any]:
    held = [h for h in d.get("holdings", []) if h["shares"] > 0]
    keep = ("cik", "edgar_name", "display_name", "known_for", "focus", "focus_label",
            "sec_filings_url", "status", "message", "period", "prev_period",
            "periods_consecutive", "filing_date", "acceptance_utc", "accession", "sec_url",
            "value_usd", "prev_value_usd", "n_positions", "n_positions_mapped", "counts",
            "amendments_applied", "value_scale")
    s = {k: d.get(k) for k in keep}
    s["top3"] = [{"cusip": h["cusip"], "ticker": h["ticker"], "name": h["name"],
                  "issuer_cik": h["issuer_cik"], "weight_pct": h["weight_pct"]}
                 for h in held[:3]]
    s["n_quality_events"] = len(d.get("quality_events", []))
    return s


def build_consensus(details: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per CUSIP held in Q_curr by >= 1 manager or sold out in Q_curr."""
    rows: dict[str, dict[str, Any]] = {}
    names: dict[str, Counter[str]] = defaultdict(Counter)
    for idx, d in enumerate(details):
        if d["status"] != "ok":
            continue
        for h in d["holdings"]:
            r = rows.setdefault(h["cusip"], {
                "cusip": h["cusip"], "ticker": h["ticker"], "issuer_cik": h["issuer_cik"],
                "mapping": h["mapping"], "title": h["title"], "n_holders": 0, "value_usd": 0,
                **{f"n_{a.lower()}": 0 for a in ACTIONS}, "holders": []})
            names[h["cusip"]][h["name"]] += 1
            if h["action"]:
                r[f"n_{h['action'].lower()}"] += 1
            if h["shares"] > 0:
                r["n_holders"] += 1
                r["value_usd"] += h["value_usd"]
            r["holders"].append({"m": idx, "w": h["weight_pct"], "a": h["action"],
                                 "c": h["shares_change_pct"], "v": h["value_usd"]})
    out = []
    for c, r in rows.items():
        r["name"] = names[c].most_common(1)[0][0]
        r["net_buyers"] = r["n_new"] + r["n_add"] - r["n_reduce"] - r["n_sold_out"]
        r["max_weight_pct"] = max((h["w"] for h in r["holders"]), default=0.0)
        r["holders"].sort(key=lambda h: (-h["w"], h["m"]))
        out.append(r)
    out.sort(key=lambda r: (-r["n_holders"], -r["value_usd"], r["cusip"]))
    return out


def no_data_payload() -> dict[str, Any]:
    """What the API / static site serve before the first 13F run (never a 5xx)."""
    return {
        "schema_version": SCHEMA_VERSION, "status": "no_data", "generated_at_utc": None,
        "latest_period": None, "managers_monitored": len(REGISTRY), "managers_ok": 0,
        "managers_current": 0, "total_value_usd": 0, "n_securities": 0,
        "limitations": LIMITATIONS, "rules": RULES_TEXT, "focus_labels": FOCUS,
        "change_threshold_pct": CHANGE_THRESHOLD * 100,
        "cusip_mapping": None, "quality": {"n_events": 0, "by_code": {}},
        "managers": [{**manager_entry(m), "status": "pending"} for m in REGISTRY],
        "consensus": [], "filings_recent": [],
    }


def build_payload(details: Sequence[dict[str, Any]], *, generated: datetime,
                  mapping: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    ok = [d for d in details if d["status"] == "ok"]
    periods = Counter(d["period"] for d in ok if d["period"])
    latest = max(periods) if periods else None
    consensus = build_consensus(details)
    events = [e for d in details for e in d.get("quality_events", [])]
    since = (generated - timedelta(days=RECENT_FILINGS_DAYS)).date().isoformat()
    recent = []
    for d in ok:
        for f in d["filings"][:1]:  # Q_curr only
            for s in f["sources"]:
                if s["filing_date"] and s["filing_date"] >= since and s["role"] != "skipped":
                    recent.append({"manager_cik": d["cik"], "display_name": d["display_name"],
                                   "period": f["period"], "accession": s["accession"],
                                   "form": s["form"], "amendment_type": s["amendment_type"],
                                   "filing_date": s["filing_date"],
                                   "acceptance_utc": s["acceptance_utc"],
                                   "sec_url": s["sec_url"], "value_usd": d["value_usd"],
                                   "n_positions": d["n_positions"], "counts": d["counts"]})
    recent.sort(key=lambda x: (x["acceptance_utc"] or "", x["accession"]), reverse=True)
    held = [r for r in consensus if r["n_holders"] > 0]
    return {
        "schema_version": SCHEMA_VERSION, "status": "ok",
        "generated_at_utc": generated.isoformat(), "latest_period": latest,
        "periods": dict(sorted(periods.items(), reverse=True)),
        "managers_monitored": len(REGISTRY), "managers_ok": len(ok),
        "managers_current": periods.get(latest, 0) if latest else 0,
        "total_value_usd": sum(d["value_usd"] for d in ok), "n_securities": len(held),
        "limitations": LIMITATIONS, "rules": RULES_TEXT, "focus_labels": FOCUS,
        "change_threshold_pct": CHANGE_THRESHOLD * 100,
        "cusip_mapping": mapping,
        "quality": {"n_events": len(events),
                    "by_code": dict(Counter(e["code"] for e in events).most_common())},
        **extra,
        "managers": [manager_summary(d) for d in details],
        "consensus": consensus, "filings_recent": recent,
    }


# ----------------------------------------------------------------------------
# Serving (API == static export): payload + live cross with the Radar
# ----------------------------------------------------------------------------


def load_payload(serving_dir: Path) -> dict[str, Any]:
    path = Path(serving_dir) / SERVING_FILE
    if not path.is_file():
        return no_data_payload()
    return json.loads(path.read_text(encoding="utf-8"))


def manager_ciks(serving_dir: Path) -> list[str]:
    d = Path(serving_dir) / MANAGERS_DIRNAME
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json") if p.stem in REGISTRY_BY_CIK)


TIER_RANK = {"primary_cluster": 0, "watch_cluster_2": 1, "flagged_identical_price": 2,
             "large_single_buy": 3}


@dataclass(frozen=True)
class RadarIndex:
    """Radar facts per issuer from the active sync (``None`` tables -> empty index)."""

    by_cik: dict[str, dict[str, Any]]
    by_ticker: dict[str, str]  # normalized ticker -> issuer_cik (only issuers of the sync)

    def lookup(self, issuer_cik: str | None, ticker: str | None) -> dict[str, Any] | None:
        if issuer_cik and issuer_cik in self.by_cik:
            return self.by_cik[issuer_cik]
        t = norm_ticker(ticker)
        if t and t in self.by_ticker:
            return self.by_cik[self.by_ticker[t]]
        return None


def radar_index(tables: dict[str, Any] | None) -> RadarIndex:
    if not tables or "issuers" not in tables:
        return RadarIndex({}, {})
    import polars as pl  # local: keeps this module importable without the serving stack

    tx = tables["transactions"].filter(pl.col("passed_l5_clean"))
    buyers: dict[str, Counter[str]] = defaultdict(Counter)
    for r in tx.select("issuer_cik", "owner_names", "value_usd").iter_rows(named=True):
        for n in r["owner_names"] or []:
            buyers[r["issuer_cik"]][n] += r["value_usd"] or 0.0
    by_cik: dict[str, dict[str, Any]] = {}
    by_ticker: dict[str, str] = {}
    for r in tables["issuers"].iter_rows(named=True):
        cik = r["issuer_cik"]
        tiers = [t for t in TIER_RANK if (r.get(f"n_{t}") or 0) > 0]
        by_cik[cik] = {
            "issuer_cik": cik, "ticker": r["ticker"], "name": r["edgar_name"] or r["issuer_name"],
            "has_dossier": True, "n_clean_rows": r["n_clean_rows"] or 0,
            "clean_usd": r["clean_usd"] or 0.0, "tiers": tiers,
            "best_tier": tiers[0] if tiers else None,
            "has_l5": (r["n_clean_rows"] or 0) > 0,
            "buyers": [n for n, _ in buyers[cik].most_common(3)],
            "n_buyers": len(buyers[cik]),
            "last_acceptance_et": r["last_acceptance_et"],
        }
        for t in [r["ticker"], *(r["edgar_tickers"] or [])]:
            nt = norm_ticker(t)
            if nt:
                by_ticker.setdefault(nt, cik)
    return RadarIndex(by_cik, by_ticker)


def _radar_brief(info: dict[str, Any] | None) -> dict[str, Any] | None:
    if info is None:
        return None
    return {k: info[k] for k in ("issuer_cik", "has_dossier", "has_l5", "n_clean_rows",
                                 "clean_usd", "best_tier", "tiers", "buyers", "n_buyers",
                                 "last_acceptance_et")}


def serve_payload(serving_dir: Path, tables: dict[str, Any] | None) -> dict[str, Any]:
    """``GET /api/superinvestors`` == ``dist/data/superinvestors.json``: the stored payload +
    the live cross with the active Radar sync (consensus ``radar`` + ``crosses``)."""
    p = load_payload(serving_dir)
    idx = radar_index(tables)
    for r in p["consensus"]:
        r["radar"] = _radar_brief(idx.lookup(r["issuer_cik"], r["ticker"]))
    groups: dict[str, dict[str, Any]] = {}
    for r in p["consensus"]:
        info = r["radar"]
        if r["n_holders"] == 0 or info is None or not info["has_l5"]:
            continue
        g = groups.setdefault(info["issuer_cik"], {
            "issuer_cik": info["issuer_cik"], "radar": info,
            "ticker": idx.by_cik[info["issuer_cik"]]["ticker"] or r["ticker"],
            "name": idx.by_cik[info["issuer_cik"]]["name"] or r["name"],
            "securities": [], "holders": [], "value_usd": 0})
        g["securities"].append({"cusip": r["cusip"], "ticker": r["ticker"], "title": r["title"]})
        g["value_usd"] += r["value_usd"]
        g["holders"].extend({**h, "cusip": r["cusip"], "ticker": r["ticker"]}
                            for h in r["holders"] if h["a"] != "SOLD_OUT")
    crosses = []
    for g in groups.values():
        g["n_managers"] = len({h["m"] for h in g["holders"]})
        g["holders"].sort(key=lambda h: (-h["w"], h["m"]))
        crosses.append(g)
    crosses.sort(key=lambda g: (TIER_RANK.get(g["radar"]["best_tier"] or "", 9),
                                -g["n_managers"], -g["radar"]["clean_usd"], g["issuer_cik"]))
    p["crosses"] = crosses
    p["n_crosses"] = len(crosses)
    p["radar_synced"] = bool(idx.by_cik)
    return p


def serve_manager(serving_dir: Path, cik: str, tables: dict[str, Any] | None
                  ) -> dict[str, Any] | None:
    """``GET /api/superinvestors/{cik}`` == ``dist/data/managers/{cik}.json`` (+ Radar badge per
    holding), or ``None`` if the manager has no file."""
    if cik not in REGISTRY_BY_CIK:
        return None
    path = Path(serving_dir) / MANAGERS_DIRNAME / f"{cik}.json"
    if not path.is_file():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    idx = radar_index(tables)
    for h in d["holdings"]:
        h["radar"] = _radar_brief(idx.lookup(h["issuer_cik"], h["ticker"]))
    return d


def superinvestor_keys(serving_dir: Path) -> tuple[set[str], set[str]]:
    """(issuer_ciks, normalized tickers) held in Q_curr by >= 1 manager: the Radar filter
    ``superinvestors_only`` (``app.js`` builds the same sets from ``superinvestors.json``)."""
    ciks, tickers = set(), set()
    for r in load_payload(serving_dir)["consensus"]:
        if r["n_holders"] > 0:
            if r["issuer_cik"]:
                ciks.add(r["issuer_cik"])
            t = norm_ticker(r["ticker"])
            if t:
                tickers.add(t)
    return ciks, tickers


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------


def _cusip_priority(results: Sequence[ManagerResult]) -> list[str]:
    """Held CUSIPs first (by number of managers, then aggregate value), then the CUSIPs only
    sold out in Q_curr (by their Q_prev value): the consensus is mapped before the tail."""
    n: Counter[str] = Counter()
    v: Counter[str] = Counter()
    sold: Counter[str] = Counter()
    for r in results:
        curr = r.periods[0].positions if r.periods else {}
        for c, p in curr.items():
            n[c] += 1
            v[c] += p.value
        for c, p in (r.periods[1].positions if len(r.periods) > 1 else {}).items():
            if c not in curr:
                sold[c] += p.value
    keys = set(n) | set(sold)
    return sorted(keys, key=lambda c: (-n[c], -v[c], -sold[c], c))


def run(*, live_root: Path = LIVE_ROOT, rate: float = DEFAULT_RATE,
        workers: int = DEFAULT_WORKERS, client: SecClient | None = None,
        figi: OpenFigi | None = None, use_figi: bool = True,
        submissions_max_age_hours: float = DEFAULT_SUBMISSIONS_MAX_AGE_HOURS,
        figi_max_requests: int = DEFAULT_FIGI_MAX_REQUESTS, now: datetime | None = None,
        registry: Sequence[Manager] = REGISTRY) -> dict[str, Any]:
    t0 = _time.monotonic()
    live_root = check_live_root(Path(live_root))
    if not 0 < rate <= MAX_RATE:
        raise ValueError(f"rate must be in (0, {MAX_RATE}] req/s")
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be in [1, {MAX_WORKERS}]")
    if submissions_max_age_hours < 0 or figi_max_requests < 0:
        raise ValueError("submissions_max_age_hours and figi_max_requests must be >= 0")
    generated = now or datetime.now(UTC)
    own_client = client is None
    client = client or SecClient(cache_root=live_root, rate_limiter=RateLimiter.from_rate(rate))
    if Path(client.cache_root).resolve() != live_root.resolve():
        raise IsolationError(f"client cache_root {client.cache_root} is not {live_root}")
    own_figi = figi is None and use_figi
    if own_figi:
        figi = OpenFigi(os.environ.get("OPENFIGI_API_KEY") or None,
                        max_requests=figi_max_requests)
    try:
        ticker_ciks, tickers_source = load_company_tickers(client, live_root)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda m: process_manager(
                client, m, live_root, submissions_max_age_hours), registry))
        net = {"network_requests": client.network_requests, "cache_hits": client.cache_hits,
               "transport_errors": client.transport_errors}
    finally:
        if own_client:
            client.close()
    reconcile_value_units(results)
    cmap = load_cusip_map(live_root)
    try:
        fstats = resolve_cusips(_cusip_priority(results), cmap, figi if use_figi else None,
                                generated)
    finally:
        if own_figi and figi is not None:
            figi.close()
    _write_json({"schema_version": 1, "updated_at_utc": generated.isoformat(),
                 "n_cusips": len(cmap), "cusips": dict(sorted(cmap.items()))},
                live_root / CUSIP_MAP_FILE, indent=1)
    details = [manager_detail(r, cmap, ticker_ciks) for r in results]
    for d, r in zip(details, results, strict=True):
        d["submissions_pages_read"] = r.pages_read
    held = {h["cusip"] for d in details for h in d["holdings"]}
    mapping = {
        "n_cusips": len(held),
        "mapped": sum(cmap.get(c, {}).get("status") == "mapped" for c in held),
        "with_issuer_cik": len({h["cusip"] for d in details for h in d["holdings"]
                                if h["issuer_cik"]}),
        "not_found": sum(cmap.get(c, {}).get("status") == "not_found" for c in held),
        "pending": sum(c not in cmap for c in held),
        "openfigi": {"enabled": bool(use_figi and figi), "status": figi.status if figi else
                     "disabled", "requests": figi.requests if figi else 0,
                     "api_key": bool(figi and figi.has_key), **fstats},
        "company_tickers": {"source": tickers_source, "n_tickers": len(ticker_ciks)},
    }
    payload = build_payload(details, generated=generated, mapping=mapping, extra={
        "duration_seconds": round(_time.monotonic() - t0, 1), "network": net,
        "submissions_max_age_hours": submissions_max_age_hours,
        "submissions_sources": dict(Counter(r.submissions_source or "none" for r in results)),
    })
    serving = live_root / SERVING_DIRNAME
    mdir = serving / MANAGERS_DIRNAME
    written = set()
    for d in details:
        if d["status"] == "ok":
            _write_json(d, mdir / f"{d['cik']}.json")
            written.add(f"{d['cik']}.json")
    if mdir.is_dir():
        for p in mdir.glob("*.json"):
            if p.name not in written:
                p.unlink()
    _write_json(payload, serving / SERVING_FILE)
    return payload


def summary_line(p: dict[str, Any]) -> str:
    mp = p.get("cusip_mapping") or {}
    fig = mp.get("openfigi") or {}
    return (f"superinvestors: {p['managers_ok']}/{p['managers_monitored']} managers ok, latest "
            f"period {p['latest_period']} ({p['managers_current']} current), "
            f"{p['n_securities']} securities, CUSIPs mapped {mp.get('mapped')}/"
            f"{mp.get('n_cusips')} (issuer_cik {mp.get('with_issuer_cik')}, pending "
            f"{mp.get('pending')}), OpenFIGI {fig.get('status')} {fig.get('requests')} req, "
            f"{p['quality']['n_events']} quality events, {p['duration_seconds']}s")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.live.superinvestors",
                                description="Curated 13F-HR monitor (data/live/13f/).")
    p.add_argument("--rate", type=float, default=DEFAULT_RATE)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--live-root", type=Path, default=LIVE_ROOT)
    p.add_argument("--submissions-max-age-hours", type=float,
                   default=DEFAULT_SUBMISSIONS_MAX_AGE_HOURS,
                   help="refresh a cached manager submissions JSON older than this "
                        "(default %(default)s)")
    p.add_argument("--figi-max-requests", type=int, default=DEFAULT_FIGI_MAX_REQUESTS,
                   help="OpenFIGI requests per run; the rest is mapped on later runs "
                        "(default %(default)s, 0 = offline mapping only)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("insider_intel.edgar.client").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        payload = run(rate=args.rate, workers=args.workers, live_root=args.live_root,
                      submissions_max_age_hours=args.submissions_max_age_hours,
                      figi_max_requests=args.figi_max_requests,
                      use_figi=args.figi_max_requests > 0)
    except (MissingUserAgentError, IsolationError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    log.info("%s", summary_line(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
