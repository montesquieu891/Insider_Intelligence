"""Pure chart math of the SPA (web/charts.js) and the TradingView embed module (web/tradingview.js).

Both ES modules run as-is under Node (the same files the browser imports) on synthetic 13F
holdings shaped like dist/data/managers/{cik}.json. Covered: top 8 + "Resto" grouping (exact 100 %,
SOLD_OUT excluded, top-10 concentration), managers with <= 8 positions, the quarter activity bar,
SVG arcs, the strict ticker check before anything reaches TradingView, and the host allowlist of
the only third-party module. Fully offline (socket guard on every test; Node reads local files).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from insider_intel.api.app import DEFAULT_WEB_DIR
from insider_intel.lakehouse.offline import no_network_guard

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is required to run web/charts.js")
WEB = Path(DEFAULT_WEB_DIR)

# Calls the requested exports of a module with JSON arguments: {"calls": [[fn, args], ...]}.
NODE_SCRIPT = r"""
const { pathToFileURL } = await import("node:url");
const { readFileSync } = await import("node:fs");
const input = JSON.parse(readFileSync(0, "utf8"));
const m = await import(pathToFileURL(input.module).href);
const out = input.calls.map(([fn, args]) => {
  const v = m[fn](...args);
  return v === undefined ? null : v;
});
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(autouse=True)
def _offline() -> Iterator[None]:
    with no_network_guard() as guard:
        yield
    assert guard["attempts"] == 0


