"""Offline inspection of possible Level-4 leaks (clusters + high-frequency issuers).

Usage:
    python -m insider_intel.lakehouse.inspect_l4 --quarters 2019q2 --out docs/x.md

100% offline: reads only the lakehouse Parquet. A socket guard is active for the whole run
and any connection attempt aborts it (the report states the guard result). Shows literal
footnote / remarks text so that leak hypotheses can be audited before changing any rule.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.lakehouse.audit_pilot import (
    LAKEHOUSE_ROOT,
    Episode,
    build_episodes,
    connect,
    md_table,
)
from insider_intel.lakehouse.ingest import HoldoutError, check_quarters
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.lakehouse.tables import partition_path

log = logging.getLogger("insider_intel.inspect_l4")

MIN_UNITS = 3
FULL_ISSUERS = ("0000108985", "0000842517", "0000874501", "0000025475")
SAMPLE_ISSUERS = ("0000076282", "0000775368", "0000809248")
SAMPLE_ROWS = 3


# ----------------------------------------------------------------------------
# Data access
# ----------------------------------------------------------------------------

_TX_COLS = ("accession_number, line_number, issuer_cik, issuer_name, transaction_date, "
            "shares, shares_exact, price_per_share, price_per_share_exact, direct_or_indirect, "
            "nature_of_ownership, transaction_footnote_ids, post_holding_footnote_ids")


class Context:
    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        self.footnotes: dict[str, dict[str, str]] = {}
        self.remarks: dict[str, str | None] = {}
        for acc, fj, rem in con.execute(
            "select accession_number, footnotes_json, remarks from filings").fetchall():
            self.footnotes[acc] = json.loads(fj) if fj else {}
            self.remarks[acc] = rem
        self.owners: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for acc, cik, name, bucket, title, other in con.execute(
            "select accession_number, owner_cik, owner_name, owner_role_bucket, officer_title, "
            "other_text from owners order by accession_number, owner_index").fetchall():
            self.owners[acc].append({"cik": cik, "name": name, "bucket": bucket,
                                     "title": title, "other": other})

    def l4_rows(self, where: str = "true", params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cur = self.con.execute(
            f"select {_TX_COLS} from pl where L4 and ({where}) "
            "order by transaction_date, accession_number, line_number", list(params))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


class Registry:
    """Per-issuer de-duplication of literal texts -> short labels (T1, P1, R1)."""

    def __init__(self) -> None:
        self.labels: dict[tuple[str, str], str] = {}
        self.counter: dict[str, int] = defaultdict(int)
        self.uses: dict[str, set[str]] = defaultdict(set)  # label -> accession:footnoteId
        self.order: list[tuple[str, str, str]] = []  # (label, scope, text)

    def label(self, scope: str, text: str, ref: str) -> str:
        key = (scope, text)
        if key not in self.labels:
            prefix = {"transaction": "T", "post_holding": "P", "remarks": "R"}[scope]
            self.counter[prefix] += 1
            lab = f"{prefix}{self.counter[prefix]}"
            self.labels[key] = lab
            self.order.append((lab, scope, text))
        lab = self.labels[key]
        self.uses[lab].add(ref)
        return lab


def _fmt_owners(owners: list[dict[str, Any]]) -> tuple[str, str, str]:
    names = "; ".join(o["name"] or "?" for o in owners) or "(sin owners)"
    buckets = "; ".join(o["bucket"] or "?" for o in owners)
    titles = "; ".join(o["title"] or o["other"] or "" for o in owners if o["title"] or
                       o["other"])
    return names, buckets, titles


def _labels_for(ctx: Context, reg: Registry, r: dict[str, Any]) -> str:
    acc = r["accession_number"]
    fns = ctx.footnotes.get(acc, {})
    out = []
    for scope, ids in (("transaction", r["transaction_footnote_ids"] or []),
                       ("post_holding", r["post_holding_footnote_ids"] or [])):
        for fid in ids:
            txt = fns.get(fid)
            out.append(reg.label(scope, txt, f"{acc}:{fid}") if txt else f"{fid}?")
    if ctx.remarks.get(acc):
        out.append(reg.label("remarks", ctx.remarks[acc], acc))  # type: ignore[arg-type]
    return ", ".join(dict.fromkeys(out)) or "—"


def _tx_table(ctx: Context, reg: Registry, rows: list[dict[str, Any]]) -> str:
    table = []
    for r in rows:
        names, buckets, titles = _fmt_owners(ctx.owners.get(r["accession_number"], []))
        table.append([r["accession_number"], r["line_number"], names, buckets, titles,
                      r["transaction_date"], r["shares_exact"], r["price_per_share_exact"],
                      r["direct_or_indirect"], r["nature_of_ownership"],
                      _labels_for(ctx, reg, r)])
    return md_table(["Accession", "Línea", "owner_name", "owner_role_bucket", "officer_title",
                     "transaction_date", "shares", "price_per_share", "D/I",
                     "nature_of_ownership", "Textos"], table)


def _texts(reg: Registry, since: int = 0) -> str:
    scope_name = {"transaction": "transaction_footnote", "post_holding": "post_holding_footnote",
                  "remarks": "remarks"}
    parts = []
    for lab, scope, text in reg.order[since:]:
        uses = sorted(reg.uses[lab])
        quoted = "\n  > ".join(text.splitlines() or [""])  # keep multi-line text quoted
        parts.append(f"- **{lab}** (`{scope_name[scope]}`, usado {len(uses)} vez/veces: "
                     f"{', '.join(f'`{u}`' for u in uses[:6])}"
                     f"{' …' if len(uses) > 6 else ''}):\n\n  > {quoted}\n")
    return "\n".join(parts) if parts else "_(sin textos nuevos para este emisor)_\n"


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------


def section_a(ctx: Context) -> tuple[str, list[Episode]]:
    s = [f"## A. Clusters L4 con ≥ {MIN_UNITS} unidades económicas\n"]
    owners_by_acc = {a: [o["cik"] for o in os_ if o["cik"]] for a, os_ in ctx.owners.items()}
    purchases = ctx.con.execute(
        "select issuer_cik, transaction_date, accession_number from pl where L4").fetchall()
    eps = sorted((e for e in build_episodes(purchases, owners_by_acc)
                  if e.economic_units >= MIN_UNITS), key=lambda e: (e.issuer_cik, e.start))
    names = dict(ctx.con.execute("select issuer_cik, any_value(issuer_name) from pl "
                                 "group by 1").fetchall())
    s.append(f"Episodios encontrados: **{len(eps)}** (misma definición que `audit_pilot`: "
             "ventana greedy de 7 días calendario por emisor, unidades = componentes de "
             "owners unidos por accession).\n")
    s.append(md_table(["#", "issuer_cik", "issuer_name", "Desde", "Hasta", "Filings",
                       "Compradores ingenuos", "Unidades económicas"],
                      [[i, e.issuer_cik, names.get(e.issuer_cik), e.start, e.end,
                        len(e.accessions), e.naive_buyers, e.economic_units]
                       for i, e in enumerate(eps, 1)]))
    s.append("")
    regs: dict[str, Registry] = defaultdict(Registry)
    for i, e in enumerate(eps, 1):
        reg = regs[e.issuer_cik]
        before = len(reg.order)
        rows = ctx.l4_rows(
            "issuer_cik = ? and transaction_date between ? and ? and accession_number in "
            "(select unnest(?))", [e.issuer_cik, e.start, e.end, sorted(e.accessions)])
        s.append(f"### A.{i} {names.get(e.issuer_cik)} (`{e.issuer_cik}`) — {e.start} a {e.end}"
                 f" — {e.economic_units} unidades económicas, {len(rows)} filas L4\n")
        s.append(_tx_table(ctx, reg, rows))
        s.append("\nTextos literales (nuevos para este emisor):\n")
        s.append(_texts(reg, before))
    return "\n".join(s), eps


def _issuer_profile(ctx: Context, cik: str) -> list[list[Any]]:
    r = ctx.con.execute(
        """
        select count(*), count(distinct accession_number), count(distinct transaction_date),
               min(shares), median(shares), max(shares),
               count(*) filter (where shares < 100),
               count(*) filter (where shares <> floor(shares)),
               count(*) filter (where direct_or_indirect = 'I'),
               count(distinct nature_of_ownership),
               min(price_per_share), max(price_per_share)
        from pl where L4 and issuer_cik = ?
        """, [cik]).fetchone()
    accs = [a for (a,) in ctx.con.execute(
        "select distinct accession_number from pl where L4 and issuer_cik = ?", [cik]
    ).fetchall()]
    owners = {o["cik"] for a in accs for o in ctx.owners.get(a, [])}
    return [
        ["Filas L4", r[0]], ["Filings", r[1]], ["Owners distintos", len(owners)],
        ["Fechas de transacción distintas", r[2]], ["Filas por filing", round(r[0] / r[1], 2)],
        ["shares mín / mediana / máx", f"{r[3]:g} / {r[4]:g} / {r[5]:g}"],
        ["Filas con shares < 100", r[6]], ["Filas con shares fraccionarias", r[7]],
        ["Filas indirectas (I)", r[8]], ["nature_of_ownership distintas", r[9]],
        ["Precio mín / máx", f"{r[10]:g} / {r[11]:g}"],
    ]


def section_b(ctx: Context) -> str:
    s = ["## B. Emisores de alta frecuencia en el Top 10 de L4\n",
         "Indicadores descriptivos automáticos (sin interpretación) + textos literales. "
         "Las filas muestran `shares`/`price_per_share` exactos tal como fueron presentados.\n"]
    for cik in (*FULL_ISSUERS, *SAMPLE_ISSUERS):
        rows = ctx.l4_rows("issuer_cik = ?", [cik])
        if not rows:
            s.append(f"### `{cik}` — sin filas L4 en los trimestres pedidos\n")
            continue
        name = rows[0]["issuer_name"]
        full = cik in FULL_ISSUERS
        s.append(f"### {name} (`{cik}`) — {'todas las filas' if full else 'muestra'}\n")
        s.append(md_table(["Indicador", "Valor"], _issuer_profile(ctx, cik)))
        nat = ctx.con.execute(
            "select coalesce(direct_or_indirect, '∅'), coalesce(nature_of_ownership, '∅'), "
            "count(*) from pl where L4 and issuer_cik = ? group by 1, 2 order by 3 desc",
            [cik]).fetchall()
        s.append("\nDistribución `direct_or_indirect` por `nature_of_ownership`:\n")
        s.append(md_table(["D/I", "nature_of_ownership", "Filas"], nat))
        reg = Registry()
        shown = rows if full else _sample(rows)
        s.append(f"\nFilas ({len(shown)} de {len(rows)}):\n")
        s.append(_tx_table(ctx, reg, shown))
        if not full:  # register texts of all rows so the text list is complete per issuer
            for r in rows:
                _labels_for(ctx, reg, r)
        s.append("\nTextos literales del emisor (todas sus filas L4):\n")
        s.append(_texts(reg))
    return "\n".join(s)


def _sample(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Representative rows: first, median and last by date, from distinct filings if possible."""
    if len(rows) <= SAMPLE_ROWS:
        return rows
    idx = sorted({0, len(rows) // 2, len(rows) - 1})
    return [rows[i] for i in idx]


def render(con: duckdb.DuckDBPyConnection, root: Path, quarters: Sequence[str],
           guard: dict[str, int]) -> str:
    ctx = Context(con)
    runs = []
    for q in quarters:
        p = root / "_runs" / f"{q}.json"
        if p.is_file():
            runs.append(json.loads(p.read_text(encoding="utf-8")))
    head = [
        "# Inspección offline de posibles fugas en Nivel 4 (smoke)\n",
        f"Generado por `python -m insider_intel.lakehouse.inspect_l4` el "
        f"{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}. Trimestres: "
        f"{', '.join(quarters)}. Fuente: Parquet en `"
        f"{root.relative_to(PROJECT_ROOT) if root.is_relative_to(PROJECT_ROOT) else root}`. "
        "Sin precios ni retornos.\n",
    ]
    for r in runs:
        sel = r.get("selection") or ("lexicographic (pre-md5 fix)" if r.get("limit") else "all")
        head.append(f"> Corrida `{r['quarter']}`: limit={r.get('limit')}, selección={sel}, "
                    f"{r['filings_selected']} filings. "
                    + ("**Muestra parcial: no representativa del trimestre.**"
                       if r.get("limit") else "") + "\n")
    a, _ = section_a(ctx)
    b = section_b(ctx)
    foot = (f"\n---\nGuard de red: sockets bloqueados durante toda la ejecución; intentos de "
            f"conexión = **{guard['attempts']}**.\n")
    return "\n".join([*head, a, b, foot])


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
    p = argparse.ArgumentParser(prog="python -m insider_intel.lakehouse.inspect_l4",
                                description="Offline literal-text inspection of L4 leaks.")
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
