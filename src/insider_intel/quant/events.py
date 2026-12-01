"""Point-in-time event engine (T4a): clusters triggered at the acceptance instant tau.

Usage:
    python -m insider_intel.quant.events --quarters 2019q1 ... 2022q4

100 % offline (socket guard). No future price is read and no return is computed.

Eligible rows (protocol §1.1 + 03a + 03b): Level-5 P rows, ``is_common_equity_title``,
``0 <= filing_lag_days <= 15`` (for a 4/A row matched to its original, the lag of the original
row with the same transaction date), minus rows with ``off_market_price_flag = True``
(03b.2: removed before units / materiality). Form 4/A rows supersede the rows they restate
from the 4/A acceptance on (``bitemporal.py``).

Economic units in a window: owners of the same accession are one unit; two INDIRECT rows
(``D/I = 'I'``) of different filings with identical (transaction_date, shares, price) are the
same shared vehicle (Eidos / NGM / Owl Rock): their owners are merged into one unit and the
duplicate row adds no volume (the earliest accepted row is canonical).

Point-in-time trigger: each issuer's filings are replayed in ``acceptance_datetime_utc`` order.
At every arrival t the rows visible at t are scanned for a window of transaction dates of at
most 7 calendar days that contains a FRESH row of the new arrival (acceptance ET date minus
transaction date <= 15 days; a late 4/A only updates visible values, it cannot trigger); the
first window meeting the scenario fires the event at tau = t. Features use only rows visible
at tau. After an event the same scenario is blocked on the issuer until the 30th market day
after its entry day.

Entry: acceptance ET date is a market day and time < 09:00 ET -> that day's open; otherwise the
next market day's open (calendar = dates of ``ff_factors_daily.parquet``).
"""

from __future__ import annotations

import argparse
import bisect
import json
import logging
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.lakehouse.audit_pilot import connect, is_c_level
from insider_intel.lakehouse.ingest import LAKEHOUSE_ROOT, HoldoutError, check_quarters
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.market.ff_factors import DEFAULT_OUT as FF_PATH
from insider_intel.market.ff_factors import PROJECT_ROOT
from insider_intel.market.security_class import is_common_equity_title
from insider_intel.market.validate_prices import TX_PATH
from insider_intel.quant import bitemporal as bt

log = logging.getLogger("insider_intel.quant.events")

QUANT_DIR = PROJECT_ROOT / "data" / "processed" / "quant"
WINDOW_DAYS = 7
MAX_LAG_DAYS = 15
REFRACTORY_MARKET_DAYS = 30
UNIT_MIN_USD = 10_000.0
ENTRY_CUTOFF_ET = time(9, 0)


@dataclass(frozen=True)
class Scenario:
    name: str
    min_units: int  # units counted (with unit_min_usd when given)
    unit_min_usd: float | None
    total_min_usd: float | None
    allow_identical: bool


SCENARIOS = (
    Scenario("primary_cluster", 3, UNIT_MIN_USD, None, False),
    Scenario("sens_mat_b", 3, None, 50_000.0, False),
    Scenario("sens_with_identical", 3, UNIT_MIN_USD, None, True),
    Scenario("sens_2plus", 2, UNIT_MIN_USD, None, False),
)
INDIVIDUAL = "individual_control"


@dataclass(frozen=True)
class Purchase:
    issuer_cik: str
    accession: str
    line: int
    transaction_date: date
    shares: str
    price: str
    direct_or_indirect: str | None
    available_at: datetime  # acceptance instant (UTC, naive)
    superseded_at: datetime | None = None

    @property
    def key(self) -> str:
        return f"{self.accession}#{self.line}"

    @property
    def value(self) -> float:
        try:
            return float(Decimal(self.shares) * Decimal(self.price))
        except (InvalidOperation, ValueError):
            return 0.0


@dataclass(frozen=True)
class Owner:
    cik: str
    is_director: bool | None = None
    is_officer: bool | None = None
    officer_title: str | None = None


@dataclass
class WindowMetrics:
    unit_values: dict[str, float]
    unit_of_row: dict[str, str]
    dup_rows: set[str]
    identical_price: bool
    total_usd: float

    @property
    def n_units(self) -> int:
        return len(self.unit_values)

    def n_units_at_least(self, usd: float) -> int:
        return sum(v >= usd for v in self.unit_values.values())


