"""Shared inference helpers for T4b (protocol §5 + Amendment 03c).

- ``ols_cluster``: OLS with one- or two-way clustered errors (Cameron, Gelbach & Miller 2011;
  Petersen 2009): V = V_a + V_b - V_ab, each with the CGM small-sample factor
  G/(G-1) * (N-1)/(N-K); a non-PSD sum is fixed by clipping negative eigenvalues to zero.
  p-values use a t distribution with min(G) - 1 degrees of freedom.
- ``cluster_bootstrap_ci``: percentile CI of the mean, resampling whole clusters (issuers).
- ``benjamini_hochberg`` / ``holm``: adjusted p-values (q-values / FWER-adjusted).
- ``sign_flip_pvalue``: two-sided permutation test of a mean difference by random sign flips.
- ``deflated_sharpe``: Bailey & Lopez de Prado (2014) DSR.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats

SEED = 20261201
EULER_GAMMA = 0.5772156649015329


@dataclass
class OLSResult:
    names: list[str]
    beta: np.ndarray
    se: np.ndarray
    t: np.ndarray
    p: np.ndarray
    se_naive: np.ndarray
    nobs: int
    n_clusters: tuple[int, ...]
    df: int
    r2: float

    def coef(self, name: str) -> dict[str, float]:
        i = self.names.index(name)
        return {"beta": float(self.beta[i]), "se": float(self.se[i]), "t": float(self.t[i]),
                "p": float(self.p[i]), "se_naive": float(self.se_naive[i])}


def _codes(g: Sequence[Any]) -> tuple[np.ndarray, int]:
    _, inv = np.unique(np.asarray(g, dtype=object).astype(str), return_inverse=True)
    return inv, int(inv.max()) + 1 if len(inv) else 0


def _meat(xe: np.ndarray, codes: np.ndarray, g: int, n: int, k: int) -> np.ndarray:
    scores = np.zeros((g, xe.shape[1]))
    np.add.at(scores, codes, xe)
    c = (g / (g - 1)) * ((n - 1) / (n - k)) if g > 1 and n > k else 1.0
    return c * scores.T @ scores


def ols_cluster(y: Sequence[float], X: np.ndarray, names: list[str],
                groups: Sequence[Sequence[Any]]) -> OLSResult:
    """OLS of y on X (X must already contain the constant) with 1 or 2 cluster dimensions."""
    yv = np.asarray(y, dtype=float)
    Xv = np.asarray(X, dtype=float)
    n, k = Xv.shape
    if n <= k:
        raise ValueError(f"not enough observations: n={n}, k={k}")
    bread = np.linalg.pinv(Xv.T @ Xv)
    beta = bread @ Xv.T @ yv
    e = yv - Xv @ beta
    xe = Xv * e[:, None]
    sigma2 = float(e @ e) / (n - k)
    se_naive = np.sqrt(np.clip(np.diag(bread) * sigma2, 0, None))
    if len(groups) not in (1, 2):
        raise ValueError("one or two cluster dimensions")
    coded = [_codes(g) for g in groups]
    meat = sum(_meat(xe, c, g, n, k) for c, g in coded)
    if len(groups) == 2:
        pair = [f"{a}|{b}" for a, b in zip(groups[0], groups[1], strict=True)]
        c12, g12 = _codes(pair)
        meat = meat - _meat(xe, c12, g12, n, k)
    V = bread @ meat @ bread
    w, vecs = np.linalg.eigh((V + V.T) / 2)
    if (w < 0).any():  # CGM eigenvalue fix
        V = vecs @ np.diag(np.clip(w, 0, None)) @ vecs.T
    se = np.sqrt(np.clip(np.diag(V), 0, None))
    n_cl = tuple(g for _, g in coded)
    df = max(min(n_cl) - 1, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(se > 0, beta / se, np.nan)
    p = 2 * stats.t.sf(np.abs(t), df)
    tss = float(((yv - yv.mean()) ** 2).sum())
    r2 = 1 - float(e @ e) / tss if tss > 0 else float("nan")
    return OLSResult(names, beta, se, t, p, se_naive, n, n_cl, df, r2)


def mean_test(values: Sequence[float], g1: Sequence[Any], g2: Sequence[Any]
              ) -> dict[str, float]:
    """Mean with a two-way clustered t (regression on a constant)."""
    v = np.asarray(values, dtype=float)
    if len(v) < 3:
        return {"mean": float(v.mean()) if len(v) else float("nan"), "t": float("nan"),
                "p": float("nan"), "se": float("nan")}
    r = ols_cluster(v, np.ones((len(v), 1)), ["const"], [g1, g2])
    c = r.coef("const")
    return {"mean": c["beta"], "t": c["t"], "p": c["p"], "se": c["se"]}


def cluster_bootstrap_ci(values: Sequence[float], clusters: Sequence[Any], *,
                         reps: int = 2000, alpha: float = 0.05, seed: int = SEED
                         ) -> tuple[float, float]:
    v = np.asarray(values, dtype=float)
    if len(v) < 2:
        return (float("nan"), float("nan"))
    codes, g = _codes(clusters)
    sums = np.bincount(codes, weights=v, minlength=g)
    cnts = np.bincount(codes, minlength=g).astype(float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, g, size=(reps, g))
    means = sums[draws].sum(axis=1) / cnts[draws].sum(axis=1)
    lo, hi = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return (float(lo), float(hi))


def benjamini_hochberg(pvals: Sequence[float]) -> list[float]:
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    if m == 0:
        return []
    order = np.argsort(p)
    ranked = p[order] * m / np.arange(1, m + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.clip(q, 0, 1)
    return out.tolist()


def holm(pvals: Sequence[float]) -> list[float]:
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    order = np.argsort(p)
    adj = np.maximum.accumulate(p[order] * (m - np.arange(m)))
    out = np.empty(m)
    out[order] = np.clip(adj, 0, 1)
    return out.tolist()


def sign_flip_pvalue(diffs: Sequence[float], *, reps: int = 10_000, seed: int = SEED
                     ) -> float:
    d = np.asarray(diffs, dtype=float)
    if len(d) < 2:
        return float("nan")
    obs = abs(d.mean())
    rng = np.random.default_rng(seed)
    signs = rng.choice([-1.0, 1.0], size=(reps, len(d)))
    perm = np.abs((signs * d).mean(axis=1))
    return float((1 + (perm >= obs - 1e-15).sum()) / (reps + 1))


def wilcoxon_pvalue(diffs: Sequence[float]) -> float:
    d = np.asarray(diffs, dtype=float)
    d = d[d != 0]
    if len(d) < 2:
        return float("nan")
    return float(stats.wilcoxon(d).pvalue)


def sharpe(daily: Sequence[float]) -> float:
    """Per-period Sharpe (not annualized) of a series of daily excess returns."""
    r = np.asarray(daily, dtype=float)
    if len(r) < 2 or r.std(ddof=1) == 0:
        return float("nan")
    return float(r.mean() / r.std(ddof=1))


def deflated_sharpe(daily_excess: Sequence[float], n_trials: int, sr_var_trials: float
                    ) -> dict[str, float]:
    """DSR: P[true SR > SR0] where SR0 is the expected max SR of n_trials null strategies with
    cross-trial SR variance ``sr_var_trials`` (per-period units)."""
    r = np.asarray(daily_excess, dtype=float)
    t = len(r)
    sr = sharpe(r)
    if t < 3 or math.isnan(sr) or n_trials < 2 or not sr_var_trials > 0:
        return {"sr": sr, "sr0": float("nan"), "dsr": float("nan")}
    z = stats.norm.ppf
    sr0 = math.sqrt(sr_var_trials) * ((1 - EULER_GAMMA) * z(1 - 1 / n_trials)
                                      + EULER_GAMMA * z(1 - 1 / (n_trials * math.e)))
    skew = float(stats.skew(r))
    kurt = float(stats.kurtosis(r, fisher=False))
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr**2
    dsr = float(stats.norm.cdf((sr - sr0) * math.sqrt(t - 1) / math.sqrt(denom))) \
        if denom > 0 else float("nan")
    return {"sr": sr, "sr0": sr0, "dsr": dsr}
