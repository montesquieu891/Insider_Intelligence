# ruff: noqa: RUF001  (Spanish report text: typographic minus, en dash, alpha and times signs are intentional)
"""T4b — research MVP on frozen T4a events (pilot 2019 + 2022, or a contiguous in-sample).

Usage:
    python -m insider_intel.quant.evaluate                      # pilot 2019 + 2022
    python -m insider_intel.quant.evaluate --quarters 2016q1 ... 2022q4 \
        --events-dir data/processed/quant/is_2016_2022           # Amendment 03d

100 % offline (socket guard). Reads ``<events-dir>/events_*.parquet``, the cached
prices ``data/raw/prices/`` (only bars < 2023-01-01, Amendment 03c.2), the Kenneth French
daily factors and the lakehouse (to clean the M2 controls and read Form 4 prices of the
missing events). Writes ``<events-dir>/results/`` and the report (pilot:
``docs/t4b_empirical_results_pilot.md``; otherwise ``docs/t4b_empirical_results_<y0>_<y1>.md``)
and appends to ``docs/trials_log.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from insider_intel.lakehouse.audit_pilot import md_table
from insider_intel.lakehouse.ingest import LAKEHOUSE_ROOT
from insider_intel.lakehouse.offline import NetworkAttempted, no_network_guard
from insider_intel.market.ff_factors import DEFAULT_OUT as FF_PATH
from insider_intel.market.ff_factors import PROJECT_ROOT
from insider_intel.quant import ctpr
from insider_intel.quant import events as ev
from insider_intel.quant import incremental as inc
from insider_intel.quant import inference as inf
from insider_intel.quant import returns as rt
from insider_intel.quant import sensitivities as sens
from insider_intel.quant import survival_bounds as sb

log = logging.getLogger("insider_intel.quant.evaluate")

QUANT_DIR = ev.QUANT_DIR
RESULTS_DIR = QUANT_DIR / "results"
REPORT_PATH = PROJECT_ROOT / "docs" / "t4b_empirical_results_pilot.md"
TRIALS_LOG = PROJECT_ROOT / "docs" / "trials_log.md"
PROTOCOL = PROJECT_ROOT / "docs" / "03_preregistered_protocol.md"
AMENDMENT_03D = PROJECT_ROOT / "docs" / "03d_amendment_insample_2016_2022.md"
QUARTERS = ("2019q1", "2019q2", "2019q3", "2019q4", "2022q1", "2022q2", "2022q3", "2022q4")
MAIN_H = (20, 60)
BASE_SETS_EW = ("primary", "s1_mat_b", "s2_with_identical", "s3_2plus", "price_ge_5")
CTPR_SETS_EW = (*BASE_SETS_EW, "year_2019", "year_2022")  # pilot


def sample_years(quarters: Sequence[str]) -> tuple[int, ...]:
    """Distinct years of the quarters; refuses the holdout (>= 2023)."""
    years = sorted({int(q[:4]) for q in quarters})
    if not years or years[-1] >= rt.HOLDOUT_WALL.year:
        raise ValueError(f"quarters must be in-sample (< {rt.HOLDOUT_WALL.year}): {quarters}")
    return tuple(years)


def ctpr_sets(years: Sequence[int]) -> tuple[str, ...]:
    return (*BASE_SETS_EW, *(f"year_{y}" for y in sorted(years)))


def sample_label(years: Sequence[int]) -> str:
    ys = sorted(years)
    contiguous = ys == list(range(ys[0], ys[-1] + 1))
    return f"{ys[0]}–{ys[-1]}" if contiguous and len(ys) > 2 else " + ".join(map(str, ys))


def rel_to_project(path: Path) -> str:
    """POSIX path relative to the project root when possible (absolute or cwd-relative input)."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def default_report(quarters: Sequence[str]) -> Path:
    if tuple(quarters) == QUARTERS:
        return REPORT_PATH
    ys = sample_years(quarters)
    return PROJECT_ROOT / "docs" / f"t4b_empirical_results_{ys[0]}_{ys[-1]}.md"
EVENT_COLS = ("event_id", "scenario", "issuer_cik", "issuer_name", "ticker", "entry_date",
              "first_tx_date", "acceptance_datetime_et", "event_year", "has_c_level",
              "only_directors", "price_ge_5", "total_usd", "addv_60d_usd", "n_units")


# ----------------------------------------------------------------------------
# Event returns
# ----------------------------------------------------------------------------


def compute_returns(frames: Sequence[pl.DataFrame], cal: ev.MarketCalendar,
                    mkt: dict[Any, float]) -> tuple[pl.DataFrame, pl.DataFrame,
                                                    dict[str, rt.PriceSeries | None]]:
    cache: dict[str, rt.PriceSeries | None] = {}
    quality: list[dict[str, Any]] = []
    recs = []
    for f in frames:
        for e in f.select(*EVENT_COLS).iter_rows(named=True):
            cik = e["issuer_cik"]
            if cik not in cache:
                s, q = rt.load_series(cik)
                cache[cik] = s
                quality.extend(q)
            r = rt.event_returns(cache[cik], e["entry_date"], e["first_tx_date"], cal, mkt)
            recs.append({**e, **r})
    out = pl.DataFrame(recs, infer_schema_length=None)
    qdf = pl.DataFrame(quality, schema={"issuer_cik": pl.Utf8, "date": pl.Date,
                                        "issue": pl.Utf8, "value": pl.Float64})
    return out, qdf, cache


def summarize(values: Sequence[float], issuers: Sequence[str], months: Sequence[str]
              ) -> dict[str, Any]:
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return {"n": 0}
    mt = inf.mean_test(v, issuers, months)
    lo, hi = inf.cluster_bootstrap_ci(v, issuers)
    return {"n": len(v), "mean": float(v.mean()), "median": float(np.median(v)),
            "win_rate": float((v > 0).mean()), "ci_lo": lo, "ci_hi": hi, "t": mt["t"],
            "p": mt["p"]}


def col_summary(df: pl.DataFrame, col: str) -> dict[str, Any]:
    d = df.filter(pl.col(col).is_not_null())
    return summarize(d[col].to_list(), d["issuer_cik"].to_list(), d["year_month"].to_list())


# ----------------------------------------------------------------------------
# CTPR
# ----------------------------------------------------------------------------


def positions_for(df: pl.DataFrame, h: int, cache: dict[str, rt.PriceSeries | None],
                  cal: ev.MarketCalendar) -> list[ctpr.Position]:
    out = []
    for eid, cik, entry, addv in df.select("event_id", "issuer_cik", "entry_date",
                                           "addv_60d_usd").iter_rows():
        s = cache.get(cik)
        if s is None or entry is None or entry >= rt.HOLDOUT_WALL:
            continue
        rets = rt.position_returns(s, entry, h, cal)
        if rets:
            out.append(ctpr.Position(eid, float(addv or 0.0), rets))
    return out


