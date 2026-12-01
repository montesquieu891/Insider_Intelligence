"""Descriptive pilot audit of the P-purchase funnel and cluster counts (no prices, no returns).

Usage:
    python -m insider_intel.lakehouse.audit_pilot --quarters 2019q2 --out docs/pilot_01.md

Runs on the lakehouse Parquet only (DuckDB). Definitions:

Funnel over non-derivative P rows:
  L0 raw P rows
  L1 hygiene: is_acquisition, positive price, positive shares, 0 <= filing_lag_days <= 365
     (excludes transactions dated after the filing and filings > 365 days late)
  L2 L1 and not investment company / BDC (811-/814- SEC file number)
  L3 L2 and filing_role_bucket in (officer_director, ten_percent_and_insider)
  L4 L3 and none of: tx_fn_mentions_10b5_1, filing_aff_10b5_one = true, automated plan,
     no discretion, private placement / offering, units / NAV

Clusters: per issuer, greedy non-overlapping episodes over transaction_date with a window of
w = 7 calendar days (an episode starts at the earliest unassigned purchase date d and takes
every purchase with date <= d + 6). Buyers per episode:
  naive     = distinct owner_cik over all reporting owners (joint filings inflate the count)
  economic  = connected components of reporting owners, linking all owners that appear in the
              same accession (a joint filing = 1 unit; a person filing alone and inside a
              joint filing collapses to the same unit)
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.lakehouse.ingest import LAKEHOUSE_ROOT, HoldoutError, check_quarters
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.lakehouse.tables import partition_path

log = logging.getLogger("insider_intel.audit_pilot")

WINDOW_DAYS = 7
CORPORATE_ROLES = ("officer_director", "ten_percent_and_insider")
RE_10B5_1_SQL = r"(?i)\b10\s*b\s*-?\s*5\s*-\s*1\b"

LEVELS = {
    "L0": "true",
    "L1": ("is_acquisition is true and has_valid_positive_price and has_valid_positive_shares "
           "and is_late_filing_gt_365d is false and filing_lag_days between 0 and 365"),
}
LEVELS["L2"] = f"({LEVELS['L1']}) and is_investment_company_or_bdc is false"
LEVELS["L3"] = (f"({LEVELS['L2']}) and filing_role_bucket in "
                f"({', '.join(repr(r) for r in CORPORATE_ROLES)})")
L4_EXCLUSIONS = {
    "tx_fn_mentions_10b5_1": "tx_fn_mentions_10b5_1",
    "filing_aff_10b5_one = true": "filing_aff_10b5_one is true",
    "fn_mentions_automated_plan": "fn_mentions_automated_plan",
    "fn_mentions_no_discretion": "fn_mentions_no_discretion",
    "fn_mentions_private_placement_or_offering": "fn_mentions_private_placement_or_offering",
    "fn_mentions_units_or_nav": "fn_mentions_units_or_nav",
}
LEVELS["L4"] = f"({LEVELS['L3']}) and not (" + " or ".join(
    f"coalesce({c}, false)" for c in L4_EXCLUSIONS.values()) + ")"
# L5: whole shares only. Fractional counts are typical of plan/DRIP purchases without any
# footnote (York Water, Isabella in docs/smoke_l4_inspection.md). NULL shares never reach L4.
LEVELS["L5"] = f"({LEVELS['L4']}) and is_fractional_shares is false"
LEVEL_LABELS = {
    "L0": "Nivel 0 — filas P no-derivadas crudas",
    "L1": "Nivel 1 — higiene básica",
    "L2": "Nivel 2 — sin BDC / fondos",
    "L3": "Nivel 3 — sólo roles corporativos",
    "L4": "Nivel 4 — compras discrecionales limpias",
    "L5": "Nivel 5 — discrecionales de acciones enteras",
}
PERCENTILES = (0.10, 0.25, 0.50, 0.75, 0.90)


def weekdays_between(start: date | None, end: date | None) -> int | None:
    """Mon-Fri days in (start, end]; negative when end < start.

    Measures the Section 16(a) two-business-day deadline: Fri -> Mon = 1, Fri -> Tue = 2
    (on time), Fri -> Wed = 3 (late), Sat -> Tue = 2. Does NOT yet subtract US federal
    holidays, so a filing after a holiday can look one day later than it legally is.
    """
    if start is None or end is None:
        return None
    if end < start:
        w = weekdays_between(end, start)
        return -w if w is not None else None
    days = (end - start).days
    full_weeks, rest = divmod(days, 7)
    count = full_weeks * 5
    for i in range(1, rest + 1):
        if (start + timedelta(days=i)).weekday() < 5:
            count += 1
    return count


# SQL twin of weekdays_between (no Python UDF: DuckDB UDFs would require numpy).
# wd_before(d) = Mon-Fri days in [1970-01-05 (a Monday), d); weekdays in (a, b] =
# wd_before(b + 1) - wd_before(a + 1), which is also correctly negative when b < a.
WEEKDAY_MACROS = (
    """
    create or replace macro wd_before(d) as (
        5 * floor((d - date '1970-01-05') / 7.0)
        + least((d - date '1970-01-05') - 7 * floor((d - date '1970-01-05') / 7.0), 5)
    )
    """,
    """
    create or replace macro weekdays_between(a, b) as
        cast(wd_before(b + 1) - wd_before(a + 1) as integer)
    """,
)


def register_macros(con: duckdb.DuckDBPyConnection) -> None:
    for sql in WEEKDAY_MACROS:
        con.execute(sql)


def _glob(root: Path, table: str) -> str:
    return partition_path(root, table, "*").as_posix().replace("'", "''")


def connect(root: Path, quarters: Sequence[str]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    register_macros(con)
    qlist = ", ".join(f"'{q}'" for q in quarters)
    for t in ("filings", "owners", "nonderiv_transactions", "quality_events"):
        con.execute(
            f"create view {t} as select * from read_parquet('{_glob(root, t)}', "
            f"hive_partitioning = true, union_by_name = true) where quarter in ({qlist})"
        )
    level_cols = ", ".join(f"({cond}) as {lvl}" for lvl, cond in LEVELS.items())
    con.execute(
        f"""
        create view p as
        select n.*, f.filing_aff_10b5_one, f.acceptance_time_et::time as acceptance_time_et,
               f.issuer_name,
               f.document_type,
               weekdays_between(n.transaction_date,
                                coalesce(f.acceptance_date_et, f.filing_reference_date))
                   as filing_lag_weekdays,
               len(list_filter(n.post_holding_footnote_texts,
                               lambda x: regexp_matches(x, '{RE_10B5_1_SQL}'))) > 0
                   as post_holding_mentions_10b5_1
        from nonderiv_transactions n
        join filings f using (quarter, accession_number)
        where n.transaction_code = 'P'
        """
    )
    con.execute(f"create view pl as select *, {level_cols} from p")
    return con


def md_table(headers: list[str], rows: Iterable[Sequence[Any]]) -> str:
    def cell(v: Any) -> str:
        if isinstance(v, float):
            return f"{v:,.2f}"
        if isinstance(v, int):
            return f"{v:,}"
        return ("" if v is None else str(v)).replace("|", "\\|").replace("\n", " ")

    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


# ----------------------------------------------------------------------------
# Clusters
# ----------------------------------------------------------------------------


@dataclass
class Episode:
    issuer_cik: str
    start: date
    end: date
    accessions: set[str]
    naive_buyers: int
    economic_units: int


class _UF:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.parent[self.find(a)] = self.find(b)


def unit_of_accession(accessions: Iterable[str],
                      owners_by_acc: dict[str, list[str]]) -> dict[str, str]:
    """accession -> economic-unit id (connected component of reporting owners)."""
    uf = _UF()
    first: dict[str, str] = {}
    for acc in accessions:
        ciks = owners_by_acc.get(acc) or [f"acc:{acc}"]  # no owner rows -> 1 unit per filing
        first[acc] = ciks[0]
        uf.find(ciks[0])
        for c in ciks[1:]:
            uf.union(ciks[0], c)
    return {acc: uf.find(c) for acc, c in first.items()}


def economic_units(accessions: Iterable[str], owners_by_acc: dict[str, list[str]]) -> int:
    return len(set(unit_of_accession(accessions, owners_by_acc).values()))


def percentile(values: Sequence[float], p: float) -> float | None:
    """Linear interpolation, same convention as DuckDB quantile_cont."""
    if not values:
        return None
    xs = sorted(values)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


@dataclass
class ClusterDiag:
    episode: Episode
    all_buyers_identical_price: bool
    has_form4a: bool
    total_value: float
    value_by_unit: dict[str, float]


def cluster_diagnostics(
    episodes: Iterable[Episode],
    rows: Iterable[tuple[str, date, str, Any, Any, str | None]],
    owners_by_acc: dict[str, list[str]],
) -> list[ClusterDiag]:
    """rows = (issuer_cik, transaction_date, accession, shares, price_exact, document_type).

    Values use the as-filed transaction price x shares of the filing itself (no market data).
    Identical price = every row of the episode reports the same exact price.
    """
    from decimal import Decimal, InvalidOperation

    by_key: dict[tuple[str, str], list[tuple[date, Any, Any, str | None]]] = defaultdict(list)
    for issuer, d, acc, sh, px, doc in rows:
        by_key[(issuer, acc)].append((d, sh, px, doc))
    out = []
    for e in episodes:
        units = unit_of_accession(e.accessions, owners_by_acc)
        prices: set[Decimal] = set()
        has_4a = False
        total = 0.0
        by_unit: dict[str, float] = defaultdict(float)
        for acc in e.accessions:
            for d, sh, px, doc in by_key.get((e.issuer_cik, acc), []):
                if not (e.start <= d <= e.end):
                    continue
                has_4a = has_4a or doc == "4/A"
                try:
                    p = Decimal(str(px))
                except (InvalidOperation, TypeError):
                    continue
                prices.add(p.normalize())
                v = float(Decimal(str(sh)) * p)
                total += v
                by_unit[units[acc]] += v
        out.append(ClusterDiag(e, len(prices) == 1, has_4a, total, dict(by_unit)))
    return out


def build_episodes(
    purchases: Iterable[tuple[str, date, str]],
    owners_by_acc: dict[str, list[str]],
    window_days: int = WINDOW_DAYS,
) -> list[Episode]:
    """purchases = (issuer_cik, transaction_date, accession_number)."""
    by_issuer: dict[str, list[tuple[date, str]]] = defaultdict(list)
    for issuer, d, acc in purchases:
        if issuer and d:
            by_issuer[issuer].append((d, acc))
    out: list[Episode] = []
    span = timedelta(days=window_days - 1)
    for issuer, evs in by_issuer.items():
        evs.sort()
        i = 0
        while i < len(evs):
            start = evs[i][0]
            accs: set[str] = set()
            end = start
            while i < len(evs) and evs[i][0] <= start + span:
                accs.add(evs[i][1])
                end = evs[i][0]
                i += 1
            naive = len({c for a in accs for c in owners_by_acc.get(a, [])})
            out.append(Episode(issuer, start, end, accs, naive,
                               economic_units(accs, owners_by_acc)))
    return out


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------


def _runs_meta(root: Path, quarters: Sequence[str]) -> list[dict[str, Any]]:
    out = []
    for q in quarters:
        p = root / "_runs" / f"{q}.json"
        if p.is_file():
            out.append(json.loads(p.read_text(encoding="utf-8")))
    return out


def _fmt_money(v: float | None) -> str:
    return "n/a" if v is None else f"${v:,.0f}"


def _l5_diagnostics(q: Any, eps: list[Episode], owners_by_acc: dict[str, list[str]]) -> str:
    s = ["### 2.1 Diagnósticos de clusters L5 (para el pre-registro)\n",
         "Valores = `shares * price_per_share` tal como figuran en cada Form 4 (precio de la "
         "propia transacción declarada; **no** se usa ningún dato de mercado). Comprador = "
         "unidad económica (componente de owners).\n"]
    rows = q("select issuer_cik, transaction_date, accession_number, shares_exact, "
             "price_per_share_exact, document_type from pl where L5").fetchall()
    multi = [e for e in eps if e.economic_units >= 2]
    diags = {id(d.episode): d for d in cluster_diagnostics(multi, rows, owners_by_acc)}
    table = []
    for label, thr in (("≥2 unidades", 2), ("≥3 unidades", 3)):
        ds = [diags[id(e)] for e in multi if e.economic_units >= thr]
        same = sum(d.all_buyers_identical_price for d in ds)
        f4a = sum(d.has_form4a for d in ds)
        table.append([label, len(ds), same, pct(same, len(ds)), f4a, pct(f4a, len(ds))])
    eps_4a = sum(d.has_form4a for d in cluster_diagnostics(eps, rows, owners_by_acc))
    s.append(md_table(["Clusters L5", "N", "all_buyers_identical_price", "%",
                       "Con algún Form 4/A", "%"], table))
    s.append(f"\nEpisodios L5 de cualquier tamaño ({len(eps):,}) que contienen algún Form 4/A: "
             f"**{eps_4a:,}**. Es el alcance de la futura resolución bitemporal de enmiendas "
             "(hoy el original y la enmienda cuentan ambos).\n")
    pct_rows = []
    for label, thr in (("≥2", 2), ("≥3", 3)):
        ds = [diags[id(e)] for e in multi if e.economic_units >= thr]
        tot = [d.total_value for d in ds]
        per = [v for d in ds for v in d.value_by_unit.values()]
        pct_rows.append([f"Volumen total del cluster ({label})", len(tot),
                         *[_fmt_money(percentile(tot, p)) for p in PERCENTILES]])
        pct_rows.append([f"Volumen por comprador ({label})", len(per),
                         *[_fmt_money(percentile(per, p)) for p in PERCENTILES]])
    s.append(md_table(["Distribución", "N", "p10", "p25", "Mediana", "p75", "p90"], pct_rows))
    s.append(_l5_sensitivity(q, owners_by_acc))
    same3 =[diags[id(e)] for e in multi
             if e.economic_units >= 3 and diags[id(e)].all_buyers_identical_price]
    if same3:
        names = dict(q("select issuer_cik, any_value(issuer_name) from pl group by 1").fetchall())
        s.append("\nClusters L5 ≥3 con precio idéntico entre todos los compradores:\n")
        s.append(md_table(["Emisor", "Nombre", "Inicio", "Fin", "Unidades", "Volumen total"],
                          [[d.episode.issuer_cik, names.get(d.episode.issuer_cik),
                            d.episode.start, d.episode.end, d.episode.economic_units,
                            _fmt_money(d.total_value)] for d in same3]))
    return "\n".join(s) + "\n"


# Candidate (not yet pre-registered) cluster filters for the sensitivity table of section 2.1.
SENS_MIN_UNITS = 3
SENS_LAG_DAYS = (15, 30)
SENS_MIN_UNIT_VALUE = 10_000.0  # per economic unit, summed over its rows in the episode
SENS_MIN_UNITS_MATERIAL = 3
SENS_MIN_CLUSTER_VALUE = 50_000.0
_RE_C_LEVEL = re.compile(r"\b(ceo|cfo|coo|chief|president)\b", re.IGNORECASE)
_RE_VICE_PRESIDENT = re.compile(r"\bvice[\s-]*president\b|\bvp\b", re.IGNORECASE)


def is_c_level(officer_title: str | None) -> bool:
    """CEO / CFO / COO / Chief ... / President in the raw officerTitle.

    'Vice President' / 'VP' is NOT C-level ('EVP & CFO' still is, through 'CFO').
    """
    if not officer_title:
        return False
    return bool(_RE_C_LEVEL.search(_RE_VICE_PRESIDENT.sub(" ", officer_title)))


def role_composition(accessions: Iterable[str],
                     roles_by_acc: dict[str, list[tuple[bool | None, bool | None, str | None]]]
                     ) -> str:
    """'c_level' | 'officer_non_c' | 'directors_only' | 'other' over all owners of the episode.

    roles_by_acc: accession -> [(is_director, is_officer, officer_title)] per reporting owner.
    """
    owners = [o for a in accessions for o in roles_by_acc.get(a, [])]
    if any(is_c_level(t) for _, _, t in owners):
        return "c_level"
    if any(off for _, off, _ in owners):
        return "officer_non_c"
    if any(d for d, _, _ in owners):
        return "directors_only"
    return "other"


def is_material(d: ClusterDiag, rule: str) -> bool:
    """rule 'A': >= 3 economic units each buying >= $10k; rule 'B': cluster total >= $50k."""
    if rule == "A":
        return sum(v >= SENS_MIN_UNIT_VALUE for v in d.value_by_unit.values()) \
            >= SENS_MIN_UNITS_MATERIAL
    return d.total_value >= SENS_MIN_CLUSTER_VALUE


def _l5_sensitivity(q: Any, owners_by_acc: dict[str, list[str]]) -> str:
    roles_by_acc: dict[str, list[tuple[bool | None, bool | None, str | None]]] = \
        defaultdict(list)
    for acc, isd, iso, title in q("select accession_number, is_director, is_officer, "
                                  "officer_title from owners order by accession_number, "
                                  "owner_index").fetchall():
        roles_by_acc[acc].append((isd, iso, title))

    def clusters(where: str) -> list[ClusterDiag]:
        purchases = q(f"select issuer_cik, transaction_date, accession_number from pl "
                      f"where L5 and {where}").fetchall()
        rows = q(f"select issuer_cik, transaction_date, accession_number, shares_exact, "
                 f"price_per_share_exact, document_type from pl where L5 and {where}"
                 ).fetchall()
        eps = [e for e in build_episodes(purchases, owners_by_acc)
               if e.economic_units >= SENS_MIN_UNITS]
        return cluster_diagnostics(eps, rows, owners_by_acc)

    def cell(ds: list[ClusterDiag]) -> str:
        return f"{len(ds):,} ({len({d.episode.issuer_cik for d in ds}):,})"

    base = clusters("true")
    variants = [(lag, rule) for lag in SENS_LAG_DAYS for rule in ("A", "B")]
    fresh = {lag: clusters(f"filing_lag_days <= {lag}") for lag in SENS_LAG_DAYS}
    steps: dict[str, list[list[ClusterDiag]]] = defaultdict(list)
    for lag, rule in variants:
        mat = [d for d in fresh[lag] if is_material(d, rule)]
        clean = [d for d in mat if not d.all_buyers_identical_price]
        steps["base"].append(base)
        steps["fresh"].append(fresh[lag])
        steps["mat"].append(mat)
        steps["clean"].append(clean)
        comp: dict[str, list[ClusterDiag]] = defaultdict(list)
        for d in clean:
            comp[role_composition(d.episode.accessions, roles_by_acc)].append(d)
        for k in ("c_level", "officer_non_c", "directors_only", "other"):
            steps[k].append(comp[k])
    labels = [
        ("base", f"1. Base: clusters L5 con ≥ {SENS_MIN_UNITS} unidades económicas"),
        ("fresh", "2. + Frescura: sólo filas con `filing_lag_days` ≤ umbral (re-clusterizado)"),
        ("mat", "3. + Materialidad (A: ≥ 3 unidades con ≥ $10.000 c/u; B: volumen ≥ $50.000)"),
        ("clean", "4. + Excluye `all_buyers_identical_price = True`"),
        ("c_level", "5a. de (4): con ≥ 1 C-level (CEO/CFO/COO/Chief/President)"),
        ("officer_non_c", "5b. de (4): sin C-level, con algún otro officer"),
        ("directors_only", "5c. de (4): sólo directores (sin officers)"),
        ("other", "5d. de (4): otros (sin director ni officer)"),
    ]
    headers = ["Paso (acumulativo)"] + [
        f"lag ≤ {lag} · mat. {rule}" for lag, rule in variants]
    table = [[label, *[cell(ds) for ds in steps[key]]] for key, label in labels]
    return "\n".join([
        "\n#### Sensibilidad de clusters L5 a filtros candidatos (sin precios de mercado)\n",
        "Celdas = `clusters (emisores únicos)`. Paso 2 filtra **filas** L5 por "
        "`filing_lag_days` y vuelve a construir los episodios (ventana de 7 días, ≥ 3 "
        "unidades económicas). Materialidad A = al menos 3 unidades económicas cuyo volumen "
        "propio dentro del episodio (Σ `shares * price_per_share` declarado) "
        "es ≥ $10.000; B = volumen "
        "total del cluster ≥ $50.000. C-level = `officer_title` crudo de algún reporting owner "
        "del episodio con CEO, CFO, COO, Chief o President (*Vice President*/VP no cuenta). "
        "Filtros **candidatos**: ninguno está pre-registrado todavía.\n",
        md_table(headers, table),
    ]) + "\n"


def render(con: duckdb.DuckDBPyConnection, root: Path, quarters: Sequence[str]) -> str:
    s: list[str] = []
    q = con.execute
    s.append("# Piloto — Auditoría descriptiva del embudo de compras P y clusters\n")
    s.append(
        f"Generado por `python -m insider_intel.lakehouse.audit_pilot` el "
        f"{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')} sobre "
        f"`{root.relative_to(PROJECT_ROOT) if root.is_relative_to(PROJECT_ROOT) else root}`. "
        f"Trimestres: {', '.join(quarters)}. **Cero datos de precios o retornos**: sólo "
        "conteos estructurales sobre las tablas Parquet (fuente de verdad: `.txt` SGML+XML).\n"
    )
    runs = _runs_meta(root, quarters)
    if runs:
        s.append("## 0. Corridas de ingesta\n")
        s.append(md_table(
            ["Trimestre", "Limit", "Filings con P en índice DERA", "Seleccionados", "Outcomes",
             "Network", "Cache hits", "Duración (s)", "Eventos (severidad)"],
            [[r["quarter"], r.get("limit") or "—",
              r.get("discovery_counts", {}).get("discovered_accessions"),
              r["filings_selected"], json.dumps(r["outcomes"]), r["network_fetches"],
              r["cache_hits"], r["duration_seconds"],
              json.dumps(r["quality_events_by_severity"])] for r in runs]))
        if any(r.get("limit") for r in runs):
            s.append(
                "\n> **Muestra parcial (`--limit`)**: se procesaron sólo los primeros N "
                "`ACCESSION_NUMBER` en orden lexicográfico, lo que sobre-representa a algunos "
                "filer agents. Las cifras de este reporte NO son representativas del trimestre.\n"
            )
        s.append("")

    # 1. Funnel ------------------------------------------------------------
    s.append("## 1. Embudo de atrición de compras P\n")
    rows = []
    base_rows = q("select count(*) from pl").fetchone()[0]
    prev = None
    for lvl in LEVELS:
        n, nf, ni = q(f"select count(*), count(distinct accession_number), "
                      f"count(distinct issuer_cik) from pl where {lvl}").fetchone()
        rows.append([LEVEL_LABELS[lvl], n, pct(n, base_rows),
                     pct(prev - n, prev) if prev else "—", nf, ni])
        prev = n
    s.append(md_table(["Nivel", "Filas P", "% de L0", "Atrición vs nivel previo",
                       "Filings", "Emisores"], rows))
    s.append("\nMotivos (no excluyentes) dentro de cada paso:\n")
    hyg = q(
        """
        select count(*) filter (where is_acquisition is not true),
               count(*) filter (where not has_valid_positive_price),
               count(*) filter (where not has_valid_positive_shares),
               count(*) filter (where is_late_filing_gt_365d is not false
                                  or filing_lag_days > 365 or filing_lag_days is null),
               count(*) filter (where filing_lag_days < 0)
        from pl where L0
        """
    ).fetchone()
    bdc = q("select count(*) from pl where L1 and is_investment_company_or_bdc").fetchone()[0]
    roles = q("select filing_role_bucket, count(*) from pl where L2 group by 1 order by 2 desc"
              ).fetchall()
    reasons = [["L0→L1", "is_acquisition ≠ True", hyg[0]],
               ["L0→L1", "precio nulo / ≤ 0", hyg[1]],
               ["L0→L1", "acciones nulas / ≤ 0", hyg[2]],
               ["L0→L1", "filing > 365 días tarde (o fecha faltante)", hyg[3]],
               ["L0→L1", "filing_lag_days < 0 (transaction_date posterior al filing)", hyg[4]],
               ["L1→L2", "BDC / investment company (811-/814-)", bdc]]
    reasons += [["L2→L3", f"filing_role_bucket = {r}", n] for r, n in roles
                if r not in CORPORATE_ROLES]
    for label, cond in L4_EXCLUSIONS.items():
        n = q(f"select count(*) from pl where L3 and coalesce({cond}, false)").fetchone()[0]
        reasons.append(["L3→L4", label, n])
    n_frac = q("select count(*) from pl where L4 and is_fractional_shares is not false"
               ).fetchone()[0]
    reasons.append(["L4→L5", "is_fractional_shares = True", n_frac])
    s.append(md_table(["Paso", "Motivo", "Filas P"], reasons))
    fneg = q("select count(*), count(distinct accession_number) from pl where L4 and "
             "post_holding_mentions_10b5_1").fetchone()
    s.append(
        f"\nDiagnóstico de alcance de footnotes: {fneg[0]:,} filas P de Nivel 4 "
        f"({fneg[1]:,} filings) tienen una mención a 10b5-1 **sólo** en footnotes de tenencia "
        "posterior (`post_holding_footnote_texts`), que por regla no alimentan "
        "`tx_fn_mentions_10b5_1`. Son candidatos a falso negativo del filtro 10b5-1.\n"
    )

    # 2. Clusters ----------------------------------------------------------
    s.append(f"## 2. Clusters (ventana w = {WINDOW_DAYS} días calendario sobre "
             "`transaction_date`)\n")
    owners_by_acc: dict[str, list[str]] = defaultdict(list)
    for acc, cik in q("select accession_number, owner_cik from owners "
                      "where owner_cik is not null order by accession_number, owner_index"
                      ).fetchall():
        owners_by_acc[acc].append(cik)
    scen_rows = []
    biggest: list[tuple[int, Episode]] = []
    l5_eps: list[Episode] = []
    for label, lvl, mode in (
        ("Ingenuo (owner_cik distintos, sin deduplicar joint filings)", "L0", "naive"),
        ("Económico (componentes de owners)", "L0", "economic"),
        ("Económico", "L3", "economic"),
        ("Económico", "L4", "economic"),
        ("Económico", "L5", "economic"),
    ):
        purchases = q(f"select issuer_cik, transaction_date, accession_number from pl "
                      f"where {lvl}").fetchall()
        eps = build_episodes(purchases, owners_by_acc)
        key = (lambda e: e.naive_buyers) if mode == "naive" else (lambda e: e.economic_units)
        ge2 = [e for e in eps if key(e) >= 2]
        ge3 = [e for e in eps if key(e) >= 3]
        n_filings = len({p[2] for p in purchases})
        scen_rows.append([f"{label} — {lvl}", len(purchases), n_filings, len(eps), len(ge2),
                          len({e.issuer_cik for e in ge2}), len(ge3),
                          len({e.issuer_cik for e in ge3})])
        if mode == "naive":
            biggest = sorted(((e.naive_buyers - e.economic_units, e) for e in eps),
                             key=lambda t: (-t[0], t[1].issuer_cik))[:10]
        if lvl == "L5":
            l5_eps = eps
    s.append(md_table(["Escenario", "Filas P", "Filings", "Episodios", "Clusters ≥2",
                       "Emisores ≥2", "Clusters ≥3", "Emisores ≥3"], scen_rows))
    l4, l5 = scen_rows[-2], scen_rows[-1]
    s.append(
        f"\n**Efecto de excluir acciones fraccionarias (L4 → L5):** filas {l4[1]:,} → {l5[1]:,} "
        f"(-{l4[1] - l5[1]:,}), filings {l4[2]:,} → {l5[2]:,} (-{l4[2] - l5[2]:,}), "
        f"clusters ≥2 {l4[4]:,} → {l5[4]:,} (-{l4[4] - l5[4]:,}), clusters ≥3 {l4[6]:,} → "
        f"{l5[6]:,} (-{l4[6] - l5[6]:,}).\n"
    )
    s.append(_l5_diagnostics(q, l5_eps, owners_by_acc))
    infl = [(d, e) for d, e in biggest if d > 0]
    if infl:
        s.append("\nEpisodios L0 donde el conteo ingenuo más infla al económico:\n")
        names = dict(q("select issuer_cik, any_value(issuer_name) from pl group by 1"
                       ).fetchall())
        s.append(md_table(
            ["Emisor", "Nombre", "Inicio", "Fin", "Filings", "Compradores ingenuos",
             "Unidades económicas"],
            [[e.issuer_cik, names.get(e.issuer_cik), e.start, e.end, len(e.accessions),
              e.naive_buyers, e.economic_units] for _, e in infl]))
    s.append("")

    # 3. Observability clock ----------------------------------------------
    s.append("## 3. Reloj de observabilidad (τ = 0)\n")
    clock_rows = []
    for lvl in ("L0", "L4"):
        r = q(
            f"""
            with f as (select distinct accession_number, acceptance_time_et from pl where {lvl})
            select count(*),
                   count(*) filter (where acceptance_time_et < time '09:30:00'),
                   count(*) filter (where acceptance_time_et >= time '09:30:00'
                                      and acceptance_time_et < time '16:00:00'),
                   count(*) filter (where acceptance_time_et >= time '16:00:00'),
                   count(*) filter (where acceptance_time_et is null)
            from f
            """
        ).fetchone()
        clock_rows.append([lvl, r[0], pct(r[1], r[0]), pct(r[2], r[0]), pct(r[3], r[0]),
                           r[4]])
    s.append(md_table(["Nivel", "Filings", "Pre-mercado < 09:30 ET",
                       "Intraday 09:30-16:00 ET", "Post-cierre ≥ 16:00 ET",
                       "Sin ACCEPTANCE-DATETIME"], clock_rows))
    s.append("\nDistribución de `filing_lag_days` (días calendario: fecha ET de aceptación "
             "menos `transaction_date`) y conteos de *staleness*:\n")
    lag_rows = []
    for lvl in ("L0", "L4"):
        r = q(
            f"""
            select count(filing_lag_days), quantile_cont(filing_lag_days, 0.5),
                   quantile_cont(filing_lag_days, 0.75), quantile_cont(filing_lag_days, 0.9),
                   quantile_cont(filing_lag_days, 0.99), max(filing_lag_days),
                   count(*) filter (where filing_lag_days < 0),
                   count(*) filter (where filing_lag_days > 15),
                   count(*) filter (where filing_lag_days > 30)
            from pl where {lvl}
            """
        ).fetchone()
        lag_rows.append([lvl, *r[:8], pct(r[7], r[0]), r[8], pct(r[8], r[0])])
    s.append(md_table(["Nivel", "N", "Mediana", "p75", "p90", "p99", "Máx", "< 0 días",
                       "> 15 días", "% > 15", "> 30 días", "% > 30"], lag_rows))
    s.append(
        "\n`filing_lag_weekdays` (días hábiles lunes-viernes en (transaction_date, fecha ET de "
        "aceptación]) contra el plazo de **2 días hábiles** de Section 16(a). **No descuenta "
        "todavía feriados federales de EE. UU.**: un filing posterior a un feriado puede "
        "figurar 1 día hábil más tarde de lo que legalmente es.\n"
    )
    wd_rows = []
    for lvl in ("L0", "L4"):
        r = q(
            f"""
            select count(filing_lag_weekdays), quantile_cont(filing_lag_weekdays, 0.5),
                   quantile_cont(filing_lag_weekdays, 0.9), max(filing_lag_weekdays),
                   count(*) filter (where filing_lag_weekdays <= 2),
                   count(*) filter (where filing_lag_weekdays > 2),
                   count(*) filter (where filing_lag_weekdays <= 2 and filing_lag_days > 2)
            from pl where {lvl}
            """
        ).fetchone()
        wd_rows.append([lvl, r[0], r[1], r[2], r[3], r[4], pct(r[4], r[0]), r[5],
                        pct(r[5], r[0]), r[6]])
    s.append(md_table(["Nivel", "N", "Mediana", "p90", "Máx", "≤ 2 hábiles (en término)",
                       "% en término", "> 2 hábiles (tardío)", "% tardío",
                       "En término pero > 2 días calendario (fin de semana)"], wd_rows))
    s.append("")

    # 4. Top issuers -------------------------------------------------------
    s.append("## 4. Top 10 emisores por filas P: Nivel 0 vs Nivel 5\n")
    for lvl in ("L0", "L5"):
        tot = q(f"select count(*) from pl where {lvl}").fetchone()[0]
        top = q(f"select issuer_cik, any_value(issuer_name), count(*) n, "
                f"count(distinct accession_number) from pl where {lvl} "
                f"group by 1 order by n desc, 1 limit 10").fetchall()
        s.append(f"**{LEVEL_LABELS[lvl]}** (total {tot:,} filas)\n")
        s.append(md_table(["ISSUERCIK", "Emisor", "Filas P", "% del nivel", "Filings"],
                          [[r[0], r[1], r[2], pct(r[2], tot), r[3]] for r in top]))
        s.append("")

    # 5. Quality events ----------------------------------------------------
    s.append("## 5. Resumen de `quality_events`\n")
    qe = q("select source, severity, code, count(*), count(distinct accession_number) "
           "from quality_events group by all order by severity, 4 desc").fetchall()
    s.append(md_table(["Fuente", "Severidad", "Código", "Eventos", "Filings"], qe)
             if qe else "Ninguno.")
    errs = q("select accession_number, code, message from quality_events "
             "where severity = 'error' order by accession_number limit 50").fetchall()
    if errs:
        s.append("\nEventos `error` (máx. 50):\n")
        s.append(md_table(["Accession", "Código", "Mensaje"], errs))
    return "\n".join(s) + "\n"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.lakehouse.audit_pilot",
                                description="Descriptive funnel/cluster audit (no prices).")
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN")
    p.add_argument("--out", type=Path, required=True, help="output Markdown path")
    p.add_argument("--root", type=Path, default=LAKEHOUSE_ROOT, help="lakehouse root")
    p.add_argument("--allow-holdout-structure-only", action="store_true",
                   help="allow quarters >= 2023q1 (structure validation only)")
    return p


def run(quarters: Sequence[str], out: Path, root: Path = LAKEHOUSE_ROOT,
        allow_holdout_structure_only: bool = False) -> str:
    qs = check_quarters(quarters, allow_holdout_structure_only)
    missing = [q for q in qs if not partition_path(root, "filings", q).is_file()]
    if missing:
        raise FileNotFoundError(f"no lakehouse partitions for {missing}; run ingest first")
    with no_network_guard() as guard:
        report = render(connect(root, qs), root, qs)
    report += (f"\n---\nGuard de red: sockets bloqueados durante toda la ejecución; intentos de "
               f"conexión = **{guard['attempts']}**.\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        run(args.quarters, args.out, args.root, args.allow_holdout_structure_only)
    except (HoldoutError, ValueError, FileNotFoundError, NetworkAttempted) as exc:
        log.error("%s", exc)
        return 2
    log.info("report written: %s (network attempts: 0)", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
