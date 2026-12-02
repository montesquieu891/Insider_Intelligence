"""T7 — static export (parity with the FastAPI contracts) and opt-in primary-cluster alerts.

100 % offline: every test runs under the socket guard. The serving tables come from the same
offline T5 sync fixture (real EDGAR excerpts + a fake transport) used by ``test_live_t5.py``;
alert deliveries go through ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
import logging
import warnings
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from insider_intel.api.app import DEFAULT_WEB_DIR, create_app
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
    }
    return {"out": out, "report": report, "api": answers}


def _load(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def test_export_writes_every_file(exported: dict[str, Any], synced: dict[str, Any]  # noqa: F811
                                  ) -> None:
    out, rep = exported["out"], exported["report"]
    for name in ("health", "funnel", "clusters", "singles", "manifest"):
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
    for name in ("app.js", "styles.css"):
        assert (out / "static" / name).read_bytes() == (DEFAULT_WEB_DIR / name).read_bytes()
    src = (DEFAULT_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "insider-data-mode" not in src and 'src="/static/app.js"' in src  # FastAPI shell
    js = (out / "static" / "app.js").read_text(encoding="utf-8")
    assert 'insider-data-mode"]' in js and "data/${name}" in js  # dual source in the SPA

    v = _load(out / "vercel.json")
    headers = {r["source"]: {h["key"]: h["value"] for h in r["headers"]} for r in v["headers"]}
    assert headers["/(.*)"]["X-Content-Type-Options"] == "nosniff"
    assert headers["/(.*)"]["Referrer-Policy"] == "no-referrer"
    for src_ in ("/", "/index.html", "/data/(.*)"):
        assert headers[src_]["Cache-Control"] == "no-cache, must-revalidate"
    assert "max-age=300" in headers["/static/(.*)"]["Cache-Control"]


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