class _UF:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.p[self.find(a)] = self.find(b)


def window_metrics(rows: Sequence[Purchase], owners_by_acc: dict[str, list[Owner]],
                   dedupe_shared_vehicle: bool = True) -> WindowMetrics:
    uf = _UF()
    first_owner: dict[str, str] = {}
    for acc in {r.accession for r in rows}:
        ciks = [o.cik for o in owners_by_acc.get(acc, []) if o.cik] or [f"acc:{acc}"]
        first_owner[acc] = ciks[0]
        for c in ciks[1:]:
            uf.union(ciks[0], c)
        uf.find(ciks[0])
    dup: set[str] = set()
    if dedupe_shared_vehicle:
        canon: dict[tuple[Any, ...], Purchase] = {}
        for r in sorted(rows, key=lambda r: (r.available_at, r.accession, r.line)):
            if (r.direct_or_indirect or "").upper() != "I":
                continue
            k = (r.transaction_date, bt.norm_decimal(r.shares), bt.norm_decimal(r.price))
            c = canon.get(k)
            if c is None:
                canon[k] = r
            elif c.accession != r.accession:
                dup.add(r.key)
                uf.union(first_owner[c.accession], first_owner[r.accession])
    unit_of_row = {r.key: uf.find(first_owner[r.accession]) for r in rows}
    values: dict[str, float] = defaultdict(float)
    prices = set()
    for r in rows:
        values.setdefault(unit_of_row[r.key], 0.0)
        if r.key in dup:
            continue
        values[unit_of_row[r.key]] += r.value
        prices.add(bt.norm_decimal(r.price))
    return WindowMetrics(dict(values), unit_of_row, dup, len(prices) == 1,
                         sum(values.values()))


def satisfies(sc: Scenario, m: WindowMetrics) -> bool:
    if not sc.allow_identical and m.identical_price:
        return False
    n = m.n_units_at_least(sc.unit_min_usd) if sc.unit_min_usd is not None else m.n_units
    if n < sc.min_units:
        return False
    return sc.total_min_usd is None or m.total_usd >= sc.total_min_usd


# ----------------------------------------------------------------------------
# Calendar / entry clock
# ----------------------------------------------------------------------------


class MarketCalendar:
    def __init__(self, days: Iterable[date]) -> None:
        self.days = sorted(set(days))
        self._set = set(self.days)

    def is_open(self, d: date) -> bool:
        return d in self._set

    def next_after(self, d: date) -> date | None:
        i = bisect.bisect_right(self.days, d)
        return self.days[i] if i < len(self.days) else None

    def offset(self, d: date, n: int) -> date | None:
        """Market day n sessions after market day d (d must be a market day)."""
        i = bisect.bisect_left(self.days, d)
        j = i + n
        return self.days[j] if 0 <= j < len(self.days) else None

    def window_before(self, d: date, n: int) -> list[date]:
        """The n market days strictly before d."""
        i = bisect.bisect_left(self.days, d)
        return self.days[max(0, i - n):i]


def entry_date(acc_date_et: date, acc_time_et: time | None, cal: MarketCalendar) -> date | None:
    if cal.is_open(acc_date_et) and acc_time_et is not None and acc_time_et < ENTRY_CUTOFF_ET:
        return acc_date_et
    return cal.next_after(acc_date_et)


# ----------------------------------------------------------------------------
# Point-in-time replay
# ----------------------------------------------------------------------------


@dataclass
class ArrivalInfo:
    acceptance_date_et: date
    acceptance_time_et: time | None
    acceptance_datetime_et: str | None