def run(module: str, *calls: tuple[str, list[Any]]) -> list[Any]:
    payload = {"module": str(WEB / module), "calls": [[fn, args] for fn, args in calls]}
    proc = subprocess.run([NODE, "--input-type=module", "-e", NODE_SCRIPT],
                          input=json.dumps(payload), capture_output=True, text=True,
                          encoding="utf-8", timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def holding(ticker: str | None, value: int, action: str = "HOLD", *, weight: float | None = None,
            prev_weight: float | None = None, cusip: str | None = None) -> dict[str, Any]:
    return {"cusip": cusip or f"{(ticker or 'X'):0<6}101"[:9],
            "name": f"{ticker or 'NO TICKER'} INC", "ticker": ticker, "value_usd": value,
            "weight_pct": weight, "action": action, "prev_weight_pct": prev_weight}


def diversified() -> list[dict[str, Any]]:
    """13 active positions (two of them tiny, weight_pct rounded to 0) + 2 SOLD_OUT."""
    vals = [300, 250, 120, 90, 60, 50, 40, 30, 25, 20, 15]
    acts = ["HOLD", "ADD", "NEW", "REDUCE", "HOLD", "HOLD", "ADD", "REDUCE", "NEW", "HOLD", "HOLD"]
    hs = [holding(f"T{k}", v * 10**6, a) for k, (v, a) in enumerate(zip(vals, acts, strict=True))]
    hs += [holding(None, 6_748, "HOLD", weight=0.0, cusip="000000AA1"),
           holding("TINY", 12_304, "ADD", weight=0.0)]
    hs += [holding("GONE", 0, "SOLD_OUT", prev_weight=3.25), holding("OUT", 0, "SOLD_OUT",
                                                                       prev_weight=1.5)]
    total = sum(h["value_usd"] for h in hs)
    for h in hs:
        if h["action"] != "SOLD_OUT" and h["weight_pct"] is None:
            h["weight_pct"] = round(100 * h["value_usd"] / total, 4)
    return hs[::-1]  # input order must not matter


def test_top8_plus_rest_adds_up_to_exactly_100() -> None:
    hs = diversified()
    [c] = run("charts.js", ("composition", [hs]))
    active = [h for h in hs if h["action"] != "SOLD_OUT"]
    total = sum(h["value_usd"] for h in active)
    assert c["total"] == total and c["n"] == 13  # tiny 0,0000 % positions are still held
    assert [s["label"] for s in c["top"]] == [f"T{k}" for k in range(8)]
    assert [s["slot"] for s in c["top"]] == list(range(1, 9))
    assert all("GONE" not in s["label"] and s["label"] != "OUT" for s in c["segments"])
    rest = c["rest"]
    assert rest["n"] == 5 and rest["value"] == total - sum(s["value"] for s in c["top"])
    assert c["segments"][-1]["key"] == "__rest__" and len(c["segments"]) == 9
    assert sum(s["pct"] for s in c["segments"]) == pytest.approx(100.0, abs=1e-9)
    shown = [s["pctShown"] for s in c["segments"]]
    assert round(sum(shown), 6) == 100.0 and all(round(x, 1) == x for x in shown)
    for s in c["top"]:
        assert s["pct"] == pytest.approx(100 * s["value"] / total, abs=1e-12)
    top10 = sorted((h["value_usd"] for h in active), reverse=True)[:10]
    assert c["top10Pct"] == pytest.approx(100 * sum(top10) / total, abs=1e-12)


def test_concentrated_manager_has_no_rest_segment() -> None:
    hs = [holding("PDD", 916_660_000), holding("GOOGL", 875_100_000, "ADD"),
          holding("BRK-B", 551_890_000), holding("AAPL", 36_830_000, "NEW"),
          holding("SOLD", 0, "SOLD_OUT", prev_weight=4.0)]
    [c] = run("charts.js", ("composition", [hs]))
    assert c["rest"] is None and c["n"] == 4 and len(c["segments"]) == 4
    assert [s["label"] for s in c["segments"]] == ["PDD", "GOOGL", "BRK-B", "AAPL"]
    assert c["top10Pct"] == pytest.approx(100.0, abs=1e-9)
    assert sum(s["pct"] for s in c["segments"]) == pytest.approx(100.0, abs=1e-9)
    [empty] = run("charts.js", ("composition", [[holding("X", 0, "SOLD_OUT")]]))
    assert empty["n"] == 0 and empty["segments"] == [] and empty["total"] == 0


def test_exactly_eight_positions_keep_all_without_rest() -> None:
    hs = [holding(f"E{k}", (9 - k) * 10**6) for k in range(8)]
    [c] = run("charts.js", ("composition", [hs]))
    assert c["rest"] is None and len(c["segments"]) == 8


def test_quarter_rotation_bar() -> None:
    hs = diversified()
    [r] = run("charts.js", ("rotation", [hs]))
    active = [h for h in hs if h["action"] != "SOLD_OUT"]
    total = sum(h["value_usd"] for h in active)
    by = {p["action"]: p for p in r["parts"]}
    assert list(by) == ["NEW", "ADD", "HOLD", "REDUCE"]
    for action, p in by.items():
        rows = [h for h in active if h["action"] == action]
        assert p["n"] == len(rows)
        assert p["pct"] == pytest.approx(100 * sum(h["value_usd"] for h in rows) / total, abs=1e-12)
    assert sum(p["pct"] for p in r["parts"]) == pytest.approx(100.0, abs=1e-9)
    assert r["unknown"]["n"] == 0
    assert r["soldOut"] == {"n": 2, "prevPct": pytest.approx(4.75)}
    # first 13F of a manager: no previous filing, action null -> "unknown", never a quarter state
    [r0] = run("charts.js", ("rotation", [[{**h, "action": None} for h in active]]))
    assert r0["unknown"]["n"] == 13 and r0["unknown"]["pct"] == pytest.approx(100.0)
    assert all(p["n"] == 0 for p in r0["parts"])


def test_donut_arcs_and_compact_usd() -> None:
    arcs, ring, rounded, *usd = run(
        "charts.js", ("donutArcs", [[50, 30, 15, 5]]), ("donutArcs", [[100]]),
        ("roundToTotal", [[33.333, 33.333, 33.334], 1]),
        ("compactUsd", [267_300_000_000]), ("compactUsd", [3_781_431_260]),
        ("compactUsd", [950_249_000]), ("compactUsd", [None]))
    assert [round(a["start"], 6) for a in arcs] == [0, 180, 288, 342]
    assert [round(a["end"], 6) for a in arcs] == [180, 288, 342, 360]
    for a in arcs:
        assert re.fullmatch(r"[MALZ0-9 .\-]+", a["d"]) and "NaN" not in a["d"]
    assert ring[0]["start"] == 0 and ring[0]["end"] == 360 and ring[0]["d"].count("M") == 2
    assert sum(rounded) == pytest.approx(100.0) and rounded == [33.3, 33.3, 33.4]
    assert usd == ["$267,3B", "$3,8B", "$950,2M", "—"]


@pytest.mark.parametrize("ticker", ["BRK.B", "YPF", "SRTA", "BRK-B", "MELI", "A", "TSM", "9988"])
def test_valid_tickers_accepted(ticker: str) -> None:
    assert run("charts.js", ("validTicker", [ticker])) == [ticker]


@pytest.mark.parametrize("bad", ["", "   ", "<script>", "AAPL<img src=x onerror=alert(1)>",
                                 'YPF"onload="x', "brk.b", "javascript:alert(1)", "A B", "AAPL;",
                                 "TOOLONGTICKR", "-", ".", "NYSE:YPF", "../../x", None, 123,
                                 ["YPF"]])
def test_malicious_or_empty_tickers_rejected(bad: Any) -> None:
    assert run("charts.js", ("validTicker", [bad]), ("tvSymbol", [bad, "Nasdaq"])) == [None, None]


def test_tradingview_symbols() -> None:
    issuers = [
        {"ticker": "EONR", "edgar_tickers": ["EONR"], "edgar_exchanges": ["NYSE"]},  # NYSE American
        {"ticker": "CSWC", "edgar_tickers": ["CSWC"], "edgar_exchanges": ["Nasdaq"]},
        {"ticker": "NETTF", "edgar_tickers": ["NTES", "NETTF"],
         "edgar_exchanges": ["Nasdaq", "OTC"]},
        {"ticker": None, "edgar_tickers": ["BRK-B"], "edgar_exchanges": ["NYSE"]},
        {"ticker": "<b>", "edgar_tickers": ["<b>", "YPF"], "edgar_exchanges": ["NYSE", "NYSE"]},
        {"ticker": None, "edgar_tickers": [], "edgar_exchanges": []},
    ]
    got = run("charts.js", *[("issuerSymbol", [i]) for i in issuers],
              ("tvSymbol", ["BRK-B", "NYSE"]), ("tvSymbol", ["AAPL", "Nasdaq"]))
    assert got == ["EONR", "NASDAQ:CSWC", "NETTF", "BRK.B", "YPF", None, "BRK.B", "NASDAQ:AAPL"]


def test_tradingview_module_config_and_host_allowlist() -> None:
    cfg_dark, cfg_light, url, url2 = run(
        "tradingview.js", ("tvConfig", ["NASDAQ:CSWC", "dark", {"background": "#121416"}]),
        ("tvConfig", ["YPF", "light", {}]), ("tvChartUrl", ["NASDAQ:CSWC"]),
        ("tvChartUrl", ["BRK.B"]))
    assert cfg_dark["theme"] == "dark" and cfg_light["theme"] == "light"
    assert cfg_dark["symbol"] == "NASDAQ:CSWC" and cfg_dark["backgroundColor"] == "#121416"
    assert cfg_dark["timezone"] == "America/New_York" and cfg_dark["range"] == "12M"
    assert cfg_dark["withdateranges"] and cfg_dark["hide_side_toolbar"]
    assert not cfg_dark["hide_volume"] and not cfg_dark["allow_symbol_change"]
    assert not cfg_dark["calendar"] and not cfg_dark["details"] and not cfg_dark["hotlist"]
    assert url == "https://www.tradingview.com/symbols/NASDAQ-CSWC/"
    assert url2 == "https://www.tradingview.com/symbols/BRK.B/"
    tv = (WEB / "tradingview.js").read_text(encoding="utf-8")
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", tv))
    assert "s3.tradingview.com" in hosts
    assert hosts <= {"s3.tradingview.com", "www.tradingview.com", "www.tradingview-widget.com"}
    assert ('TV_SCRIPT = "https://s3.tradingview.com/external-embedding/'
            'embed-widget-advanced-chart.js"') in tv
    assert "innerHTML" not in tv and "eval(" not in tv  # config travels as JSON text, never markup


def test_third_party_code_is_isolated_and_opt_in() -> None:
    """app.js stays SEC-only (test_live_t5 pins it); charts.js is pure; nothing third-party loads
    with the page: the TradingView script is injected only by mountTradingView() on demand."""
    js = (WEB / "app.js").read_text(encoding="utf-8")
    charts = (WEB / "charts.js").read_text(encoding="utf-8")
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.findall(r"https?://", charts)
    assert "document" not in charts and "fetch(" not in charts and "window" not in charts
    assert "tradingview" not in index.lower()
    assert 'from "./tradingview.js"' in js and 'from "./charts.js"' in js
    assert js.count("mountTradingView(") == 1  # only inside the toggle handler of the dossier
    assert 'rel="noopener noreferrer"' in js and "Abrir en TradingView" in js
