"""T7 — static export (parity with the FastAPI contracts) and opt-in primary-cluster alerts.

100 % offline: every test runs under the socket guard. The serving tables come from the same
offline T5 sync fixture (real EDGAR excerpts + a fake transport) used by ``test_live_t5.py``;
alert deliveries go through ``httpx.MockTransport``.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import re
import struct
import warnings
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from insider_intel.api import app as app_module
from insider_intel.api.app import DEFAULT_WEB_DIR, create_app
from insider_intel.edgar.client import PROJECT_ROOT
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.live import alerts, export_static
from insider_intel.live import sync as live_sync
from test_live_t5 import A, D, synced  # noqa: F401  (module-scoped offline sync fixture)

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 2, 18, 0, tzinfo=UTC)
TOKEN = "123456:SECRET-test-token"


@pytest.fixture(autouse=True)
def offline() -> Iterator[None]:
    with no_network_guard() as guard:
        yield
    assert guard["attempts"] == 0


# ----------------------------------------------------------------------------
# Static export
# ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def exported(synced: dict[str, Any], tmp_path_factory: pytest.TempPathFactory  # noqa: F811
             ) -> dict[str, Any]:
    out = tmp_path_factory.mktemp("t7") / "dist"
    with no_network_guard() as guard:
        report = export_static.export(synced["serving"], DEFAULT_WEB_DIR, out, now=NOW)
    assert guard["attempts"] == 0
    # FastAPI's TestClient runs in-process (no network), but its event loop opens a loopback
    # socketpair on Windows: collect the API answers here, outside the per-test socket guard.
    api = TestClient(create_app(synced["serving"]))
    answers = {
        "funnel": api.get("/api/stats/funnel").json(), "health": api.get("/health").json(),
        "clusters": api.get("/api/radar/clusters", params={"limit": 500}).json(),
        "singles": api.get("/api/radar/singles", params={"min_usd": 0, "limit": 500}).json(),
        "companies": {p.stem: api.get(f"/api/companies/{p.stem}").json()
                      for p in (out / "data" / "companies").glob("*.json")},
        "insiders": {p.stem: api.get(f"/api/insiders/{p.stem}").json()
                     for p in (out / "data" / "insiders").glob("*.json")},
        "research": api.get("/api/research"),
        # The study endpoint needs no sync at all (CI has no data/processed/ nor data/live/).
        "research_no_sync": TestClient(create_app(out.parent / "no-serving-dir")).get(
            "/api/research"),
    }
    return {"out": out, "report": report, "api": answers}


def _load(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def test_export_writes_every_file(exported: dict[str, Any], synced: dict[str, Any]  # noqa: F811
                                  ) -> None:
    out, rep = exported["out"], exported["report"]
    for name in ("health", "funnel", "clusters", "singles", "manifest", "research"):
        assert (out / "data" / f"{name}.json").is_file()
    issuers = set(pl.read_parquet(synced["serving"] / "issuers.parquet")["issuer_cik"])
    owners = set(pl.read_parquet(synced["serving"] / "insiders.parquet")["owner_cik"])
    assert {p.stem for p in (out / "data" / "companies").glob("*.json")} == issuers
    assert {p.stem for p in (out / "data" / "insiders").glob("*.json")} == owners
    assert (rep.n_companies, rep.n_insiders) == (len(issuers), len(owners))
    files = [p for p in out.rglob("*") if p.is_file()]
    assert rep.n_files == len(files) and rep.total_bytes == sum(p.stat().st_size for p in files)
    m = _load(out / "data" / "manifest.json")
    assert m["mode"] == "static" and m["issuer_ciks"] == sorted(issuers)
    assert m["owner_ciks"] == sorted(owners) and m["stale_after_hours"] == 48
    assert m["datasets"]["research"] == {
        "file": "research.json", "schema_version": 1,
        "source_report": "docs/t4b_empirical_results_2016_2022.md"}
    assert rep.research_bytes == (out / "data" / "research.json").stat().st_size > 10_000
    assert not (out.parent / "dist.tmp-export").exists()


def test_export_payloads_match_fastapi(exported: dict[str, Any]) -> None:
    out, api = exported["out"], exported["api"]
    data = out / "data"
    assert _load(data / "funnel.json") == api["funnel"]
    h_static, h_api = _load(data / "health.json"), api["health"]
    volatile = {"age_hours", "status"}  # recomputed in the browser from last_sync_utc
    assert {k: v for k, v in h_static.items() if k not in volatile} == {
        k: v for k, v in h_api.items() if k not in volatile}
    assert set(h_static) == set(h_api)

    cl, api_cl = _load(data / "clusters.json"), api["clusters"]
    assert cl["tiers"] == api_cl["tiers"] and cl["total"] == api_cl["total"] >= 3
    assert cl["items"] == api_cl["items"]
    sg, api_sg = _load(data / "singles.json"), api["singles"]
    assert sg["total"] == api_sg["total"] >= 1 and sg["items"] == api_sg["items"]

    assert set(api["companies"]) and set(api["insiders"])
    for cik, payload in api["companies"].items():
        assert _load(data / "companies" / f"{cik}.json") == payload, cik
    for cik, payload in api["insiders"].items():
        assert _load(data / "insiders" / f"{cik}.json") == payload, cik


def test_export_index_static_marker_assets_and_vercel(exported: dict[str, Any]) -> None:
    out = exported["out"]
    html = (out / "index.html").read_text(encoding="utf-8")
    assert export_static.STATIC_MODE_META in html
    assert '<script type="module" src="static/app.js">' in html
    assert 'href="static/styles.css"' in html and '"/static/' not in html
    # every ES module the SPA imports ships next to app.js (charts.js, tradingview.js, shumway.js)
    imported = set(re.findall(r'^import [^;]+ from "\./([\w-]+\.js)";', (
        DEFAULT_WEB_DIR / "app.js").read_text(encoding="utf-8"), flags=re.M))
    assert {"charts.js", "tradingview.js", "shumway.js"} <= imported
    for name in ("app.js", "styles.css", *sorted(imported)):
        assert (out / "static" / name).read_bytes() == (DEFAULT_WEB_DIR / name).read_bytes()
    src = (DEFAULT_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "insider-data-mode" not in src and 'src="/static/app.js"' in src  # FastAPI shell
    js = (out / "static" / "app.js").read_text(encoding="utf-8")
    assert 'insider-data-mode"]' in js and "data/${name}" in js  # dual source in the SPA

    v = _load(out / "vercel.json")
    headers = {r["source"]: {h["key"]: h["value"] for h in r["headers"]} for r in v["headers"]}
    assert headers["/(.*)"]["X-Content-Type-Options"] == "nosniff"
    assert headers["/(.*)"]["Referrer-Policy"] == "no-referrer"
    assert headers["/(.*)"]["X-Frame-Options"] == "DENY"  # the TradingView iframe is ours to embed
    # No CSP is configured (the opt-in TradingView embed needs no header change); if one is
    # added it must allow exactly the official widget hosts.
    for h in headers.values():
        assert "Content-Security-Policy" not in h
    for src_ in ("/", "/index.html", "/data/(.*)"):
        assert headers[src_]["Cache-Control"] == "no-cache, must-revalidate"
    assert "max-age=300" in headers["/static/(.*)"]["Cache-Control"]


OG_IMAGE = "https://insider-intelligence-gules.vercel.app/static/og-card.png"


def test_export_ships_the_open_graph_card(exported: dict[str, Any]) -> None:
    """web/og-card.png -> dist/static/og-card.png (1200x630 PNG), referenced by absolute URL."""
    out = exported["out"]
    png = (out / "static" / "og-card.png").read_bytes()
    assert png == (DEFAULT_WEB_DIR / "og-card.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR"
    assert struct.unpack(">II", png[16:24]) == (1200, 630)
    html = (out / "index.html").read_text(encoding="utf-8")
    metas = dict(re.findall(r'<meta (?:property|name)="((?:og|twitter):[\w:]+)" content="([^"]*)"',
                            html))
    for key in ("og:title", "og:description", "og:type", "og:url", "og:image", "twitter:card"):
        assert metas.get(key), key
    assert metas["og:image"] == metas["twitter:image"] == OG_IMAGE  # absolute: never rewritten
    assert metas["og:url"] == "https://insider-intelligence-gules.vercel.app/"
    assert metas["og:type"] == "website" and metas["twitter:card"] == "summary_large_image"
    assert (metas["og:image:width"], metas["og:image:height"]) == ("1200", "630")
    blurb = (metas["og:description"] + metas["twitter:description"]).lower()
    assert "sin scores ni promesas de rendimiento" in blurb
    assert not re.search(r"alfa|alpha|garantiza|ganancia", blurb)  # no performance promise


def test_export_is_deterministic_and_safe(synced: dict[str, Any], tmp_path: Path  # noqa: F811
                                          ) -> None:
    out = tmp_path / "dist"
    export_static.export(synced["serving"], DEFAULT_WEB_DIR, out, now=NOW)
    first = {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    (out / "data" / "stale.json").write_text("{}", encoding="utf-8")  # leftover of an old run
    export_static.export(synced["serving"], DEFAULT_WEB_DIR, out, now=NOW)
    second = {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert first == second

    foreign = tmp_path / "not_ours"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("user file", encoding="utf-8")
    with pytest.raises(export_static.ExportError, match="not empty"):
        export_static.export(synced["serving"], DEFAULT_WEB_DIR, foreign)
    assert (foreign / "keep.txt").is_file()
    with pytest.raises(export_static.ExportError, match="overlaps"):
        export_static.export(synced["serving"], DEFAULT_WEB_DIR, synced["serving"].parent)
    with pytest.raises(export_static.ExportError, match="no sync data"):
        export_static.export(tmp_path / "empty", DEFAULT_WEB_DIR, tmp_path / "d2")
    bad_web = tmp_path / "web"
    bad_web.mkdir()
    (bad_web / "index.html").write_text("<html></html>", encoding="utf-8")
    with pytest.raises(export_static.ExportError, match="expected snippets"):
        export_static.export(synced["serving"], bad_web, tmp_path / "d3")


def test_export_keeps_vercel_link_and_replaces_the_rest(synced: dict[str, Any],  # noqa: F811
                                                       tmp_path: Path) -> None:
    out = tmp_path / "dist"
    (out / ".vercel").mkdir(parents=True)  # what `vercel link --cwd dist` leaves behind
    (out / ".vercel" / "project.json").write_text('{"projectId":"prj_x","orgId":"team_y"}',
                                                  encoding="utf-8")
    (out / ".env.local").write_text("VERCEL_OIDC_TOKEN=abc", encoding="utf-8")
    (out / ".gitignore").write_text(".vercel", encoding="utf-8")
    rep = export_static.export(synced["serving"], DEFAULT_WEB_DIR, out, now=NOW)
    assert (out / ".vercel" / "project.json").is_file()  # link kept
    assert not (out / ".env.local").exists() and not (out / ".gitignore").exists()
    assert (out / "index.html").is_file() and (out / export_static.EXPORT_MARKER).is_file()
    assert rep.n_files == len([p for p in out.rglob("*")
                               if p.is_file() and ".vercel" not in p.parts])
    rep2 = export_static.export(synced["serving"], DEFAULT_WEB_DIR, out, now=NOW)
    assert rep2.n_files == rep.n_files and (out / ".vercel" / "project.json").is_file()
    assert not (tmp_path / "dist.tmp-export").exists()


def test_export_cli_reports_files_and_size(synced: dict[str, Any], tmp_path: Path,  # noqa: F811
                                           capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "dist"
    rc = export_static.main(["--serving-dir", str(synced["serving"]),
                             "--web-dir", str(DEFAULT_WEB_DIR), "--out-dir", str(out)])
    msg = capsys.readouterr().out
    assert rc == 0 and "files" in msg and " MB " in msg
    assert export_static.main(["--serving-dir", str(tmp_path / "none"),
                               "--out-dir", str(tmp_path / "x")]) == 2


# ----------------------------------------------------------------------------
# Study 2016-2022 (GET /api/research == dist/data/research.json)
# ----------------------------------------------------------------------------

REPORT = PROJECT_ROOT / "docs" / "t4b_empirical_results_2016_2022.md"
TRIALS = PROJECT_ROOT / "docs" / "trials_log.md"


def _report_tables() -> dict[str, list[list[list[str]]]]:
    """Body rows of every Markdown table of the report, keyed by section number ("3", "4"...)."""
    out: dict[str, list[list[list[str]]]] = {}
    sec, in_table = None, False
    for line in REPORT.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            sec, in_table = line[3:].split(".")[0], False
            out[sec] = []
            continue
        if sec is None or not line.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue  # separator row
        if not in_table:  # header row
            out[sec].append([])
            in_table = True
            continue
        out[sec][-1].append(cells)
    return out


def _p(s: str | None) -> str:  # JSON literal -> report cell ("+1.10" -> "+1.10 %")
    return "—" if s is None else f"{s} %"


def _c(n: int) -> str:
    return f"{n:,}"


def _d(s: str | None) -> str:
    return "—" if s is None else s


def _stat(r: dict[str, Any]) -> list[str]:
    return [r["label"], _c(r["n"]), _p(r["mean"]), _p(r["median"]), _p(r["win_rate"]),
            f"[{_p(r['ci95'][0])}, {_p(r['ci95'][1])}]", r["t"], r["p"]]


@pytest.fixture(scope="module")
def research(exported: dict[str, Any]) -> dict[str, Any]:
    r = exported["api"]["research"]
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    return r.json()


def test_research_endpoint_serves_every_section_without_sync(exported: dict[str, Any],
                                                             research: dict[str, Any]) -> None:
    assert set(research) == {
        "schema_version", "dataset", "notice", "study", "trials_log", "sample", "return_anatomy",
        "ctpr", "incremental", "secondary_family", "by_set", "by_year", "survival"}
    no_sync = exported["api"]["research_no_sync"]
    assert no_sync.status_code == 200 and no_sync.json() == research
    assert app_module.research_payload() == research
    # Versioned next to the API module: never data/processed/ (absent in CI) nor data/live/.
    assert app_module.RESEARCH_PATH.parent == Path(app_module.__file__).parent
    assert "processed" not in inspect.getsource(export_static.export)


def test_research_static_file_is_byte_identical_to_the_endpoint(exported: dict[str, Any]) -> None:
    static = (exported["out"] / "data" / "research.json").read_bytes()
    assert static == exported["api"]["research"].content


def test_research_headline_figures_match_the_report(research: dict[str, Any]) -> None:
    R = research
    a = {r["id"]: r for r in R["return_anatomy"]["rows"]}
    assert (a["open_gap"]["mean"], a["open_gap"]["t"], a["open_gap"]["p"]) == ("+1.10", "4.25",
                                                                              "5.7e-05")
    assert a["open_gap"]["capturable"] is False and a["bhar_20"]["capturable"] is True
    assert (a["bhar_20"]["mean"], a["bhar_20"]["t"]) == ("+0.61", "0.74")
    assert (a["bhar_60"]["mean"], a["bhar_60"]["t"]) == ("+3.56", "1.43")
    assert [r["p_holm"] for r in R["ctpr"]["primary_family"]["rows"]] == ["0.9140"] * 4
    fam = [r for r in R["secondary_family"]["rows"] if r["family"] == "secondary"]
    assert len(fam) == 10 and all(float(r["q_bh"]) >= 0.05 for r in fam)
    ew20 = sorted((r for r in R["ctpr"]["costs"]["rows"] if (r["weights"], r["h"]) == ("EW", 20)),
                  key=lambda r: r["cost_bps"])
    assert [(r["cost_bps"], r["sharpe"]) for r in ew20] == [
        (0, "0.61"), (20, "0.53"), (50, "0.40"), (100, "0.19")]
    assert {r["dsr"] for r in R["ctpr"]["costs"]["rows"]} == {"0.00"}
    assert (R["ctpr"]["costs"]["dsr_n"], R["ctpr"]["costs"]["dsr_var_sr"]) == (26, "2.65e-03")
    assert R["incremental"]["matching"]["matched_1to1"] == 943
    s = R["survival"]
    assert (s["missing_events"], s["late_gt_180d"], s["missing_price_ge_2"]) == (868, 849, 759)
    low = {(b["h"], b["scenario"]): b["bhar_mean"] for b in s["bounds"]}
    assert (low[(20, "s3_extreme_lower")], low[(60, "s3_extreme_lower")]) == ("-2.70", "-0.97")
    st = R["study"]
    assert st["period"] == {"start": "2016-01", "end": "2022-12", "months": 84, "quarters": 28,
                            "first_quarter": "2016q1", "last_quarter": "2022q4"}
    assert R["sample"]["primary_investable_events"] == 1082
    assert st["holdout"]["status"] == "closed" and st["holdout"]["start"] == "2023-01-01"
    # The executive verdict of the report quotes the same figures.
    verdict = REPORT.read_text(encoding="utf-8")
    assert "Sharpe anual 0.61 / 0.53 / 0.40 / 0.19 (0/20/50/100 bps)" in verdict
    assert "H=60 +3.56 % → -0.97 %" in verdict and "p Holm = 0.9140" in verdict


def test_research_tables_are_literal_copies_of_the_report(research: dict[str, Any]) -> None:
    R, T = research, _report_tables()
    sets = [[s["set"], _c(s["events"]), _c(s["with_entry_bar"]), _c(s["without_valid_entry"]),
             *(" / ".join(str(h[k]) for k in ("ok", "censored", "truncated"))
               for h in s["horizons"].values())] for s in R["sample"]["sets"]]
    assert sets == T["2"][0]
    assert [_stat(r) for r in R["return_anatomy"]["rows"]] == [
        [c[0].replace("**", ""), *c[1:]] for c in T["3"][0]]
    assert [[f"{r['year']} BHAR H={r['h']}", *_stat(r)[1:]] for r in R["by_year"]["bhar"]] \
        == T["3"][1]

    c = R["ctpr"]
    assert [[r["weights"], str(r["h"]), r["model"], _c(r["days"]), r["alpha_daily_bps"],
             _p(r["alpha_annual"]), r["t"], r["p"], r["r2"],
             *(_d(r[k]) for k in ("beta_mkt", "beta_smb", "beta_hml", "beta_mom", "beta_st_rev")),
             str(r["nw_rule_lags"])] for r in c["regressions"]] == T["4"][0]
    assert [[r["weights"], str(r["h"]), _p(r["alpha_annual"]), r["t"], r["p_raw"], r["p_holm"]]
            for r in c["primary_family"]["rows"]] == T["4"][1]
    assert [[r["weights"], str(r["h"]), _c(r["events_with_position"]), _c(r["days_ge1"]),
             _c(r["days_ge5"]), r["avg_positions"]] for r in c["activity"]] == T["4"][2]
    assert [[r["weights"], str(r["h"]), str(r["cost_bps"]), _p(r["ret_annual"]),
             _p(r["ret_cum_active"]), r["sharpe"], _p(r["alpha_net_annual"]), r["t_alpha"],
             r["dsr"]] for r in c["costs"]["rows"]] == T["4"][3]

    i = R["incremental"]
    assert [list(b.values()) for b in i["balance_1to1"]] == T["5"][0]
    assert [[r["matching"], str(r["h"]), _c(r["pairs"]), _p(r["bhar_cluster"]),
             _p(r["bhar_control"]), _p(r["diff_mean"]), _p(r["diff_median"]), r["t"], r["p"],
             r["p_wilcoxon"], r["p_permutation"]] for r in i["matched_differential"]] == T["5"][1]
    assert [[r["dependent"], r["spec"], _c(r["n"]), _c(r["issuers"]), _c(r["months"]),
             _p(r["beta_is_cluster"]), _p(r["se_two_way"]), _p(r["se_ols"]), r["t"], r["p"]]
            for r in i["regression"]["rows"]] == T["5"][2]
    rep = REPORT.read_text(encoding="utf-8")
    assert f"`{i['regression']['formula']}`" in rep
    assert "**1:1 → 943 de 1082**" in rep and "**$M_2$ limpio: 6755.**" in rep

    assert [[r["test"], r["family"], r["method"], _c(r["n"]), _p(r["estimate"]), r["t"],
             r["p_raw"], _d(r["q_bh"]), r["q_bh_extended"]]
            for r in R["secondary_family"]["rows"]] == T["6"][0]
    assert [[r["set"], _c(r["events"]), _p(r["bhar_20"]), r["t_bhar_20"],
             _p(r["alpha7f_ew_20"]), _d(r["t_alpha_20"]), _p(r["bhar_60"]), r["t_bhar_60"],
             _p(r["alpha7f_ew_60"]), _d(r["t_alpha_60"])] for r in R["by_set"]] == T["6"][1]

    s = R["survival"]
    assert [[g["group"], _c(g["events"]), _c(g["price_ge_2"]), g["investable_estimated"]]
            for g in s["groups"]] == T["7"][0]
    assert [[str(b["h"]), b["scenario"], _c(b["observed"]), b["imputed_effective"],
             _p(b["bhar_mean"]), _p(b["change_vs_observed"])] for b in s["bounds"]] == T["7"][1]
    assert s["reading"] in rep and s["imputations"] in rep and s["timing_definition"] in rep


def test_research_derived_year_coverage_reconciles_with_the_report(
        research: dict[str, Any]) -> None:
    cov = research["by_year"]["coverage"]
    assert cov["provenance"]["kind"] == "derived"  # not in the report: labelled as such
    rows = cov["rows"]
    assert [r["year"] for r in rows] == list(range(2016, 2023))
    per_year = {r["set"]: r["events"] for r in research["by_set"] if r["set"].isdigit()}
    assert {str(r["year"]): r["executable"] for r in rows} == per_year
    assert sum(r["executable"] for r in rows) == research["sample"]["primary_investable_events"]
    assert sum(r["missing_no_executable_price"] for r in rows) == 868
    assert sum(r["missing_late_gt_180d"] for r in rows) == 849
    for r in rows:
        e, m = r["executable"], r["missing_no_executable_price"]
        assert r["coverage_pct"] == f"{100 * e / (e + m):.1f}"


def test_research_traceability_hashes_and_trials_log(research: dict[str, Any]) -> None:
    st = research["study"]
    for ref in (st["protocol"], st["amendment_03d"]):
        assert hashlib.sha256((PROJECT_ROOT / ref["doc"]).read_bytes()).hexdigest() == ref["sha256"]
        assert ref["sha256"] in REPORT.read_text(encoding="utf-8")
    log = research["trials_log"]
    lines = [ln for ln in TRIALS.read_text(encoding="utf-8").splitlines()
             if ln.startswith("- 2026-") and "T4b `evaluate`" in ln]
    assert log["runs_logged"] == len(lines) == len(log["runs"]) == 3
    for run, ln in zip(log["runs"], lines, strict=True):
        assert ln.startswith(f"- {run['at']} ") and f"config `{run['config']}`" in ln
        assert f"N portafolios brutos = {run['n_trials']}" in ln
        assert f"commit `{run['commit']}`" in ln
    assert log["runs"][-1]["config"] == log["config"] == "56018a024ef7d9fd"
    assert log["n_trials_dsr"] == 26


def test_research_has_no_per_ticker_price_series(research: dict[str, Any]) -> None:
    forbidden = {"open", "high", "low", "close", "adj_close", "prices", "price_series", "bars",
                 "series", "dates", "returns", "daily"}

    def walk(x: Any, path: str) -> None:
        if isinstance(x, dict):
            assert not forbidden & {k.lower() for k in x}, path
            for k, v in x.items():
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            assert len(x) <= 32, f"{path}: {len(x)} items (aggregates only)"
            for k, v in enumerate(x):
                walk(v, f"{path}[{k}]")

    walk(research, "$")
    # The only tickers are the 4 issuers the report lists as having no computable return.
    tickers = [r["ticker"] for r in research["sample"]["issuers_without_return"]]
    assert tickers == ["AVZO", "CBIO", "VATE", "TH"]
    assert len(json.dumps(research)) < 80_000


# ----------------------------------------------------------------------------
# Alerts
# ----------------------------------------------------------------------------


def _cluster(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "cluster_id": "0001779128:20261127:primary_cluster", "tier": "primary_cluster",
        "tier_rule": ">= 3 unidades economicas distintas con >= US$10.000 cada una",
        "issuer_cik": "0001779128", "issuer_name": "Strata Critical Medical, Inc.",
        "ticker": "SRTA", "edgar_name": "Strata Critical Medical, Inc.",
        "edgar_exchanges": ["Nasdaq"], "is_fpi": False, "universe_flags": [],
        "n_units": 3, "n_units_ge_10k": 3, "total_usd": 148547.04, "has_c_level": True,
        "buyers": [
            {"unit_id": "1", "usd": 99995.79, "n_rows": 1, "owner_ciks": ["0001859732"],
             "owner_names": ["Heyburn William A."], "roles": ["Director", "Officer"],
             "officer_titles": ["Co-CEO and CFO"], "has_c_level": True, "prices": ["4.7893"],
             "accessions": ["0001628280-26-076348"]},
            {"unit_id": "2", "usd": 24701.25, "n_rows": 1, "owner_ciks": ["0001859484"],
             "owner_names": ["Tomkiel <Melissa> M."], "roles": ["Director", "Officer"],
             "officer_titles": ["Co-CEO & General Counsel"], "has_c_level": True,
             "prices": ["4.705"], "accessions": ["0001628280-26-076349"]},
            {"unit_id": "3", "usd": 23850.0, "n_rows": 1, "owner_ciks": ["0001970526"],
             "owner_names": ["LAUCK ANDREW"], "roles": ["Director"], "officer_titles": [],
             "has_c_level": False, "prices": ["4.77"], "accessions": ["0001628280-26-076347"]},
        ],
        "first_tx_date": datetime(2026, 11, 27).date(), "last_tx_date": datetime(2026, 11,
                                                                                30).date(),
        "trigger_accession": "0001628280-26-076349",
        "trigger_acceptance_utc": datetime(2026, 12, 1, 13, 26, 3, tzinfo=UTC),
        "trigger_acceptance_et": "2026-12-01T08:26:03-05:00",
        "trigger_acceptance_date_et": datetime(2026, 12, 1).date(),
        "entry_window_label": "Pre-market < 09:00 ET",
        "accessions": ["0001628280-26-076347", "0001628280-26-076348", "0001628280-26-076349"],
        "sec_urls": [f"https://www.sec.gov/Archives/edgar/data/1779128/{a.replace('-', '')}/"
                     f"{a}.txt" for a in ("0001628280-26-076347", "0001628280-26-076348",
                                          "0001628280-26-076349")],
        "trigger_sec_url": "https://www.sec.gov/Archives/edgar/data/1779128/"
                           "000162828026076349/0001628280-26-076349-index.htm",
    }
    base.update(kw)
    return base


def _serving(tmp_path: Path, clusters: list[dict[str, Any]]) -> Path:
    d = tmp_path / "serving"
    d.mkdir(exist_ok=True)
    live_sync.frame(clusters, live_sync.CLUSTER_SCHEMA).write_parquet(d / "clusters.parquet")
    return d


class Hub:
    """MockTransport recording every delivery; per-host status codes."""

    def __init__(self, telegram: int = 200, webhook: int = 200) -> None:
        self.status = {"api.telegram.org": telegram, "hooks.example.com": webhook}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def client(self) -> httpx.Client:
        def handler(req: httpx.Request) -> httpx.Response:
            self.calls.append((req.url.host, json.loads(req.content)))
            return httpx.Response(self.status[req.url.host], json={"ok": True})
        return httpx.Client(transport=httpx.MockTransport(handler))


ENV = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "-100123",
       "ALERT_WEBHOOK_URL": "https://hooks.example.com/T000/B000/xyz",
       "PUBLIC_APP_URL": "https://insider-intel.example.app/"}


def test_alert_format_premarket_escaped_and_sec_only() -> None:
    c = _cluster()
    text = alerts.format_text(c, "https://insider-intel.example.app")
    assert "PRE-MARKET (< 09:00 ET)" in text and "aceptado 2026-12-01 08:26:03 ET" in text
    assert "SRTA · Strata Critical Medical, Inc." in text and "Bolsa: Nasdaq" in text
    assert "3 (de 3)" in text and "$148,547" in text
    assert "Heyburn William A. — Co-CEO and CFO [C-level] — $99,996" in text
    assert "LAUCK ANDREW — Director — $23,850" in text
    lines = text.splitlines()
    links = [ln.strip() for ln in lines if ln.strip().startswith("http")]
    assert links[0].endswith("0001628280-26-076349-index.htm")  # trigger filing first
    assert all(u.startswith("https://www.sec.gov/") for u in links)
    assert "Dossier: https://insider-intel.example.app/#/company/0001779128" in text
    assert "No es una recomendación de inversión" in text
    assert "[FPI]" not in text and "[FPI]" in alerts.format_text(_cluster(is_fpi=True))
    for label, head in (("Intraday", "INTRADÍA"), ("Post-close", "POST-CIERRE")):
        t = alerts.format_text(_cluster(entry_window_label=label))
        assert head in t and "PRE-MARKET" not in t
    tg = alerts.format_telegram_html(c)
    assert "<b>PRE-MARKET (&lt; 09:00 ET)</b>" in tg
    assert "Tomkiel &lt;Melissa&gt; M." in tg and "Co-CEO &amp; General Counsel" in tg
    assert "<Melissa>" not in tg
    bad = _cluster(sec_urls=["https://evil.example.com/x.txt", *_cluster()["sec_urls"][1:]])
    assert "evil" not in alerts.format_text(bad)


def test_alerts_dedupe_and_mark_only_2xx(tmp_path: Path) -> None:
    serving = _serving(tmp_path, [_cluster()])
    state = tmp_path / "state" / "sent_alerts.json"
    hub = Hub(telegram=500, webhook=200)
    r1 = alerts.run(serving, state, env=ENV, client=hub.client(), now=NOW)
    assert (r1.candidates, r1.delivered, r1.failed, r1.exit_code) == (1, 1, 1, 1)
    saved = _load(state)["alerts"]["0001779128:20261127:primary_cluster"]
    assert set(saved["channels"]) == {"webhook"}  # telegram failed -> not marked
    assert saved["trigger_key"] == "0001779128:0001628280-26-076349"
    hook = next(p for h, p in hub.calls if h == "hooks.example.com")
    assert hook["alert"]["pre_market"] is True and "PRE-MARKET" in hook["text"]
    assert hook["content"] == hook["text"]
    assert hook["alert"]["dossier_url"] == \
        "https://insider-intel.example.app/#/company/0001779128"

    hub2 = Hub()
    r2 = alerts.run(serving, state, env=ENV, client=hub2.client(), now=NOW)
    assert (r2.delivered, r2.failed, r2.exit_code) == (1, 0, 0)
    assert [h for h, _ in hub2.calls] == ["api.telegram.org"]  # only the missing channel
    tg = hub2.calls[0][1]
    assert tg["chat_id"] == "-100123" and tg["parse_mode"] == "HTML"
    assert set(_load(state)["alerts"]["0001779128:20261127:primary_cluster"]["channels"]) == {
        "telegram", "webhook"}

    hub3 = Hub()
    r3 = alerts.run(serving, state, env=ENV, client=hub3.client(), now=NOW)
    assert (r3.candidates, r3.pending, r3.delivered, hub3.calls) == (1, 0, 0, [])

    # Re-segmented episode (new cluster_id) with the same triggering filing: still deduped.
    moved = _serving(tmp_path, [_cluster(cluster_id="0001779128:20261126:primary_cluster")])
    hub4 = Hub()
    assert alerts.run(moved, state, env=ENV, client=hub4.client(), now=NOW).delivered == 0
    assert hub4.calls == []


def test_alerts_freshness_window_even_with_empty_state(tmp_path: Path) -> None:
    old = _cluster(cluster_id="0000000001:20261118:primary_cluster", issuer_cik="0000000001",
                   trigger_accession="0000000001-26-000001",
                   trigger_acceptance_utc=NOW - timedelta(hours=37))
    fresh = _cluster(trigger_acceptance_utc=NOW - timedelta(hours=35))
    watch = _cluster(cluster_id="x:watch", tier="watch_cluster_2", trigger_accession="w")
    serving = _serving(tmp_path, [old, fresh, watch])
    state = tmp_path / "sent_alerts.json"
    hub = Hub()
    r = alerts.run(serving, state, env=ENV, client=hub.client(), now=NOW)
    assert r.candidates == 1 and r.delivered == 2  # fresh primary only, 2 channels
    assert {p["alert"]["cluster_id"] for h, p in hub.calls if h == "hooks.example.com"} == {
        fresh["cluster_id"]}
    assert alerts.run(serving, tmp_path / "other.json", env=ENV, client=Hub().client(),
                      now=NOW, max_age_hours=40).candidates == 2
    with pytest.raises(ValueError):
        alerts.run(serving, state, env=ENV, now=NOW, max_age_hours=0)


def test_alerts_exclude_fpi(tmp_path: Path) -> None:
    serving = _serving(tmp_path, [
        _cluster(), _cluster(cluster_id="f", issuer_cik="0000000009", trigger_accession="f",
                             is_fpi=True),
        _cluster(cluster_id="u", issuer_cik="0000000008", trigger_accession="u", is_fpi=None)])
    assert len(alerts.candidates(serving, now=NOW, max_age_hours=36)) == 3
    kept = alerts.candidates(serving, now=NOW, max_age_hours=36, exclude_fpi=True)
    assert {c["cluster_id"] for c in kept} == {_cluster()["cluster_id"], "u"}  # unknown kept


def test_alerts_dry_run_never_touches_state(tmp_path: Path) -> None:
    serving = _serving(tmp_path, [_cluster()])
    state = tmp_path / "sent_alerts.json"
    hub = Hub()
    r = alerts.run(serving, state, dry_run=True, env=ENV, client=hub.client(), now=NOW)
    assert r.pending == 1 and "PRE-MARKET (< 09:00 ET)" in r.dry_run_messages[0]
    assert hub.calls == [] and not state.exists()
    r0 = alerts.run(serving, state, dry_run=True, env={}, now=NOW)
    assert r0.pending == 1 and not state.exists()


def test_alerts_without_channels_exit_zero(tmp_path: Path, caplog: pytest.LogCaptureFixture,
                                           monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    serving = _serving(tmp_path, [_cluster(trigger_acceptance_utc=datetime.now(UTC))])
    state = tmp_path / "sent_alerts.json"
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    with caplog.at_level(logging.INFO, logger="insider_intel.live.alerts"):
        rc = alerts.main(["--serving-dir", str(serving), "--state-file", str(state)])
    assert rc == 0 and not state.exists()
    assert "No alert channels configured; skipping delivery" in caplog.text
    rc = alerts.main(["--serving-dir", str(serving), "--state-file", str(state), "--dry-run"])
    assert rc == 0 and "PRE-MARKET" in capsys.readouterr().out and not state.exists()
    assert alerts.main(["--serving-dir", str(tmp_path / "none"), "--state-file",
                        str(state)]) == 2


def test_alerts_config_and_secrets_never_logged(tmp_path: Path,
                                                caplog: pytest.LogCaptureFixture) -> None:
    serving = _serving(tmp_path, [_cluster()])
    with pytest.raises(alerts.AlertConfigError):
        alerts.run(serving, tmp_path / "s.json", env={"ALERT_WEBHOOK_URL": "http://x"}, now=NOW)
    only_token = alerts.Channels.from_env({"TELEGRAM_BOT_TOKEN": TOKEN})
    assert only_token.names == []  # needs the chat id too
    with caplog.at_level(logging.DEBUG):
        r = alerts.run(serving, tmp_path / "s.json", env=ENV,
                       client=Hub(telegram=403, webhook=502).client(), now=NOW)
    assert r.failed == 2 and r.exit_code == 1 and not (tmp_path / "s.json").exists()
    assert TOKEN not in caplog.text and "hooks.example.com" not in caplog.text
    assert "HTTP 403" in caplog.text and "HTTP 502" in caplog.text


def test_alerts_on_offline_sync_fixture(synced: dict[str, Any], tmp_path: Path  # noqa: F811
                                        ) -> None:
    cl = pl.read_parquet(synced["serving"] / "clusters.parquet")
    prim = cl.filter(pl.col("tier") == "primary_cluster").to_dicts()
    assert [c["issuer_cik"] for c in prim] == [A] and D not in {c["issuer_cik"] for c in prim}
    at = prim[0]["trigger_acceptance_utc"]
    r = alerts.run(synced["serving"], tmp_path / "s.json", dry_run=True, env={},
                   now=at + timedelta(hours=1))
    assert r.candidates == 1 and "CLUSTER PRIMARIO" in r.dry_run_messages[0]
    assert alerts.run(synced["serving"], tmp_path / "s.json", dry_run=True, env={},
                      now=at + timedelta(hours=37)).candidates == 0