@dataclass
class Event:
    scenario: str
    issuer_cik: str
    tau_utc: datetime
    trigger_accession: str
    acceptance_datetime_et: str | None
    acceptance_date_et: date
    entry_date: date | None
    metrics: WindowMetrics
    rows: list[Purchase]
    owners: list[Owner] = field(default_factory=list)

    def record(self) -> dict[str, Any]:
        rows, m = self.rows, self.metrics
        tds = [r.transaction_date for r in rows]
        has_officer = any(o.is_officer for o in self.owners)
        return {
            "scenario": self.scenario, "issuer_cik": self.issuer_cik,
            "event_id": f"{self.issuer_cik}:{self.scenario}:{self.tau_utc.isoformat()}",
            "tau_utc": self.tau_utc, "acceptance_datetime_et": self.acceptance_datetime_et,
            "acceptance_date_et": self.acceptance_date_et, "entry_date": self.entry_date,
            "trigger_accession": self.trigger_accession,
            "event_year": self.acceptance_date_et.year,
            "n_units": m.n_units, "n_units_ge_10k": m.n_units_at_least(UNIT_MIN_USD),
            "total_usd": m.total_usd,
            "unit_values_usd": sorted(m.unit_values.values(), reverse=True),
            "all_buyers_identical_price": m.identical_price,
            "has_c_level": any(is_c_level(o.officer_title) for o in self.owners),
            "only_directors": (not has_officer) and any(o.is_director for o in self.owners),
            "first_tx_date": min(tds), "last_tx_date": max(tds),
            "tx_date_span_days": (max(tds) - min(tds)).days,
            "n_rows": len(rows), "n_shared_vehicle_dup_rows": len(m.dup_rows),
            "n_filings": len({r.accession for r in rows}),
            "accessions": sorted({r.accession for r in rows}),
            "row_keys": [r.key for r in rows],
        }


def replay_issuer(purchases: Sequence[Purchase], owners_by_acc: dict[str, list[Owner]],
                  arrivals: dict[str, ArrivalInfo], cal: MarketCalendar,
                  scenarios: Sequence[Scenario] = SCENARIOS, individual: bool = True,
                  dedupe_shared_vehicle: bool = True) -> list[Event]:
    """Replay ONE issuer's purchases in acceptance order and fire point-in-time events."""
    if not purchases:
        return []
    issuer = purchases[0].issuer_cik
    times = sorted({p.available_at for p in purchases})
    blocked: dict[str, date] = {}
    events: list[Event] = []
    span = timedelta(days=WINDOW_DAYS - 1)
    names = [s.name for s in scenarios] + ([INDIVIDUAL] if individual else [])
    for t in times:
        visible = [p for p in purchases if bt.is_visible(p.available_at, p.superseded_at, t)]
        arrived = [p for p in visible if p.available_at == t]
        if not arrived:
            continue
        trigger_acc = min(p.accession for p in arrived)
        info = arrivals[trigger_acc]
        # Only FRESH news can trigger: a late 4/A restating old purchases updates the visible
        # values but cannot fire an event long after the trades (tau - transaction <= 15 d).
        new = [p for p in arrived
               if (info.acceptance_date_et - p.transaction_date).days <= MAX_LAG_DAYS]
        if not new:
            continue
        live = [n for n in names if not (n in blocked and info.acceptance_date_et < blocked[n])]
        if not live:
            continue
        new_keys = {p.key for p in new}
        lo = min(p.transaction_date for p in new) - span
        hi = max(p.transaction_date for p in new)
        starts = sorted({p.transaction_date for p in visible if lo <= p.transaction_date <= hi})
        fired: list[tuple[str, WindowMetrics, list[Purchase]]] = []
        cache: dict[date, tuple[WindowMetrics, list[Purchase]]] = {}
        for sc in scenarios:
            if sc.name not in live:
                continue
            for d in starts:
                if d not in cache:
                    win = [p for p in visible if d <= p.transaction_date <= d + span]
                    cache[d] = (window_metrics(win, owners_by_acc, dedupe_shared_vehicle), win)
                m, win = cache[d]
                if new_keys.isdisjoint(p.key for p in win):
                    continue
                if satisfies(sc, m):
                    fired.append((sc.name, m, win))
                    break
        if individual and INDIVIDUAL in live:
            lo7 = min(p.transaction_date for p in new) - timedelta(days=WINDOW_DAYS)
            hi7 = max(p.transaction_date for p in new) + timedelta(days=WINDOW_DAYS)
            around = [p for p in visible if lo7 <= p.transaction_date <= hi7]
            m = window_metrics(around, owners_by_acc, dedupe_shared_vehicle)
            if m.n_units == 1 and m.total_usd >= UNIT_MIN_USD:
                fired.append((INDIVIDUAL, m, around))
        for name, m, win in fired:
            ent = entry_date(info.acceptance_date_et, info.acceptance_time_et, cal)
            owners = [o for acc in sorted({p.accession for p in win})
                      for o in owners_by_acc.get(acc, [])]
            events.append(Event(name, issuer, t, trigger_acc, info.acceptance_datetime_et,
                                info.acceptance_date_et, ent, m, list(win), owners))
            if ent is not None:
                until = cal.offset(ent, REFRACTORY_MARKET_DAYS)
                blocked[name] = until or date.max
    return events


