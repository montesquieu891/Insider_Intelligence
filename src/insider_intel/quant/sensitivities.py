"""Frozen sensitivities and multiple-testing control (protocol §1.4, §5.3 + Amendment 03c.5).

Only the pre-registered cuts are built; no new cut is explored.

Secondary family (Benjamini-Hochberg, FDR 5 %), 10 tests:
  H2 (is_cluster in the incremental regression) and H3 (has_c_level within M1 = C-level
  vs. directors only), each at H in {20, 60}; S1-S3 (EW 7-factor CTPR alpha) at H in {20, 60}.
Outside the family (raw p; an extended-family q is shown only as information):
  price >= US$ 5 (universe robustness check, §3) and year stability (each sample year vs. the
  first one; pilot = 2019 vs. 2022, Amendment 03d.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import polars as pl

from insider_intel.quant import inference as inf

SENS_SCENARIOS = {"s1_mat_b": "sens_mat_b", "s2_with_identical": "sens_with_identical",
                  "s3_2plus": "sens_2plus"}


def subsets(primary: pl.DataFrame, sens: pl.DataFrame,
            years: Sequence[int] = (2019, 2022)) -> dict[str, pl.DataFrame]:
    """Investable event sets used in T4b (each already restricted to is_investable_primary)."""
    p = primary.filter(pl.col("is_investable_primary"))
    s = sens.filter(pl.col("is_investable_primary"))
    out = {"primary": p}
    for k, sc in SENS_SCENARIOS.items():
        out[k] = s.filter(pl.col("scenario") == sc)
    out["price_ge_5"] = p.filter(pl.col("price_ge_5"))
    for y in sorted(years):
        out[f"year_{y}"] = p.filter(pl.col("event_year") == y)
    out["h3_c_level"] = p.filter(pl.col("has_c_level"))
    out["h3_directors_only"] = p.filter(pl.col("only_directors"))
    return out


def family_table(tests: Sequence[dict[str, Any]]) -> pl.DataFrame:
    """tests: dicts with test_id, family ('secondary' | 'outside'), p_raw (+ any extra)."""
    df = pl.DataFrame(tests)
    sec = df.filter(pl.col("family") == "secondary")
    q_sec = dict(zip(sec["test_id"].to_list(), inf.benjamini_hochberg(sec["p_raw"].to_list()),
                     strict=True))
    q_ext = dict(zip(df["test_id"].to_list(), inf.benjamini_hochberg(df["p_raw"].to_list()),
                     strict=True))
    return df.with_columns(
        pl.col("test_id").replace_strict(q_sec, default=None, return_dtype=pl.Float64)
        .alias("q_bh_secondary"),
        pl.col("test_id").replace_strict(q_ext, return_dtype=pl.Float64)
        .alias("q_bh_extended_info"),
    )