def run_ctpr(sets: dict[str, pl.DataFrame], cache: dict[str, rt.PriceSeries | None],
             cal: ev.MarketCalendar, ff: pl.DataFrame,
             sets_ew: Sequence[str] = CTPR_SETS_EW) -> dict[str, Any]:
    regs, costs, daily, gross_excess = [], [], [], {}
    configs = [("primary", "ew"), ("primary", "addv")] + [
        (k, "ew") for k in sets_ew if k != "primary"]
    for name, wt in configs:
        for h in MAIN_H:
            pos = positions_for(sets[name], h, cache, cal)
            for c in ctpr.COSTS_BPS:
                port = ctpr.build_portfolio(pos, wt, c)
                st = ctpr.portfolio_stats(port, ff)
                cfg = {"set": name, "weighting": wt, "horizon": h, "cost_bps": c,
                       "n_events": len(pos)}
                if c == 0.0:
                    gross_excess[(name, wt, h)] = ctpr.excess_series(port, ff)
                    daily.append(port.with_columns(pl.lit(name).alias("set"),
                                                   pl.lit(wt).alias("weighting"),
                                                   pl.lit(h).alias("horizon")))
                    for m in ctpr.MODELS:
                        regs.append({**cfg, **st, **ctpr.regress(port, ff, m)})
                rg = ctpr.regress(port, ff, ctpr.PRIMARY_MODEL)
                costs.append({**cfg, **st, "alpha_annual_7f": rg["alpha_annual"],
                              "t_alpha_7f": rg["t_alpha"]})
    # Deflated Sharpe: N = gross portfolios evaluated, V[SR] across them
    srs = [inf.sharpe(x) for x in gross_excess.values()]
    sr_var = float(np.nanvar(srs, ddof=1))
    n_trials = len(gross_excess)
    for c in costs:
        if c["set"] != "primary":
            continue
        pos = positions_for(sets["primary"], c["horizon"], cache, cal)
        port = ctpr.build_portfolio(pos, c["weighting"], c["cost_bps"])
        c.update({f"dsr_{k}": v for k, v in inf.deflated_sharpe(
            ctpr.excess_series(port, ff), n_trials, sr_var).items()})
    regs_df = pl.DataFrame(regs, infer_schema_length=None)
    prim = regs_df.filter((pl.col("set") == "primary") & (pl.col("model") == ctpr.PRIMARY_MODEL))
    holm = dict(zip(zip(prim["weighting"].to_list(), prim["horizon"].to_list(), strict=True),
                    inf.holm(prim["p_alpha"].to_list()), strict=True))
    return {"regs": regs_df, "costs": pl.DataFrame(costs, infer_schema_length=None),
            "daily": pl.concat(daily), "holm": holm, "n_trials": n_trials, "sr_var": sr_var}


# ----------------------------------------------------------------------------
# Incremental test, sensitivities, survival
# ----------------------------------------------------------------------------


def load_purchases(quarters: Sequence[str] = QUARTERS) -> tuple[list[ev.Purchase], ev.Inputs]:
    inp = ev.load_inputs(LAKEHOUSE_ROOT, list(quarters))
    p, _, _ = ev.build_purchases(inp, list(quarters), ev.load_off_market(), bitemporal=True,
                                 drop_off_market=True)
    return [x for x in p if x.superseded_at is None], inp


def avg_form4_price(row_keys: Sequence[str], rows_by_key: dict[str, tuple[str, str]]
                    ) -> float | None:
    sh = val = Decimal(0)
    for k in row_keys:
        r = rows_by_key.get(k)
        if r is None:
            continue
        try:
            s, p = Decimal(r[0]), Decimal(r[1])
        except (InvalidOperation, TypeError):
            continue
        sh += s
        val += s * p
    return float(val / sh) if sh > 0 else None


def run_incremental(rets: pl.DataFrame, controls_all: pl.DataFrame, primary_inv: pl.DataFrame,
                    purchases: list[ev.Purchase], inp: ev.Inputs, cal: ev.MarketCalendar,
                    years: Sequence[int] = inc.PILOT_YEARS) -> dict[str, Any]:
    windows = inc.multi_unit_windows(purchases, inp.owners_by_acc)
    ctrl = controls_all.filter(pl.col("is_investable_primary"))
    ctrl = inc.clean_controls(ctrl, windows, cal)
    feat = rets.select("event_id", "prior_ret_20d", "prior_ret_60d", "vol_60d",
                       *[f"bhar_mkt_{h}" for h in rt.HORIZONS])
    t = inc.add_match_vars(primary_inv.join(feat, on="event_id", how="left"), years)
    c_all = inc.add_match_vars(ctrl.join(feat, on="event_id", how="left"), years)
    controls = inc.controls_for(years)
    c = c_all.filter(~pl.col("contaminated_pm30"))
    res: dict[str, Any] = {"n_controls_investable": ctrl.height,
                           "n_controls_contaminated": int(ctrl["contaminated_pm30"].sum()),
                           "n_controls_clean": c.height,
                           "n_issuers_with_multi_unit_windows": len(windows)}
    pairs1 = inc.match(t, c, k=1)
    pairs3 = inc.match(t, c, k=3)
    res["pairs1"], res["pairs3"] = pairs1, pairs3
    res["balance1"] = inc.balance(t, c, pairs1)
    res["balance3"] = inc.balance(t, c, pairs3)
    res["n_treated"] = t.height
    res["matched1"] = pairs1["treated_id"].n_unique()
    res["matched3_full"] = int((pairs3.group_by("treated_id").len()["len"] == 3).sum())
    res["matched3_any"] = pairs3["treated_id"].n_unique()
    res["diff1"] = pl.DataFrame([inc.matched_differential(t, c, pairs1, h)
                                 for h in rt.HORIZONS], infer_schema_length=None)
    res["diff3"] = pl.DataFrame([inc.matched_differential(t, c, pairs3, h)
                                 for h in rt.HORIZONS], infer_schema_length=None)
    pooled = pl.concat([t.with_columns(pl.lit(1.0).alias("is_cluster")),
                        c.with_columns(pl.lit(0.0).alias("is_cluster"))], how="diagonal")
    regs = []
    for h in MAIN_H:
        for fe in (False, True):
            regs.append(inc.regression(pooled, f"bhar_mkt_{h}", "is_cluster", controls,
                                       month_fe=fe))
    res["regs"] = pl.DataFrame(regs)
    h3 = t.filter(pl.col("has_c_level") | pl.col("only_directors")).with_columns(
        pl.col("has_c_level").cast(pl.Float64).alias("c_level"))
    res["h3"] = pl.DataFrame([inc.regression(h3, f"bhar_mkt_{h}", "c_level", controls)
                              for h in MAIN_H])
    res["treated"], res["controls_clean"], res["controls_all"] = t, c, c_all
    return res


