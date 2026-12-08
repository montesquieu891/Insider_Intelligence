"""The #/research Shumway slider (web/shumway.js) reproduces the published survival bounds.

web/shumway.js is executed as-is under Node (the same ES module the browser imports) on the
versioned ``research_2016_2022.json`` (copied literally from
docs/t4b_empirical_results_2016_2022.md). For the scenarios of the frozen
``quant/survival_bounds.SCENARIOS`` (imported read-only) that the slider can show (S0, S1b, S2, S3)
it must give the published mean BHAR to the hundredth, the published effective imputed count to the
tenth for all of them, and agree with the frozen ``bounds()`` itself; one unrounded observed mean
must reproduce all ten published values. Offline: no socket is opened (Node reads local files).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from insider_intel.api.app import DEFAULT_WEB_DIR, RESEARCH_PATH
from insider_intel.lakehouse.offline import no_network_guard
from insider_intel.quant.survival_bounds import SCENARIOS, bounds

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is required to run web/shumway.js")

SLIDER_R = (0.0, -0.05, -0.30, -0.50, -1.00)

# Evaluates web/shumway.js on the report JSON: every frozen scenario, the slider grid and the
# zero crossing, for H = 20 and H = 60. Inputs come in on stdin, the answer leaves on stdout.
NODE_SCRIPT = r"""
const { pathToFileURL } = await import("node:url");
const { readFileSync } = await import("node:fs");
const input = JSON.parse(readFileSync(0, "utf8"));
const m = await import(pathToFileURL(input.module).href);
const R = JSON.parse(readFileSync(input.report, "utf8"));
const S = R.survival, eff = m.effectiveCounts(S), out = { eff, h: {} };
for (const h of [20, 60]) {
  const o = m.observed(S, h);
  const sc = {};
  for (const [name, imp] of Object.entries(input.scenarios)) {
    sc[name] = { mean: m.combinedBhar(o.n, o.mean, eff, imp),
                 nAdd: Object.keys(imp).reduce((a, g) => a + (eff[g] || 0), 0) };
  }
  const slider = input.slider.map((r) =>
    [r, m.combinedBhar(o.n, o.mean, eff, m.sliderImputation(r))]);
  const cross = m.zeroCrossing(o.n, o.mean, eff);
  out.h[h] = { n: o.n, mean: o.mean, scenarios: sc, slider, cross,
               atCross: m.combinedBhar(o.n, o.mean, eff, m.sliderImputation(cross)) };
}
process.stdout.write(JSON.stringify(out));
"""


def pct2(x: float) -> str:
    """Fraction -> the report's literal percent string with 2 decimals (``+0.61`` / ``-1.55``)."""
    return f"{100 * x:+.2f}"


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return json.loads(RESEARCH_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def js(report: dict[str, Any]) -> dict[str, Any]:
    payload = {"module": str(Path(DEFAULT_WEB_DIR) / "shumway.js"), "report": str(RESEARCH_PATH),
               "scenarios": SCENARIOS, "slider": list(SLIDER_R)}
    with no_network_guard() as guard:
        proc = subprocess.run([NODE, "--input-type=module", "-e", NODE_SCRIPT],
                              input=json.dumps(payload), capture_output=True, text=True,
                              encoding="utf-8", timeout=60, check=False)
    assert guard["attempts"] == 0
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# What the slider can display: S0 (observed), S1b (r = 0), S2 and S3 (r = -30 %).
SLIDER_SCENARIOS = ("s0_observed_only", "s1b_conservative_late0", "s2_shumway_all_non_ma",
                    "s3_extreme_lower")


def test_slider_scenarios_reproduced_to_the_hundredth(report: dict[str, Any],
                                                      js: dict[str, Any]) -> None:
    published = report["survival"]["bounds"]
    assert {b["scenario"] for b in published} == set(SCENARIOS)
    assert len(published) == 2 * len(SCENARIOS)
    for b in published:
        side = js["h"][str(b["h"])]
        got = side["scenarios"][b["scenario"]]
        assert side["n"] == b["observed"]
        assert f"{got['nAdd']:.1f}" == b["imputed_effective"], (b["h"], b["scenario"])
        if b["scenario"] in SLIDER_SCENARIOS:
            assert pct2(got["mean"]) == b["bhar_mean"], (b["h"], b["scenario"])
        else:  # S1 (late -5 %, not a slider point): only the rounded observed mean differs
            assert abs(100 * got["mean"] - float(b["bhar_mean"])) <= 0.01, b["scenario"]


def test_all_published_scenarios_share_one_observed_mean(report: dict[str, Any],
                                                         js: dict[str, Any]) -> None:
    """The published observed mean is rounded to the hundredth (+0.61 / +3.56). Some unrounded mean
    inside that rounding interval reproduces all five published scenarios at once with the
    browser's formula: the one-hundredth gap on S1 (H = 20) is input rounding, not the formula."""
    eff = js["eff"]
    for h in (20, 60):
        rows = [b for b in report["survival"]["bounds"] if b["h"] == h]
        n = js["h"][str(h)]["n"]
        lo, hi = -float("inf"), float("inf")
        for b in rows:  # (n*m + s_add) / (n + n_add) rounds to b's value <=> m in [a, c)
            imp = SCENARIOS[b["scenario"]]
            n_add = sum(eff[g] for g in imp)
            s_add = sum(eff[g] * r for g, r in imp.items())
            v = float(b["bhar_mean"]) / 100
            lo = max(lo, ((n + n_add) * (v - 5e-5) - s_add) / n)
            hi = min(hi, ((n + n_add) * (v + 5e-5) - s_add) / n)
        assert lo < hi, (h, lo, hi)
        assert pct2((lo + hi) / 2) == next(b["bhar_mean"] for b in rows
                                           if b["scenario"] == "s0_observed_only")


def test_js_matches_frozen_quant_bounds(js: dict[str, Any]) -> None:
    """Same numbers as quant/survival_bounds.bounds() fed with the published inputs."""
    eff = js["eff"]
    for h in ("20", "60"):
        side = js["h"][h]
        ref = {r["scenario"]: r for r in bounds([side["mean"]] * side["n"], eff)}
        for name, got in side["scenarios"].items():
            assert got["mean"] == pytest.approx(ref[name]["mean_bhar"], abs=1e-12), (h, name)
            assert got["nAdd"] == pytest.approx(ref[name]["n_imputed_effective"], abs=1e-9)


def test_slider_presets_are_report_scenarios(report: dict[str, Any], js: dict[str, Any]) -> None:
    """Base 0 % == S1b, Shumway -30 % == S2 == S3 (no investable near non-M&A event)."""
    near = next(g for g in report["survival"]["groups"] if g["group"] == "near_non_ma")
    assert near["price_ge_2"] == 0
    for h in ("20", "60"):
        side = js["h"][h]
        slider = dict(side["slider"])
        sc = side["scenarios"]
        assert slider[0.0] == pytest.approx(sc["s1b_conservative_late0"]["mean"], abs=1e-12)
        assert slider[-0.30] == pytest.approx(sc["s2_shumway_all_non_ma"]["mean"], abs=1e-12)
        assert slider[-0.30] == pytest.approx(sc["s3_extreme_lower"]["mean"], abs=1e-12)
        # monotone in r and the -100 % stress case lies below the report's worst scenario
        values = [v for _, v in side["slider"]]
        assert values == sorted(values, reverse=True)
        assert slider[-1.00] < sc["s3_extreme_lower"]["mean"]


def test_zero_crossing(js: dict[str, Any]) -> None:
    """r* = -n * mean / sum(non-M&A effective); shown at integer precision (-4 % / -21 %)."""
    expected = {"20": -4, "60": -21}
    for h, pct in expected.items():
        side = js["h"][h]
        assert side["atCross"] == pytest.approx(0.0, abs=1e-12)
        assert round(100 * side["cross"]) == pct
        assert -1.0 < side["cross"] < 0.0