def greedy_count(purchases: Sequence[Purchase], owners_by_acc: dict[str, list[Owner]],
                 scenario: Scenario, dedupe_shared_vehicle: bool) -> int:
    """Static (end-of-sample) greedy episodes meeting the scenario: the pre-T4 counting rule
    of audit_pilot, used only to measure the funnel steps before the point-in-time replay."""
    by_issuer: dict[str, list[Purchase]] = defaultdict(list)
    for p in purchases:
        by_issuer[p.issuer_cik].append(p)
    span = timedelta(days=WINDOW_DAYS - 1)
    n = 0
    for rows in by_issuer.values():
        rows = sorted(rows, key=lambda p: p.transaction_date)
        i = 0
        while i < len(rows):
            start = rows[i].transaction_date
            j = i
            while j < len(rows) and rows[j].transaction_date <= start + span:
                j += 1
            win = rows[i:j]
            m = window_metrics(win, owners_by_acc, dedupe_shared_vehicle)
            if m.n_units >= 3 and satisfies(scenario, m):
                n += 1
            i = j
    return n


# ----------------------------------------------------------------------------
# Data loading (lakehouse) and pipeline
# ----------------------------------------------------------------------------


@dataclass
class Inputs:
    rows: list[dict[str, Any]]
    owners_by_acc: dict[str, list[Owner]]
    arrivals: dict[str, ArrivalInfo]
    filings: list[bt.FilingInfo]


def load_inputs(root: Path, quarters: Sequence[str]) -> Inputs:
    con = connect(root, quarters)
    rows = [dict(zip(("issuer_cik", "accession", "line", "transaction_date", "shares", "price",
                      "di", "security_title", "lag", "L5", "document_type"), r, strict=True))
            for r in con.execute(
                "select issuer_cik, accession_number, line_number, transaction_date, "
                "shares_exact, price_per_share_exact, direct_or_indirect, security_title, "
                "filing_lag_days, L5, document_type from pl").fetchall()]
    owners_by_acc: dict[str, list[Owner]] = defaultdict(list)
    for acc, cik, isd, iso, title in con.execute(
            "select accession_number, owner_cik, is_director, is_officer, officer_title "
            "from owners order by accession_number, owner_index").fetchall():
        owners_by_acc[acc].append(Owner(cik, isd, iso, title))
    arrivals: dict[str, ArrivalInfo] = {}
    filings: list[bt.FilingInfo] = []
    p_accs = {r["accession"] for r in rows}
    for (acc, issuer, doc, fad, dos, utc, et_iso, et_date, et_time) in con.execute(
            "select accession_number, issuer_cik, document_type, filed_as_of_date, "
            "date_of_original_submission, acceptance_datetime_utc at time zone 'UTC', "
            "acceptance_datetime_et, acceptance_date_et, acceptance_time_et from filings"
    ).fetchall():
        if acc not in p_accs or utc is None:
            continue
        arrivals[acc] = ArrivalInfo(et_date, et_time, et_iso)
        filings.append(bt.FilingInfo(acc, issuer, doc,
                                     frozenset(o.cik for o in owners_by_acc.get(acc, [])
                                               if o.cik), fad, dos, utc))
    utc_of ={f.accession: f.acceptance_utc for f in filings}
    for r in rows:
        r["available_at"] = utc_of.get(r["accession"])
    return Inputs(rows, dict(owners_by_acc), arrivals, filings)


def quarter_windows(quarters: Sequence[str]) -> list[tuple[date, date]]:
    out = []
    for q in quarters:
        y, n = int(q[:4]), int(q[-1])
        start = date(y, 3 * (n - 1) + 1, 1)
        end = (date(y + 1, 1, 1) if n == 4 else date(y, 3 * n + 1, 1)) - timedelta(days=1)
        out.append((start, end))
    return out