def year_tests(primary_rets: pl.DataFrame, h: int, years: Sequence[int] = inc.PILOT_YEARS
               ) -> list[dict[str, Any]]:
    """BHAR on year dummies (first sample year = base), 2-way clustered (Amendment 03d.3).
    Pilot: the single 2022-minus-2019 test of 03c.5."""
    d = primary_rets.filter(pl.col(f"bhar_mkt_{h}").is_not_null())
    dums = inc.year_dummies(years)
    X = np.column_stack([np.ones(d.height)] + [(d["event_year"] == int(c[5:]))
                                               .cast(pl.Float64).to_numpy() for c in dums])
    r = inf.ols_cluster(d[f"bhar_mkt_{h}"].to_numpy(), X, ["const", *dums],
                        [d["issuer_cik"].to_list(), d["year_month"].to_list()])
    base = sorted(years)[0]
    return [{"test_id": f"{c}_minus_{base}_BHAR_H{h}", "n": d.height, **r.coef(c)}
            for c in dums]


# ----------------------------------------------------------------------------
# Trials log, run metadata
# ----------------------------------------------------------------------------


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, text=True,
                              capture_output=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def append_trials_log(configs: list[str], n_trials: int, protocol_hash: str,
                      path: Path = TRIALS_LOG, sample: str = "2019 + 2022") -> str:
    h = hashlib.sha256("\n".join(sorted(configs)).encode()).hexdigest()[:16]
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.is_file()
    text = path.read_text(encoding="utf-8") if not new else ""
    add = []
    if new:
        add.append("# Log de ensayos (append-only, protocolo §5.3)\n\n"
                   "Cada corrida de evaluación agrega una línea. La lista de configuraciones "
                   "se escribe la primera vez que aparece su hash. $N$ del Deflated Sharpe = "
                   "número de portafolios brutos distintos evaluados.\n")
    if f"config `{h}`" not in text:
        add.append(f"\n## Conjunto de configuraciones `{h}` (T4b)\n\n"
                   + "\n".join(f"- {c}" for c in sorted(configs)) + "\n")
    add.append(f"\n- {now} · T4b `evaluate` · muestra {sample} · config `{h}` · "
               f"N portafolios brutos = {n_trials}"
               f" · commit `{git_head()[:12]}` · protocolo `{protocol_hash[:16]}`\n")
    with path.open("a", encoding="utf-8") as fh:
        fh.write("".join(add))
    return h


# ----------------------------------------------------------------------------
# Main pipeline
# ----------------------------------------------------------------------------


