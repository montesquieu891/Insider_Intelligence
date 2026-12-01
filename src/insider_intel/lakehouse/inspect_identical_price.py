"""Offline inspection of L5 clusters where every buyer reports the same exact price.

Usage:
    python -m insider_intel.lakehouse.inspect_identical_price \
        --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4 \
        --out docs/pilot_identical_price_inspection.md

100% offline (socket guard active for the whole run): reads only the lakehouse Parquet. Same
cluster definition as ``audit_pilot`` (L5 rows, greedy 7-day window per issuer, >= 3 economic
units). Shows the literal transaction / post-holding footnotes and <remarks> of 20 selected
episodes so that the phrasings not yet caught by ``footnote_flags.py`` can be audited before
any rule changes. Prices shown are the as-filed transaction prices of the Form 4 itself
(no market data).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb

from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.lakehouse.audit_pilot import (
    LAKEHOUSE_ROOT,
    ClusterDiag,
    build_episodes,
    cluster_diagnostics,
    connect,
    md_table,
)
from insider_intel.lakehouse.ingest import HoldoutError, check_quarters
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.lakehouse.tables import partition_path

log = logging.getLogger("insider_intel.inspect_identical_price")

MIN_UNITS = 3
# Group 1: high volume / possible IPOs or placements -> the largest-volume episode per issuer.
GROUP_1 = (
    ("0001639825", "PELOTON INTERACTIVE"), ("0001561550", "Datadog"),
    ("0001655210", "BEYOND MEAT"), ("0001599298", "Summit Therapeutics"),
    ("0001731831", "Eidos Therapeutics"), ("0001745797", "Brigham Minerals"),
    ("0001760717", "SciPlay"), ("0001426332", "NGM BIOPHARMACEUTICALS"),
    ("0001327273", "Lyra Therapeutics"), ("0001575434", "Vericity"),
)
# Group 2: recurrent / possible director plans, banks, REITs, BDCs -> the episode with the most
# economic units per issuer (ties: earliest).
GROUP_2 = (
    ("0000723646", "FRANKLIN FINANCIAL SERVICES"), ("0000709337", "FARMERS NATIONAL BANC"),
    ("0000714395", "GERMAN AMERICAN BANCORP"), ("0000879635", "MID PENN BANCORP"),
    ("0001063761", "SIMON PROPERTY GROUP"), ("0000708955", "FIRST FINANCIAL BANCORP"),
    ("0000810958", "CITIZENS & NORTHERN"), ("0000713671", "DNB FINANCIAL"),
    ("0001747777", "Owl Rock Technology Finance"), ("0001702510", "TCG BDC II"),
)


@dataclass
class Case:
    group: int
    diag: ClusterDiag
    requested: str | None  # requested name, None = fallback pick
    issuer_episodes: int  # identical-price >= 3 episodes of the same issuer


def identical_price_clusters(con: duckdb.DuckDBPyConnection,
                             owners_by_acc: dict[str, list[str]]) -> list[ClusterDiag]:
    purchases = con.execute(
        "select issuer_cik, transaction_date, accession_number from pl where L5").fetchall()
    rows = con.execute("select issuer_cik, transaction_date, accession_number, shares_exact, "
                       "price_per_share_exact, document_type from pl where L5").fetchall()
    eps = [e for e in build_episodes(purchases, owners_by_acc) if e.economic_units >= MIN_UNITS]
    return [d for d in cluster_diagnostics(eps, rows, owners_by_acc)
            if d.all_buyers_identical_price]


def select_cases(diags: list[ClusterDiag]) -> list[Case]:
    by_issuer: dict[str, list[ClusterDiag]] = defaultdict(list)
    for d in diags:
        by_issuer[d.episode.issuer_cik].append(d)
    used: set[str] = set()
    requested = {cik for cik, _ in (*GROUP_1, *GROUP_2)}  # never a fallback for either group
    cases: list[Case] = []

    def pick_1(ds: list[ClusterDiag]) -> ClusterDiag:
        return max(ds, key=lambda d: (d.total_value, -d.episode.start.toordinal()))

    def pick_2(ds: list[ClusterDiag]) -> ClusterDiag:
        return min(ds, key=lambda d: (-d.episode.economic_units, d.episode.start))

    for group, wanted, pick, fallback_key in (
        (1, GROUP_1, pick_1, lambda c: -pick_1(by_issuer[c]).total_value),
        (2, GROUP_2, pick_2, lambda c: (-len(by_issuer[c]), c)),
    ):
        chosen = [(cik, name) for cik, name in wanted if by_issuer.get(cik) and cik not in used]
        n_missing = len(wanted) - len(chosen)
        fallback = sorted((c for c in by_issuer if c not in used and c not in requested),
                          key=fallback_key)
        picks: list[tuple[str, str | None]] = [*chosen, *[(c, None)
                                                         for c in fallback[:n_missing]]]
        for cik, name in picks:
            used.add(cik)
            cases.append(Case(group, pick(by_issuer[cik]), name, len(by_issuer[cik])))
    return cases


def _fmt_money(v: float) -> str:
    return f"${v:,.0f}"


def _norm_price(px: Any) -> str:
    try:
        return format(Decimal(str(px)).normalize(), "f")  # "10.00" -> "10", never "1E+1"
    except (InvalidOperation, TypeError):
        return str(px)


def _quote(text: str) -> str:
    return "\n  > ".join(text.splitlines() or [""])


def _case_block(con: duckdb.DuckDBPyConnection, idx: int, case: Case,
                names: dict[str, str]) -> str:
    e = case.diag.episode
    accs = sorted(e.accessions)
    rows = con.execute(
        """
        select accession_number, line_number, transaction_date, shares_exact,
               price_per_share_exact, document_type, transaction_footnote_texts,
               post_holding_footnote_texts
        from pl
        where L5 and issuer_cik = ? and transaction_date between ? and ?
          and accession_number in (select unnest(?))
        order by accession_number, line_number
        """, [e.issuer_cik, e.start, e.end, accs]).fetchall()
    filings = {a: (rem, sfn) for a, rem, sfn in con.execute(
        "select accession_number, remarks, sec_file_numbers from filings "
        "where accession_number in (select unnest(?))", [accs]).fetchall()}
    owners = con.execute(
        "select o.accession_number, o.owner_name, o.owner_role_bucket, "
        "coalesce(o.officer_title, o.other_text) from owners o "
        "where o.accession_number in (select unnest(?)) "
        "order by o.accession_number, o.owner_index", [accs]).fetchall()

    prices = sorted({_norm_price(r[4]) for r in rows})
    sfns = sorted({x for _, s in filings.values() for x in (s or [])})
    docs = Counter(r[5] for r in rows)
    texts: dict[str, dict[str, set[str]]] = {"transaction_footnote_texts": {},
                                             "post_holding_footnote_texts": {}, "remarks": {}}
    for acc, *_, tx_txt, ph_txt in rows:
        for scope, lst in (("transaction_footnote_texts", tx_txt),
                           ("post_holding_footnote_texts", ph_txt)):
            for t in lst or []:
                texts[scope].setdefault(t, set()).add(acc)
    for acc, (rem, _) in filings.items():
        if rem and rem.strip():
            texts["remarks"].setdefault(rem, set()).add(acc)

    title = (f"### {idx}. {names.get(e.issuer_cik, '?')} (`{e.issuer_cik}`) — {e.start}"
             + (f" a {e.end}" if e.end != e.start else ""))
    req = (f"pedido: *{case.requested}*" if case.requested
           else "**reemplazo automático** (emisor pedido no disponible)")
    head = md_table(
        ["Unidades económicas", "Filings", "Filas L5", "Volumen total", "Precio único",
         "SEC FILE NUMBER", "Tipos de documento", "Episodios idénticos del emisor"],
        [[e.economic_units, len(accs), len(rows), _fmt_money(case.diag.total_value),
          ", ".join(prices), ", ".join(sfns) or "—",
          ", ".join(f"{k}: {v}" for k, v in sorted(docs.items())), case.issuer_episodes]])
    seen: dict[str, None] = {}
    for _, name, bucket, title_ in owners:
        seen.setdefault(f"{name} ({bucket}{'; ' + title_ if title_ else ''})", None)
    out = [title + "\n", f"_{req}_\n", head, "",
           f"**Owners ({len(seen)}):** " + "; ".join(seen) + "\n"]
    labels = {"transaction_footnote_texts": "T", "post_holding_footnote_texts": "P",
              "remarks": "R"}
    for scope, found in texts.items():
        out.append(f"**`{scope}` únicos ({len(found)}):**\n")
        if not found:
            out.append("_(ninguno)_\n")
            continue
        for i, (t, used_in) in enumerate(found.items(), 1):
            out.append(f"- **{labels[scope]}{i}** ({len(used_in)} de {len(accs)} filings):\n\n"
                       f"  > {_quote(t)}\n")
    return "\n".join(out)


def _coverage(con: duckdb.DuckDBPyConnection, diags: list[ClusterDiag]) -> str:
    """How many identical-price clusters carry any text at all (rules can only read text)."""
    accs = sorted({a for d in diags for a in d.episode.accessions})
    has_tx = {a for (a,) in con.execute(
        "select distinct accession_number from pl where L5 and len(transaction_footnote_texts) "
        "> 0 and accession_number in (select unnest(?))", [accs]).fetchall()}
    has_ph = {a for (a,) in con.execute(
        "select distinct accession_number from pl where L5 and len(post_holding_footnote_texts)"
        " > 0 and accession_number in (select unnest(?))", [accs]).fetchall()}
    has_rem = {a for (a,) in con.execute(
        "select accession_number from filings where remarks is not null and trim(remarks) <> ''"
        " and accession_number in (select unnest(?))", [accs]).fetchall()}

    def n(pred: Any) -> int:
        return sum(1 for d in diags if pred(d.episode.accessions))

    no_text = n(lambda s: not (s & (has_tx | has_ph | has_rem)))
    rows = [
        ["Clusters con alguna footnote de transacción", n(lambda s: bool(s & has_tx))],
        ["Clusters con alguna footnote de tenencia posterior", n(lambda s: bool(s & has_ph))],
        ["Clusters con `<remarks>`", n(lambda s: bool(s & has_rem))],
        ["Clusters **sin ningún texto** (ni footnotes ni remarks)", no_text],
    ]
    vol = [d.total_value for d in diags]
    buckets = [["< $50.000", sum(v < 50_000 for v in vol)],
               ["$50.000 a $1M", sum(50_000 <= v < 1_000_000 for v in vol)],
               ["$1M a $10M", sum(1_000_000 <= v < 10_000_000 for v in vol)],
               ["≥ $10M", sum(v >= 10_000_000 for v in vol)]]
    rec = Counter(d.episode.issuer_cik for d in diags)
    return "\n".join([
        md_table(["Cobertura de texto (sobre todos los clusters de precio idéntico)", "N"], rows),
        "", md_table(["Volumen total del cluster", "Clusters"], buckets), "",
        f"Emisores distintos: **{len(rec):,}**; emisores con ≥ 3 episodios de precio idéntico "
        f"(recurrentes): **{sum(v >= 3 for v in rec.values()):,}**, que suman "
        f"**{sum(v for v in rec.values() if v >= 3):,}** episodios.\n",
    ])


def render(con: duckdb.DuckDBPyConnection, root: Path, quarters: Sequence[str],
           guard: dict[str, int]) -> str:
    owners_by_acc: dict[str, list[str]] = defaultdict(list)
    for acc, cik in con.execute("select accession_number, owner_cik from owners where owner_cik "
                                "is not null order by accession_number, owner_index").fetchall():
        owners_by_acc[acc].append(cik)
    diags = identical_price_clusters(con, owners_by_acc)
    cases = select_cases(diags)
    names = dict(con.execute("select issuer_cik, any_value(issuer_name) from pl group by 1"
                             ).fetchall())
    rel = root.relative_to(PROJECT_ROOT) if root.is_relative_to(PROJECT_ROOT) else root
    s = [
        "# Inspección offline de clusters L5 con `all_buyers_identical_price = True`\n",
        f"Generado por `python -m insider_intel.lakehouse.inspect_identical_price` el "
        f"{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}. Trimestres: "
        f"{', '.join(quarters)}. Fuente: Parquet en `{rel}`. **Sin datos de mercado ni "
        "retornos**: el precio mostrado es el `transactionPricePerShare` declarado en cada "
        "Form 4.\n",
        f"Definición (idéntica a `audit_pilot`): filas Nivel 5, episodios greedy de 7 días "
        f"calendario por emisor, ≥ {MIN_UNITS} unidades económicas, y todas las filas del "
        f"episodio con el mismo precio exacto (`Decimal` normalizado). Clusters encontrados: "
        f"**{len(diags):,}**.\n",
        "Grupo 1 = episodio de mayor volumen del emisor; Grupo 2 = episodio con más unidades "
        "económicas del emisor (empate: el más temprano). Si un emisor pedido no tiene "
        "clusters de precio idéntico, se reemplaza por el siguiente más grande por volumen "
        "(G1) o más recurrente (G2), marcado como *reemplazo automático*. Los textos se "
        "muestran literales y deduplicados por episodio (`T` = footnote de transacción, `P` "
        "= footnote de tenencia posterior, `R` = `<remarks>` del filing).\n",
        "## 0. Panorama de los clusters de precio idéntico\n",
        _coverage(con, diags),
        "## Índice de casos\n",
        md_table(["#", "Grupo", "issuer_cik", "Emisor", "Inicio", "Fin", "Unidades",
                  "Volumen total", "Selección"],
                 [[i, c.group, c.diag.episode.issuer_cik, names.get(c.diag.episode.issuer_cik),
                   c.diag.episode.start, c.diag.episode.end, c.diag.episode.economic_units,
                   _fmt_money(c.diag.total_value), c.requested or "reemplazo"]
                  for i, c in enumerate(cases, 1)]),
        "",
    ]
    for group, title in ((1, "## 1. Grupo 1 — alto volumen (posibles IPOs / colocaciones)\n"),
                         (2, "## 2. Grupo 2 — recurrentes (posibles planes de directores, "
                             "bancos, REITs, BDCs)\n")):
        s.append(title)
        for i, c in enumerate(cases, 1):
            if c.group == group:
                s.append(_case_block(con, i, c, names))
    s.append(f"\n---\nGuard de red: sockets bloqueados durante toda la ejecución; intentos de "
             f"conexión = **{guard['attempts']}**.\n")
    return "\n".join(s)


def run(quarters: Sequence[str], out: Path, root: Path = LAKEHOUSE_ROOT,
        allow_holdout_structure_only: bool = False) -> str:
    qs = check_quarters(quarters, allow_holdout_structure_only)
    missing = [q for q in qs if not partition_path(root, "filings", q).is_file()]
    if missing:
        raise FileNotFoundError(f"no lakehouse partitions for {missing}; run ingest first")
    with no_network_guard() as guard:
        report = render(connect(root, qs), root, qs, guard)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.lakehouse.inspect_identical_price",
                                description="Offline literal-text inspection of identical-price "
                                            "L5 clusters.")
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--root", type=Path, default=LAKEHOUSE_ROOT)
    p.add_argument("--allow-holdout-structure-only", action="store_true")
    args = p.parse_args(argv)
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
