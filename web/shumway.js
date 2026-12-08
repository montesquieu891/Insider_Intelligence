// Survival-bias (Shumway) bounds of the frozen 2016-2022 study, recomputed in the browser.
//
// Same formula as src/insider_intel/quant/survival_bounds.py::bounds() (frozen, read-only):
//   combined mean BHAR = (n_obs * mean_obs + sum_g n_g * r_g) / (n_obs + sum_g n_g)
// with n_g = (events of group g with Form 4 price >= US$ 2) * ADDV pass rate (num / den) and
// r_g the imputed BHAR of group g. Every input comes from the published report
// (GET /api/research == research_2016_2022.json, copied from
// docs/t4b_empirical_results_2016_2022.md); tests/test_research_shumway.py checks that the
// published values the slider shows (S0, S1b, S2, S3) are reproduced to the hundredth. Pure functions.

export const GROUPS = ["near_non_ma", "near_ma", "late_non_ma", "late_ma", "unknown_timing"];
export const NON_MA = ["near_non_ma", "late_non_ma", "unknown_timing"]; // unknown follows late

/** Effective (investable) missing events per group: price >= US$ 2 count x ADDV pass rate. */
export function effectiveCounts(survival) {
  const rate = survival.addv_pass_rate.num / survival.addv_pass_rate.den;
  return Object.fromEntries(survival.groups.map((g) => [g.group, g.price_ge_2 * rate]));
}

/** Observed sample of horizon h: n and mean BHAR (fraction) of the s0_observed_only row. */
export function observed(survival, h) {
  const s0 = survival.bounds.find((b) => b.h === h && b.scenario === "s0_observed_only");
  if (!s0) throw new Error(`no s0_observed_only row for H=${h}`);
  return { n: s0.observed, mean: Number.parseFloat(s0.bhar_mean) / 100 };
}

/** quant/survival_bounds.bounds() for one scenario {group: imputed BHAR (fraction)}. */
export function combinedBhar(n, mean, eff, imputation) {
  let nAdd = 0, sAdd = 0;
  for (const [g, r] of Object.entries(imputation)) {
    const c = eff[g] || 0;
    nAdd += c;
    sAdd += c * r;
  }
  const tot = n + nAdd;
  return tot ? (n * mean + sAdd) / tot : Number.NaN;
}

/** Slider scenario: imputed return r for every non-M&A missing event, M&A at 0 %. r = -0.30
 * is the report's S2 (and S3, which differs only on near non-M&A events, none investable);
 * r = 0 is S1b for the same reason. */
export const sliderImputation = (r) => ({
  near_non_ma: r, near_ma: 0, late_non_ma: r, late_ma: 0, unknown_timing: r,
});

/** Imputed non-M&A return at which the adjusted mean BHAR crosses zero (null if none). */
export function zeroCrossing(n, mean, eff) {
  const nonMa = NON_MA.reduce((a, g) => a + (eff[g] || 0), 0);
  return nonMa > 0 ? -(n * mean) / nonMa : null;
}