def run(out_dir: Path = RESULTS_DIR, report_path: Path = REPORT_PATH,
        trials_log: Path = TRIALS_LOG, quarters: Sequence[str] = QUARTERS,
        events_dir: Path = QUANT_DIR) -> dict[str, Any]:
    years = sample_years(quarters)
    sets_ew = ctpr_sets(years)
    with no_network_guard() as guard:
        primary = pl.read_parquet(events_dir / "events_primary.parquet")
        sens_df = pl.read_parquet(events_dir / "events_sensitivities.parquet")
        controls = pl.read_parquet(events_dir / "events_individual_control.parquet")
        audit = pl.read_parquet(events_dir / "events_delisting_audit.parquet")
        ev_years = set(primary["event_year"].unique().to_list())
        if not ev_years <= set(years):
            raise ValueError(f"events in {events_dir} span {sorted(ev_years)}, not {years}")
        ff_all = pl.read_parquet(FF_PATH)
        cal = ev.MarketCalendar(ff_all["date"].to_list())
        ff = ff_all.filter((pl.col("date") < rt.HOLDOUT_WALL) & pl.col("mkt_rf").is_not_null())
        mkt = rt.market_gross(ff_all)
        for f in (primary, sens_df, controls):  # events are dated by acceptance (tau)
            assert f["acceptance_date_et"].max() < rt.HOLDOUT_WALL, "holdout event in input"
        sets = sens.subsets(primary, sens_df, years)
        ctrl_inv = controls.filter(pl.col("is_investable_primary"))
        frames = [sets["primary"], *(sets[k] for k in sens.SENS_SCENARIOS), ctrl_inv]
        log.info("computing event returns for %d events", sum(f.height for f in frames))
        rets, quality, cache = compute_returns(frames, cal, mkt)
        rets = rets.with_columns(pl.col("entry_date").dt.strftime("%Y-%m").alias("year_month"))
        max_bar = max(s.last_date for s in cache.values() if s is not None)
        assert max_bar < rt.HOLDOUT_WALL
        by_id = {k: rets.filter(pl.col("event_id").is_in(v["event_id"].to_list()))
                 for k, v in sets.items()}
        log.info("CTPR")
        ct = run_ctpr(sets, cache, cal, ff, sets_ew)
        log.info("loading lakehouse purchases (M2 cleaning, Form 4 prices)")
        purchases, inp = load_purchases(quarters)
        log.info("incremental test")
        incr = run_incremental(rets, controls, sets["primary"], purchases, inp, cal, years)
        # sensitivities family
        tests: list[dict[str, Any]] = []
        for h in MAIN_H:
            r2 = incr["regs"].filter((pl.col("y") == f"bhar_mkt_{h}") & ~pl.col("month_fe"))
            tests.append({"test_id": f"H2_is_cluster_H{h}", "family": "secondary",
                          "estimate": r2["beta"][0], "t": r2["t"][0], "p_raw": r2["p"][0],
                          "n": r2["n"][0], "method": "BHAR regression, 2-way clustered"})
            r3 = incr["h3"].filter(pl.col("y") == f"bhar_mkt_{h}")
            tests.append({"test_id": f"H3_c_level_vs_directors_H{h}", "family": "secondary",
                          "estimate": r3["beta"][0], "t": r3["t"][0], "p_raw": r3["p"][0],
                          "n": r3["n"][0], "method": "BHAR regression within M1, 2-way"})
        for k in ("s1_mat_b", "s2_with_identical", "s3_2plus", "price_ge_5"):
            for h in MAIN_H:
                g = ct["regs"].filter((pl.col("set") == k) & (pl.col("horizon") == h)
                                      & (pl.col("model") == ctpr.PRIMARY_MODEL))
                tests.append({"test_id": f"{k}_alpha7f_EW_H{h}",
                              "family": "secondary" if k != "price_ge_5" else "outside",
                              "estimate": g["alpha_annual"][0], "t": g["t_alpha"][0],
                              "p_raw": g["p_alpha"][0], "n": g["n_events"][0],
                              "method": "CTPR EW 7F, NW(5)"})
        prim_rets = by_id["primary"]
        for h in MAIN_H:
            for y in year_tests(prim_rets, h, years):
                tests.append({"test_id": y["test_id"], "family": "outside",
                              "estimate": y["beta"], "t": y["t"], "p_raw": y["p"],
                              "n": y["n"], "method": "BHAR on year dummy, 2-way clustered"})
        fam = sens.family_table(tests)
        # survival bounds
        rows_by_key = {f"{r['accession']}#{r['line']}": (r["shares"], r["price"])
                       for r in inp.rows}
        all_primary = {e["event_id"]: e for e in primary.iter_rows(named=True)}
        avgp = {eid: avg_form4_price(all_primary[eid]["row_keys"], rows_by_key)
                for eid in audit["event_id"].to_list()}
        missing = sb.classify_missing(audit, {k: v["entry_date"] for k, v in
                                              all_primary.items()}, avgp)
        base = primary.filter(pl.col("price_series_admissible")
                              & pl.col("ex_ante_not_fpi").fill_null(False)
                              & pl.col("ex_ante_not_bdc_or_spac").fill_null(False)
                              & pl.col("has_60d_history") & pl.col("price_ge_2"))
        n_addv = int(base["addv_ge_500k"].sum())
        rate = n_addv / base.height
        eff = sb.group_counts(missing, rate)
        bounds = []
        for h in MAIN_H:
            obs = prim_rets.filter(pl.col(f"bhar_mkt_{h}").is_not_null())[f"bhar_mkt_{h}"]
            for b in sb.bounds(obs.to_list(), eff):
                bounds.append({"horizon": h, **b})
        # trials log
        configs = [f"CTPR {k} {w} H={h}" for (k, w, h) in
                   [(k, w, h) for k, w in [("primary", "ew"), ("primary", "addv")]
                    + [(k, "ew") for k in sets_ew if k != "primary"] for h in MAIN_H]]
        is_pilot = tuple(quarters) == QUARTERS
        if not is_pilot:  # keeps the pilot hash unchanged
            configs.append(f"sample {min(quarters)}..{max(quarters)}")
        protocol_hash = hashlib.sha256(PROTOCOL.read_bytes()).hexdigest()
        amend_hash = (hashlib.sha256(AMENDMENT_03D.read_bytes()).hexdigest()
                      if not is_pilot else None)
        if not is_pilot and amend_hash is None:
            raise FileNotFoundError(AMENDMENT_03D)
        cfg_hash = append_trials_log(configs, ct["n_trials"], protocol_hash, trials_log,
                                     sample_label(years))
        attempts = guard["attempts"]
    res = {"rets": rets, "quality": quality, "sets": sets, "by_id": by_id, "ct": ct,
           "incr": incr, "fam": fam, "missing": missing, "eff": eff, "rate": rate,
           "n_addv": n_addv, "n_base": base.height, "bounds": pl.DataFrame(bounds),
           "attempts": attempts, "max_bar": max_bar, "protocol_hash": protocol_hash,
           "cfg_hash": cfg_hash, "audit": audit, "primary_all": primary, "years": years,
           "quarters": tuple(quarters), "is_pilot": is_pilot, "out_dir": out_dir,
           "amend_hash": amend_hash,
           "events_dir": events_dir}
    write_outputs(res, out_dir)
    report_path.write_text(render_report(res), encoding="utf-8")
    meta = {"quarters": list(quarters), "events_dir": str(events_dir),
            "socket_guard_attempts": attempts, "max_price_bar_read": str(max_bar),
            "n_event_returns": rets.height, "trials_config": cfg_hash,
            "n_trials": ct["n_trials"], "protocol_sha256": protocol_hash,
            "amendment_03d_sha256": amend_hash,
            "run_at": datetime.now().astimezone().isoformat()}
    (out_dir / "run.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return res


def write_outputs(res: dict[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    res["rets"].write_parquet(out / "event_returns.parquet")
    res["quality"].write_parquet(out / "price_quality_log.parquet")
    res["ct"]["regs"].write_parquet(out / "ctpr_regressions.parquet")
    res["ct"]["costs"].write_parquet(out / "ctpr_costs.parquet")
    res["ct"]["daily"].write_parquet(out / "ctpr_daily_portfolios.parquet")
    i = res["incr"]
    i["controls_all"].drop("unit_values_usd", "accessions", "row_keys").write_parquet(
        out / "controls_m2.parquet")
    i["pairs1"].write_parquet(out / "matches_1to1.parquet")
    i["pairs3"].write_parquet(out / "matches_1to3.parquet")
    i["balance1"].write_parquet(out / "balance_1to1.parquet")
    i["diff1"].write_parquet(out / "matched_differential_1to1.parquet")
    i["regs"].write_parquet(out / "incremental_regressions.parquet")
    res["fam"].write_parquet(out / "sensitivities_bh.parquet")
    res["missing"].write_parquet(out / "survival_missing_events.parquet")
    res["bounds"].write_parquet(out / "survival_bounds.parquet")
    trunc = res["rets"].filter(pl.any_horizontal(
        [pl.col(f"status_{h}") == "truncated_before_H" for h in rt.HORIZONS]))
    trunc.write_parquet(out / "truncated_events.parquet")


# ----------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------


def _p(x: Any, d: int = 2) -> str:
    return "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:+.{d}f} %"


def _f(x: Any, d: int = 2) -> str:
    return "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


def _pv(x: Any) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:.4f}" if x >= 0.0001 else f"{x:.1e}"


def _sum_row(label: str, s: dict[str, Any]) -> list[Any]:
    if not s.get("n"):
        return [label, 0, "—", "—", "—", "—", "—", "—"]
    return [label, s["n"], _p(s["mean"]), _p(s["median"]), f"{100 * s['win_rate']:.1f} %",
            f"[{_p(s['ci_lo'])}, {_p(s['ci_hi'])}]", _f(s["t"]), _pv(s["p"])]


SUM_HDR = ["Medida", "n", "Media", "Mediana", "Win rate", "IC 95 % (bootstrap emisor)",
           "t (emisor × mes)", "p"]


def render_report(res: dict[str, Any]) -> str:
    rets, ct, incr, fam = res["rets"], res["ct"], res["incr"], res["fam"]
    prim = res["by_id"]["primary"]
    regs = ct["regs"]
    L: list[str] = []
    a = L.append

    def reg_row(name: str, wt: str, h: int, m: str) -> dict[str, Any]:
        g = regs.filter((pl.col("set") == name) & (pl.col("weighting") == wt)
                        & (pl.col("horizon") == h) & (pl.col("model") == m))
        return g.row(0, named=True)

    years, pilot = res["years"], res["is_pilot"]
    label = sample_label(years)
    if pilot:
        a("# T4b — Resultados empíricos del MVP de investigación (piloto in-sample 2019 + 2022)\n")
    else:
        a(f"# T4b — Resultados empíricos in-sample contiguos {label}\n")
    a(f"**Ejecución:** {datetime.now().astimezone():%Y-%m-%d %H:%M %z}, 100 % offline "
      f"(socket guard: **{res['attempts']} intentos de red**).\n")
    if pilot:
        a("**Comando:** `python -m insider_intel.quant.evaluate`.\n")
        a(f"**Especificación:** protocolo `03` + `03a` + `03b` + `03c` (SHA-256 "
          f"`{res['protocol_hash']}`). La Enmienda 03c se escribió antes de calcular cualquier "
          "retorno.\n")
    else:
        qs = res["quarters"]
        a(f"**Comando:** `python -m insider_intel.quant.evaluate --quarters {qs[0]} … {qs[-1]} "
          f"--events-dir {rel_to_project(res['events_dir'])}` "
          f"({len(qs)} trimestres).\n")
        a(f"**Especificación:** protocolo `03` + `03a` + `03b` + `03c` (SHA-256 "
          f"`{res['protocol_hash']}`) + Enmienda 03d "
          f"(`docs/{AMENDMENT_03D.name}`, SHA-256 `{res['amend_hash']}`), escrita y commiteada "
          "antes de calcular cualquier retorno de la muestra ampliada.\n")
    a(f"**Muralla del holdout:** ninguna barra de precios ni factor con fecha ≥ 2023-01-01 se "
      f"leyó (última barra leída: {res['max_bar']}). Ningún evento del holdout.\n")
    if pilot:
        a("**Estatus inferencial:** según §5.1 del protocolo, `2019 + 2022` es una muestra "
          "**piloto** para validar el pipeline. Los p-valores de este informe son diagnósticos, "
          "no confirmatorios. Ningún umbral se ajustó tras ver resultados.\n")
    else:
        a(f"**Estatus inferencial (03d.1):** `{label}` es la serie in-sample contigua que exige "
          "§5.1. La especificación sigue siendo la de 03c (ponderación ADDV en lugar de VW, "
          "emparejamiento sin capitalización), así que estos resultados son la inferencia "
          "in-sample **con la especificación 03c**, no la especificación completa de §5.2. "
          "Ningún umbral se ajustó tras ver resultados; el holdout 2023–2026 no se tocó.\n")
    a(f"**Log de ensayos:** `docs/trials_log.md`, configuración `{res['cfg_hash']}`, "
      f"N = {ct['n_trials']} portafolios brutos.\n")

    # --- verdict
    a("\n## 1. Veredicto ejecutivo\n")
    v = []
    for wt in ("ew", "addv"):
        for h in MAIN_H:
            r = reg_row("primary", wt, h, ctpr.PRIMARY_MODEL)
            v.append((wt, h, r, ct["holm"][(wt, h)]))
    sig = [x for x in v if x[3] < 0.05]
    lines = ", ".join(f"{wt.upper()} H={h}: α = {_p(r['alpha_annual'], 1)} anual, "
                      f"t = {_f(r['t_alpha'])}, p Holm = {_pv(ph)}" for wt, h, r, ph in v)
    a(f"1. **Significancia estadística (H1, CTPR 7 factores).** {lines}. "
      + (f"{len(sig)} de 4 alfas primarios son distintos de cero a FWER 5 % (Holm)."
         if sig else "Ninguno de los 4 alfas primarios es distinto de cero a FWER 5 % (Holm)."))
    d20 = incr["diff1"].filter(pl.col("horizon") == 20).row(0, named=True)
    d60 = incr["diff1"].filter(pl.col("horizon") == 60).row(0, named=True)
    h2 = fam.filter(pl.col("test_id").str.starts_with("H2")).sort("test_id")
    a(f"2. **Información incremental (H2, $M_1$ vs. $M_2$).** Diferencial emparejado 1:1 "
      f"(cluster − control individual) en BHAR: H=20 {_p(d20.get('mean_diff'))} "
      f"(n = {d20['n_pairs']}, p dos vías = {_pv(d20.get('p_twoway'))}); H=60 "
      f"{_p(d60.get('mean_diff'))} (n = {d60['n_pairs']}, p = {_pv(d60.get('p_twoway'))}). "
      "Regresión con controles: "
      + "; ".join(f"{r['test_id'].split('_')[-1]} β = {_p(r['estimate'])}, "
                  f"p = {_pv(r['p_raw'])}, q BH = {_pv(r['q_bh_secondary'])}"
                  for r in h2.iter_rows(named=True)) + ".")
    cst = ct["costs"].filter((pl.col("set") == "primary") & (pl.col("weighting") == "ew"))
    parts = []
    for h in MAIN_H:
        g = cst.filter(pl.col("horizon") == h).sort("cost_bps")
        parts.append(f"H={h}: Sharpe anual " + " / ".join(
            f"{_f(x)}" for x in g["sharpe_annual"].to_list()) + " (0/20/50/100 bps), DSR bruto "
            f"{_f(g['dsr_dsr'][0])}")
    bd = res["bounds"]
    b60 = {r["scenario"]: r["mean_bhar"] for r in bd.filter(pl.col("horizon") == 60)
           .iter_rows(named=True)}
    b20 = {r["scenario"]: r["mean_bhar"] for r in bd.filter(pl.col("horizon") == 20)
           .iter_rows(named=True)}
    a(f"3. **Supervivencia tras costos y sesgo de supervivencia.** EW: {'; '.join(parts)}. "
      f"BHAR medio observado H=20 {_p(b20['s0_observed_only'])} → escenario 3 (cota extrema) "
      f"{_p(b20['s3_extreme_lower'])}; H=60 {_p(b60['s0_observed_only'])} → "
      f"{_p(b60['s3_extreme_lower'])}.")
    if pilot:
        a("\nLectura: estos números describen una muestra piloto de dos años no contiguos; "
          "ninguno habilita una conclusión de inversión. El detalle está en las secciones 3–8.\n")
    else:
        a(f"\nLectura: resultados in-sample {label}; el holdout sigue cerrado, así que ninguno "
          "habilita por sí solo una conclusión de inversión. El detalle está en las secciones "
          "3–8.\n")

    # --- sample
    a("\n## 2. Muestra, censura y calidad de precios\n")
    rows = []
    for k, label in [("primary", "Primarios invertibles"), ("s1_mat_b", "S1 Mat. B"),
                     ("s2_with_identical", "S2 con precio idéntico"), ("s3_2plus", "S3 ≥ 2"),
                     ("controls", "Controles individuales invertibles")]:
        d = (rets.filter(pl.col("scenario") == "individual_control") if k == "controls"
             else res["by_id"][k])
        st = Counter(d["return_status"].to_list())
        row = [label, d.height, st.get("ok", 0), d.height - st.get("ok", 0)]
        for h in rt.HORIZONS:
            c = Counter(d[f"status_{h}"].to_list())
            row.append(f"{c.get('ok', 0)} / {c.get('censored_holdout', 0)} / "
                       f"{c.get('truncated_before_H', 0)}")
        rows.append(row)
    a(md_table(["Conjunto", "Eventos", "Con barra de entrada", "Sin entrada válida",
                "H=1 ok / cens. / trunc.", "H=5", "H=20", "H=60"], rows))
    nz = Counter(x for x in rets["return_status"].to_list() if x != "ok")
    a(f"\n- Motivos sin entrada válida: {dict(nz) or 'ninguno'}.")
    a("- **cens.** = salida en 2023 (muralla del holdout, 03c.2); **trunc.** = la serie termina "
      "antes de la salida (posible deslistado intra-ventana; lista en §8).")
    q = res["quality"]
    qc = Counter(q["issue"].to_list())
    a(f"- Log de calidad de precios (barras < 2023, emisores cargados): {q.height} anomalías "
      f"en {q['issuer_cik'].n_unique()} emisores — {dict(qc) or 'ninguna'}. Las barras con "
      "cierre o `Adj Close` no positivos se descartan; una apertura no positiva sólo invalida "
      "esa apertura.")
    bad = (rets.filter(pl.col("return_status") != "ok")
           .group_by("issuer_name", "ticker", "return_status").len().sort("issuer_name"))
    a("- Emisores sin retorno calculable: " + "; ".join(
        f"{r['issuer_name']} ({r['ticker']}): {r['return_status']}, {r['len']} eventos"
        for r in bad.iter_rows(named=True)) + ". `no_entry_date_or_holdout` = evento de "
      "diciembre de 2022 cuya entrada cae en 2023 (muralla del holdout).")
    stale = prim.filter(pl.col("stale_prev_close").fill_null(False)).height
    a(f"- Primarios con cierre previo a la entrada que no es la sesión inmediatamente anterior "
      f"(sin barra ese día): {stale}.\n")

    # --- decomposition
    a("\n## 3. Descomposición en tres tramos (eventos primarios invertibles)\n")
    a("Tramo 1 = `adj_close(entry−1) / adj_close(first_tx) − 1`; tramo 2 = "
      "`adj_open(entry) / adj_close(entry−1) − 1`; tramo 3 = `adj_close(salida_H) / "
      "adj_open(entry) − 1`. BHAR = tramo 3 − retorno compuesto de `mkt_rf + rf` en las mismas "
      "sesiones. Sólo el tramo 3 / BHAR es capturable.\n")
    rows = [_sum_row("Tramo 1 · pre-filing", col_summary(prim, "ret_pre_filing")),
            _sum_row("Tramo 2 · salto de apertura", col_summary(prim, "ret_open_gap"))]
    for h in rt.HORIZONS:
        rows.append(_sum_row(f"Tramo 3 · deriva H={h}", col_summary(prim, f"ret_exec_{h}")))
    for h in rt.HORIZONS:
        rows.append(_sum_row(f"Mercado H={h}", col_summary(prim, f"mkt_ret_{h}")))
    for h in rt.HORIZONS:
        rows.append(_sum_row(f"**BHAR mercado H={h}**", col_summary(prim, f"bhar_mkt_{h}")))
    a(md_table(SUM_HDR, rows))
    chk = prim.filter(pl.col("ret_pre_filing").is_not_null() & pl.col("ret_exec_20")
                      .is_not_null())
    a(f"\nIdentidad multiplicativa verificada por evento (tests) y en datos: {chk.height} "
      "primarios con los tres tramos a H=20.")
    a("\nPor año (BHAR, eventos primarios):\n")
    rows = []
    for yk in (f"year_{y}" for y in years):
        d = res["by_id"][yk]
        for h in MAIN_H:
            rows.append(_sum_row(f"{yk[-4:]} BHAR H={h}", col_summary(d, f"bhar_mkt_{h}")))
    a(md_table(SUM_HDR, rows))

    # --- CTPR
    a("\n## 4. CTPR diaria (eventos primarios invertibles)\n")
    a("Exceso diario del portafolio sobre RF. Newey-West HAC con `maxlags = 5` (la regla "
      "$\\lfloor 4(T/100)^{2/9} \\rfloor$ da el valor de la columna *NW regla*). "
      "**ADDV** = ponderado por ADDV 60 d con tope 10 % (no hay *value-weighted*: todavía no "
      "se ingirió *shares outstanding*)."
      + (" La CTPR mensual definitiva requiere una muestra contigua multi-año (§5.1).\n"
         if pilot else "\n"))
    rows = []
    for wt in ("ew", "addv"):
        for h in MAIN_H:
            for m in ctpr.MODELS:
                r = reg_row("primary", wt, h, m)
                rows.append([wt.upper(), h, m, r["n_days"], f"{1e4 * r['alpha_daily']:.2f}",
                             _p(r["alpha_annual"], 1), _f(r["t_alpha"]), _pv(r["p_alpha"]),
                             _f(r["r2"]), _f(r["beta_mkt_rf"]), _f(r.get("beta_smb")),
                             _f(r.get("beta_hml")), _f(r.get("beta_mom")),
                             _f(r.get("beta_st_rev")), r["nw_rule_lags"]])
    a(md_table(["Pesos", "H", "Modelo", "Días", "α diario (bps)", "α anual (×252)", "t", "p",
                "R²", "β Mkt", "β SMB", "β HML", "β Mom", "β ST_Rev", "NW regla"], rows))
    a("\nFamilia primaria (α de 7 factores, Holm-Bonferroni, FWER 5 %):\n")
    rows = []
    for wt in ("ew", "addv"):
        for h in MAIN_H:
            r = reg_row("primary", wt, h, ctpr.PRIMARY_MODEL)
            rows.append([wt.upper(), h, _p(r["alpha_annual"], 1), _f(r["t_alpha"]),
                         _pv(r["p_alpha"]), _pv(ct["holm"][(wt, h)])])
    a(md_table(["Pesos", "H", "α anual", "t", "p crudo", "p Holm"], rows))
    a("\nActividad del portafolio:\n")
    rows = []
    for wt in ("ew", "addv"):
        for h in MAIN_H:
            r = reg_row("primary", wt, h, "capm")
            rows.append([wt.upper(), h, r["n_events"], r["days_ge1"], r["days_ge5"],
                         _f(r["mean_positions"], 1)])
    a(md_table(["Pesos", "H", "Eventos con posición", "Días con ≥ 1 posición",
                "Días con ≥ 5", "Posiciones promedio"], rows))
    a("\nCostos *round-trip* (mitad al entrar, mitad al salir de cada posición; sin costos de "
      "rebalanceo). Retorno anual = media diaria × 252; DSR con N = "
      f"{ct['n_trials']} y V[SR] = {ct['sr_var']:.2e} entre portafolios brutos.\n")
    rows = []
    for r in ct["costs"].filter(pl.col("set") == "primary").sort(
            "weighting", "horizon", "cost_bps", descending=[True, False, False]).iter_rows(
            named=True):
        rows.append([r["weighting"].upper(), r["horizon"], int(r["cost_bps"]),
                     _p(r["ann_ret_arith"], 1), _p(r["cum_ret"], 1), _f(r["sharpe_annual"]),
                     _p(r["alpha_annual_7f"], 1), _f(r["t_alpha_7f"]), _f(r.get("dsr_dsr"))])
    a(md_table(["Pesos", "H", "Costo (bps)", "Retorno anual", "Retorno acumulado (días "
                "activos)", "Sharpe anual", "α 7F anual neto", "t α", "DSR"], rows))

    # --- incremental
    a("\n## 5. Información incremental: $M_1$ (clusters) vs. $M_2$ (compras individuales)\n")
    a(f"- Controles `individual_control` invertibles: {incr['n_controls_investable']}. "
      f"Excluidos por ventana con ≥ 2 unidades económicas a ±30 sesiones: "
      f"{incr['n_controls_contaminated']}. **$M_2$ limpio: {incr['n_controls_clean']}.**")
    a(f"- Emisores con alguna ventana de 7 días con ≥ 2 unidades (filas elegibles, estado "
      f"final post-4/A): {incr['n_issuers_with_multi_unit_windows']}.")
    a(f"- Emparejamiento óptimo sin reemplazo dentro del trimestre de `entry_date`, caliper "
      f"0,25 DE por variable: **1:1 → {incr['matched1']} de {incr['n_treated']}** clusters "
      f"emparejados; 1:3 → {incr['matched3_full']} con 3 controles y {incr['matched3_any']} "
      "con al menos 1.\n")
    a("Balance de covariables (diferencia de medias estandarizada; |SMD| < 0,1 se considera "
      "balanceado):\n")
    rows = [[r["variable"], _f(r["mean_cluster_all"], 3), _f(r["mean_control_all"], 3),
             _f(r["smd_before"], 3), _f(r["mean_cluster_matched"], 3),
             _f(r["mean_control_matched"], 3), _f(r["smd_after"], 3)]
            for r in incr["balance1"].iter_rows(named=True)]
    a(md_table(["Variable", "Media clusters (todos)", "Media $M_2$ (todos)", "SMD antes",
                "Media clusters (emparejados)", "Media controles (emparejados)",
                "SMD después (1:1)"], rows))
    a("\nDiferencial emparejado de BHAR (cluster − media de sus controles):\n")
    rows = []
    for lab, df in (("1:1", incr["diff1"]), ("1:3", incr["diff3"])):
        for r in df.iter_rows(named=True):
            rows.append([lab, r["horizon"], r["n_pairs"], _p(r.get("mean_cluster")),
                         _p(r.get("mean_matched_control")), _p(r.get("mean_diff")),
                         _p(r.get("median_diff")), _f(r.get("t_twoway")),
                         _pv(r.get("p_twoway")), _pv(r.get("p_wilcoxon")),
                         _pv(r.get("p_sign_flip"))])
    a(md_table(["Matching", "H", "Pares", "BHAR cluster", "BHAR control", "Diferencia media",
                "Diferencia mediana", "t (dos vías)", "p", "p Wilcoxon",
                "p permutación"], rows))
    yd = inc.year_dummies(years)
    a("\nRegresión de sección cruzada sobre clusters + $M_2$ limpio "
      "(`bhar_mkt_H ~ is_cluster + log(total_usd) + log(addv_60d) + prior_ret_20d + "
      f"prior_ret_60d + vol_60d + {' + '.join(yd)}`), errores agrupados emisor × año-mes:\n")
    rows = [[r["y"], "efectos fijos de mes" if r["month_fe"] else
             ("dummy de año" if len(yd) == 1 else "dummies de año"), r["n"],
             r["n_issuers"], r["n_months"], _p(r["beta"]), _p(r["se_twoway"]),
             _p(r["se_naive"]), _f(r["t"]), _pv(r["p"])]
            for r in incr["regs"].iter_rows(named=True)]
    a(md_table(["Variable dependiente", "Especificación", "n", "Emisores", "Meses",
                "β is_cluster", "EE dos vías", "EE MCO ingenuo", "t", "p"], rows))

    # --- sensitivities
    a("\n## 6. Sensibilidades pre-registradas y multiple testing\n")
    a("Familia secundaria (§5.3, 10 tests) con Benjamini-Hochberg. Precio ≥ US$ 5 y "
      "estabilidad por año quedan **fuera de la familia** (03c.5): se muestran con p crudo y un "
      "q de familia extendida sólo informativo.\n")
    rows = [[r["test_id"], r["family"], r["method"], r["n"],
             _p(r["estimate"]), _f(r["t"]), _pv(r["p_raw"]), _pv(r["q_bh_secondary"]),
             _pv(r["q_bh_extended_info"])] for r in fam.iter_rows(named=True)]
    a(md_table(["Test", "Familia", "Método", "n", "Estimación", "t", "p crudo",
                "q BH (familia)", "q BH extendida"], rows))
    a("\nEstimación: β de la regresión (H2, H3, año) o α anual de 7 factores (CTPR).\n")
    a("\nBHAR descriptivo y α CTPR EW (7 factores) por conjunto:\n")
    rows = []
    for k, label in [("primary", "Primario"), ("h3_c_level", "≥ 1 C-level"),
                     ("h3_directors_only", "Sólo directores"), ("price_ge_5", "Precio ≥ US$ 5"),
                     ("s1_mat_b", "S1 Mat. B"), ("s2_with_identical", "S2 con idéntico"),
                     ("s3_2plus", "S3 ≥ 2 unidades"),
                     *((f"year_{y}", str(y)) for y in years)]:
        d = res["by_id"].get(k, rets.filter(pl.col("event_id").is_in(
            res["sets"][k]["event_id"].to_list())))
        row = [label, res["sets"][k].height]
        for h in MAIN_H:
            s = col_summary(d, f"bhar_mkt_{h}")
            row += [_p(s.get("mean")), _f(s.get("t"))]
            g = regs.filter((pl.col("set") == k) & (pl.col("weighting") == "ew")
                            & (pl.col("horizon") == h) & (pl.col("model") == ctpr.PRIMARY_MODEL))
            row += [_p(g["alpha_annual"][0], 1), _f(g["t_alpha"][0])] if g.height else ["—", "—"]
        rows.append(row)
    a(md_table(["Conjunto", "Eventos", "BHAR H=20", "t", "α 7F EW H=20", "t α",
                "BHAR H=60", "t", "α 7F EW H=60", "t α"], rows))

    # --- survival
    a("\n## 7. Cotas de sesgo de supervivencia (Shumway refinado)\n")
    m = res["missing"]
    a(f"Eventos primarios sin precio ejecutable: **{m.height}**. Con precio promedio "
      f"declarado en el Form 4 ≥ US$ 2: **{int(m['price_ge_2'].sum())}**. Tasa empírica de "
      f"aprobación de ADDV entre admisibles con precio ≥ US$ 2: {res['n_addv']} / "
      f"{res['n_base']} = {res['rate']:.3f}.\n")
    rows = []
    for g in sb.GROUPS:
        sub = m.filter(pl.col("timing_group") == g)
        rows.append([g, sub.height, int(sub["price_ge_2"].sum()), _f(res["eff"][g], 1)])
    a(md_table(["Grupo (distancia entrada → `terminal_event_date`)", "Eventos",
                "Precio Form 4 ≥ US$ 2", "Invertibles estimados"], rows))
    a("\n`near` = salida ≤ 180 días después de `entry_date`; `late` = > 180 días (fuera de la "
      "ventana de 60 sesiones); `unknown_timing` = sin fecha terminal o anterior a la entrada. "
      "M&A = formularios de fusión/OPA en [−180, +60] días de la salida; no-M&A = salida sin "
      "esos formularios (no es quiebra confirmada).\n")
    late = m.filter(pl.col("timing_group").str.starts_with("late")).height
    near_nm = m.filter(pl.col("timing_group") == "near_non_ma").height
    a(f"**Lectura de la tabla:** {late} de {m.height} eventos faltantes salen del mercado más "
      "de 180 días después de la entrada. Durante su ventana de 60 sesiones cotizaban "
      "normalmente: faltan porque `yfinance` sólo cubre tickers vigentes, no por un "
      "deslistado dentro de la ventana. Imputarles −30 % (S2, S3) es por eso una cota de "
      "estrés, no una estimación del retorno de deslistado."
      + (" Como no hay eventos cercanos sin M&A, S3 coincide con S2.\n" if near_nm == 0
         else "\n"))
    rows = []
    for r in res["bounds"].iter_rows(named=True):
        rows.append([r["horizon"], r["scenario"], r["n_observed"],
                     _f(r["n_imputed_effective"], 1), _p(r["mean_bhar"]),
                     _p(r["shift_vs_observed"])])
    a(md_table(["H", "Escenario", "Observados", "Imputados (efectivos)", "BHAR medio",
                "Cambio vs. observados"], rows))
    a("\nImputaciones: S1 cercanos sin M&A −30 %, M&A 0 %, tardíos −5 % (S1b: tardíos 0 %); "
      "S2 todo no-M&A −30 %, M&A 0 %; S3 cercanos sin M&A −100 %, tardíos no-M&A −30 %, "
      "M&A 0 %. `unknown_timing` sigue a los tardíos.\n")

    # --- truncated
    a("\n## 8. Eventos con serie truncada antes de H (posible deslistado intra-ventana)\n")
    tr = rets.filter(pl.any_horizontal([pl.col(f"status_{h}") == "truncated_before_H"
                                        for h in MAIN_H]))
    if tr.height == 0:
        a("Ninguno.\n")
    else:
        rows = [[r["scenario"], r["issuer_name"], r["ticker"], r["entry_date"],
                 r["status_20"], r["status_60"], _p(r["partial_ret_60"] if r["status_60"]
                                                    == "truncated_before_H" else None)]
                for r in tr.sort("scenario", "entry_date").iter_rows(named=True)]
        a(f"{tr.height} eventos (todos los conjuntos). Su retorno parcial hasta la última barra "
          "no entra en el BHAR del horizonte.\n")
        a(md_table(["Conjunto", "Emisor", "Ticker", "Entrada", "Estado H=20", "Estado H=60",
                    "Retorno parcial a la última barra (H=60)"], rows))

    if pilot:
        _pilot_backfill_section(a, prim, reg_row)
    sec = 10 if pilot else 9
    a(f"\n## {sec}. Archivos\n")
    a("- Código: `src/insider_intel/quant/{returns,ctpr,incremental,sensitivities,"
      "survival_bounds,inference,evaluate}.py`.")
    a("- Tests: `tests/test_quant_t4b.py`.")
    a(f"- Tablas: `{rel_to_project(res['out_dir'])}/` (`event_returns`, `price_quality_log`, "
      "`ctpr_regressions`, `ctpr_costs`, `ctpr_daily_portfolios`, `controls_m2`, "
      "`matches_1to1`, `matches_1to3`, `balance_1to1`, `matched_differential_1to1`, "
      "`incremental_regressions`, `sensitivities_bh`, `survival_missing_events`, "
      "`survival_bounds`, `truncated_events` `.parquet`, y `run.json`).")
    return "\n".join(L) + "\n"


def _pilot_backfill_section(a: Any, prim: pl.DataFrame, reg_row: Any) -> None:
    a("\n## 9. ¿Justifica esto ampliar el backfill in-sample a 2016–2022?\n")
    s60 = col_summary(prim, "bhar_mkt_60")
    s20 = col_summary(prim, "bhar_mkt_20")
    r_ew20 = reg_row("primary", "ew", 20, ctpr.PRIMARY_MODEL)
    se_a = abs(r_ew20["alpha_annual"] / r_ew20["t_alpha"]) if r_ew20["t_alpha"] else float("nan")
    a("Diagnóstico de potencia con los errores estándar observados (efecto mínimo detectable "
      "al 5 % bilateral con 80 % de potencia ≈ 2,8 × EE; con 7 años en lugar de 2 el EE se "
      "reduce aproximadamente en $\\sqrt{3{,}5} \\approx 1{,}87$):\n")
    rows = []
    for lab, s in (("BHAR H=20 (evento)", s20), ("BHAR H=60 (evento)", s60)):
        se = abs(s["mean"] / s["t"]) if s.get("t") else float("nan")
        rows.append([lab, _p(s["mean"]), _p(se), _p(2.8 * se), _p(2.8 * se / math.sqrt(3.5))])
    rows.append(["α 7F EW H=20 (anual)", _p(r_ew20["alpha_annual"], 1), _p(se_a, 1),
                 _p(2.8 * se_a, 1), _p(2.8 * se_a / math.sqrt(3.5), 1)])
    a(md_table(["Estadístico", "Estimación", "EE", "MDE actual", "MDE proyectado 2016–2022"],
               rows))
    a("\nPuntos factuales para la decisión:\n")
    a("- El protocolo (§5.1) ya exige una serie contigua multi-año para la inferencia CTPR; "
      "este piloto no la reemplaza.")
    a("- Dos años no contiguos dan una serie diaria corta y una sola realización de cada "
      "régimen de mercado (2019 alcista y el primer trimestre de 2020 dentro de las salidas de "
      "H=60; 2022 bajista). La estabilidad por año (§6) es la única evidencia de "
      "heterogeneidad temporal disponible.")
    a("- La ampliación no requiere tocar el holdout ni cambiar reglas: reusa el parser `v3` "
      "congelado, el motor T4a y esta evaluación T4b tal cual.")
    a("- Antes de tocar 2023–2026 deberían cerrarse: (i) la serie in-sample contigua, "
      "(ii) la capitalización point-in-time (VW y matching completo de §5.2) y (iii) la "
      "revisión de este piloto. Ninguno de estos pasos usa datos del holdout.\n")


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m insider_intel.quant.evaluate",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("--quarters", nargs="+", default=list(QUARTERS), metavar="YYYYqN",
                   help="sample quarters (default: the 2019 + 2022 pilot)")
    p.add_argument("--events-dir", type=Path, default=QUANT_DIR,
                   help="T4a output folder with events_*.parquet")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="results folder (default: <events-dir>/results)")
    p.add_argument("--report", type=Path, default=None,
                   help="report path (default depends on the sample)")
    p.add_argument("--trials-log", type=Path, default=TRIALS_LOG)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        quarters = sorted(set(args.quarters))
        sample_years(quarters)
        out_dir = args.out_dir or args.events_dir / "results"
        report = args.report or default_report(quarters)
        if tuple(quarters) != QUARTERS and args.events_dir.resolve() == QUANT_DIR.resolve():
            raise ValueError("a non-pilot sample needs its own --events-dir "
                             "(the pilot events in data/processed/quant stay frozen)")
        res = run(out_dir, report, args.trials_log, quarters, args.events_dir)
    except (NetworkAttempted, FileNotFoundError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    log.info("T4b done: %d event returns, socket guard attempts = %d", res["rets"].height,
             res["attempts"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