def build_purchases(inp: Inputs, quarters: Sequence[str], off_market: set[tuple[str, str, int]],
                    *, bitemporal: bool = True, drop_off_market: bool = True
                    ) -> tuple[list[Purchase], bt.AmendmentAudit, dict[str, int]]:
    rows = [r for r in inp.rows if r["available_at"] is not None]
    superseded, original_of, audit = ({}, {}, bt.AmendmentAudit())
    if bitemporal:
        superseded, original_of, audit = bt.resolve_amendments(
            inp.filings, [bt.RowInfo(r["accession"], r["line"], r["transaction_date"],
                                     r["shares"]) for r in rows], quarter_windows(quarters))
    lag_by_acc_date: dict[tuple[str, date], int] = {}
    for r in rows:
        if r["lag"] is not None and r["transaction_date"] is not None:
            k = (r["accession"], r["transaction_date"])
            lag_by_acc_date[k] = min(lag_by_acc_date.get(k, r["lag"]), r["lag"])
    counts = {"p_rows": len(rows), "l5": 0, "common": 0, "fresh": 0, "off_market_dropped": 0}
    out = []
    for r in rows:
        if not r["L5"] or r["transaction_date"] is None:
            continue
        counts["l5"] += 1
        if not is_common_equity_title(r["security_title"]):
            continue
        counts["common"] += 1
        lag = r["lag"]
        orig = original_of.get(r["accession"])
        if orig is not None and (orig, r["transaction_date"]) in lag_by_acc_date:
            lag = min(lag if lag is not None else 10**6,
                      lag_by_acc_date[(orig, r["transaction_date"])])
        if lag is None or not 0 <= lag <= MAX_LAG_DAYS:
            continue
        counts["fresh"] += 1
        if drop_off_market and (r["issuer_cik"], r["accession"], r["line"]) in off_market:
            counts["off_market_dropped"] += 1
            continue
        out.append(Purchase(r["issuer_cik"], r["accession"], r["line"], r["transaction_date"],
                            r["shares"], r["price"], r["di"], r["available_at"],
                            superseded.get((r["accession"], r["line"]))))
    return out, audit, counts


def load_off_market(tx_path: Path = TX_PATH) -> set[tuple[str, str, int]]:
    if not tx_path.is_file():
        return set()
    df = pl.read_parquet(tx_path).filter(pl.col("off_market_price_flag").fill_null(False))
    return {(c, a, int(n)) for c, a, n in df.select("issuer_cik", "accession_number",
                                                     "line_number").iter_rows()}


def run_engine(purchases: Sequence[Purchase], inp: Inputs, cal: MarketCalendar
               ) -> list[Event]:
    by_issuer: dict[str, list[Purchase]] = defaultdict(list)
    for p in purchases:
        by_issuer[p.issuer_cik].append(p)
    events: list[Event] = []
    for cik in sorted(by_issuer):
        events.extend(replay_issuer(by_issuer[cik], inp.owners_by_acc, inp.arrivals, cal))
    return events


EVENT_SCHEMA = {
    "scenario": pl.Utf8, "issuer_cik": pl.Utf8, "event_id": pl.Utf8,
    "tau_utc": pl.Datetime("us"), "acceptance_datetime_et": pl.Utf8,
    "acceptance_date_et": pl.Date, "entry_date": pl.Date, "trigger_accession": pl.Utf8,
    "event_year": pl.Int32, "n_units": pl.Int32, "n_units_ge_10k": pl.Int32,
    "total_usd": pl.Float64, "unit_values_usd": pl.List(pl.Float64),
    "all_buyers_identical_price": pl.Boolean, "has_c_level": pl.Boolean,
    "only_directors": pl.Boolean, "first_tx_date": pl.Date, "last_tx_date": pl.Date,
    "tx_date_span_days": pl.Int32, "n_rows": pl.Int32, "n_shared_vehicle_dup_rows": pl.Int32,
    "n_filings": pl.Int32, "accessions": pl.List(pl.Utf8), "row_keys": pl.List(pl.Utf8),
}


def events_frame(events: Iterable[Event]) -> pl.DataFrame:
    recs = [e.record() for e in events]
    return pl.DataFrame([{k: r.get(k) for k in EVENT_SCHEMA} for r in recs], schema=EVENT_SCHEMA)


def run(quarters: Sequence[str], *, root: Path = LAKEHOUSE_ROOT, out_dir: Path = QUANT_DIR
        ) -> dict[str, Any]:
    from insider_intel.quant import delisting_audit, universe

    qs = check_quarters(quarters, allow_holdout_structure_only=False)
    with no_network_guard() as guard:
        inp = load_inputs(root, qs)
        cal = MarketCalendar(pl.read_parquet(FF_PATH)["date"].to_list())
        off = load_off_market()
        primary = SCENARIOS[0]
        funnel: dict[str, Any] = {}
        # pre-T4 baseline and static steps (a)-(c), greedy counting as in audit_pilot
        p0, _, _ = build_purchases(inp, qs, off, bitemporal=False, drop_off_market=False)
        funnel["pre_t4_greedy"] = greedy_count(p0, inp.owners_by_acc, primary, False)
        pa, audit, _ = build_purchases(inp, qs, off, bitemporal=True, drop_off_market=False)
        pa_end = [p for p in pa if p.superseded_at is None]
        funnel["a_bitemporal"] = greedy_count(pa_end, inp.owners_by_acc, primary, False)
        funnel["b_shared_vehicle"] = greedy_count(pa_end, inp.owners_by_acc, primary, True)
        pc, _, counts = build_purchases(inp, qs, off, bitemporal=True, drop_off_market=True)
        funnel["c_off_market"] = greedy_count([p for p in pc if p.superseded_at is None],
                                              inp.owners_by_acc, primary, True)
        funnel["row_counts"] = {**counts, "pre_t4_rows": len(p0)}
        # (d) point-in-time replay with refractory windows
        events = run_engine(pc, inp, cal)
        df = events_frame(events)
        funnel["d_point_in_time"] = df.filter(pl.col("scenario") == primary.name).height
        df = universe.add_universe_flags(df, cal)
        prim = df.filter(pl.col("scenario") == primary.name)
        funnel["e_price_admissible"] = prim.filter(pl.col("price_series_admissible")).height
        funnel["f_investable"] = prim.filter(pl.col("is_investable_primary")).height
        audit_df = delisting_audit.audit_events(prim.filter(~pl.col("price_series_admissible")))
    if guard["attempts"]:
        raise NetworkAttempted(f"{guard['attempts']} network attempts")
    out_dir.mkdir(parents=True, exist_ok=True)
    sens_names = [s.name for s in SCENARIOS[1:]]
    prim.write_parquet(out_dir / "events_primary.parquet")
    df.filter(pl.col("scenario").is_in(sens_names)).write_parquet(
        out_dir / "events_sensitivities.parquet")
    df.filter(pl.col("scenario") == INDIVIDUAL).write_parquet(
        out_dir / "events_individual_control.parquet")
    audit_df.write_parquet(out_dir / "events_delisting_audit.parquet")
    meta = {"quarters": qs, "funnel": funnel,
            "amendments": {"n_4a": audit.n_amendments, "matched": audit.matched,
                           "matched_by_original_date": audit.matched_by_original_date,
                           "matched_by_rows": audit.matched_by_rows,
                           "unmatched": audit.unmatched,
                           "unmatched_reasons": dict(audit.unmatched_reasons),
                           "rows_superseded": audit.rows_superseded},
            "events_by_scenario": dict(df.group_by("scenario").len().iter_rows()),
            "socket_guard_attempts": guard["attempts"],
            "run_at": datetime.now().astimezone().isoformat()}
    (out_dir / "events_run.json").write_text(json.dumps(meta, indent=1, default=str),
                                             encoding="utf-8")
    return meta


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.quant.events",
                                description="Offline point-in-time event engine (T4a).")
    p.add_argument("--quarters", nargs="+", required=True, metavar="YYYYqN")
    p.add_argument("--root", type=Path, default=LAKEHOUSE_ROOT)
    p.add_argument("--out-dir", type=Path, default=QUANT_DIR)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        meta = run(args.quarters, root=args.root, out_dir=args.out_dir)
    except (HoldoutError, ValueError, FileNotFoundError, NetworkAttempted) as exc:
        log.error("%s", exc)
        return 2
    log.info("T4a done: %s", json.dumps(meta["funnel"], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
