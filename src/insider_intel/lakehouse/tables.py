"""Flattening of parsed filings into the 5 lakehouse tables + Parquet I/O.

Explicit schemas (never inferred) so that empty partitions and all-null columns keep their
types. Amounts are stored twice: ``<col>`` as Float64 for analytics and ``<col>_exact`` as
the exact as-filed decimal string (Parquet decimals need a fixed scale; filings do not have
one). Columns are named unambiguously, e.g. ``filing_aff_10b5_one`` (XML checkbox, table
``filings``) vs ``tx_fn_mentions_10b5_1`` (footnote mention, table ``nonderiv_transactions``).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl

from insider_intel.parsers.form4 import DerivTransaction, Form4Filing, NonDerivTransaction
from insider_intel.parsers.quality import QualityEvent

TABLES = ("filings", "owners", "nonderiv_transactions", "deriv_transactions", "quality_events")

S, B, I32, F64, D = pl.Utf8, pl.Boolean, pl.Int32, pl.Float64, pl.Date
LS = pl.List(pl.Utf8)

_KEYS = {"quarter": S, "accession_number": S}

SCHEMAS: dict[str, dict[str, pl.DataType]] = {
    "filings": {
        **_KEYS, "sgml_accession_number": S, "source_url": S, "raw_path": S,
        "parser_version": S, "xml_ok": B,
        "document_type": S, "conformed_submission_type": S, "schema_version": S,
        "period_of_report": D, "date_of_original_submission": D, "filed_as_of_date": D,
        "conformed_period_of_report": D, "issuer_cik": S, "issuer_name": S,
        "issuer_trading_symbol": S, "not_subject_sec16": B, "filing_aff_10b5_one": B,
        "filing_aff_10b5_one_raw": S, "filing_aff_10b5_one_present": B,
        "regulatory_regime": S, "remarks": S, "acceptance_datetime_raw": S,
        "acceptance_datetime_utc": pl.Datetime("us", "UTC"), "acceptance_datetime_et": S,
        "acceptance_date_et": D, "acceptance_time_et": pl.Time,
        "is_after_market_close_et": B, "sec_file_numbers": LS,
        "is_investment_company_or_bdc": B, "filing_reference_date": D,
        "filing_role_bucket": S, "n_owners": I32, "n_nonderiv_transactions": I32,
        "n_deriv_transactions": I32, "n_nonderiv_holdings": I32, "n_deriv_holdings": I32,
        "n_footnotes": I32, "n_quality_events": I32, "footnotes_json": S,
    },
    "owners": {
        **_KEYS, "owner_index": I32, "owner_cik": S, "owner_name": S, "is_director": B,
        "is_officer": B, "is_ten_percent_owner": B, "is_other": B, "officer_title": S,
        "other_text": S, "owner_role_bucket": S,
    },
    "nonderiv_transactions": {
        **_KEYS, "issuer_cik": S, "line_number": I32, "security_title": S,
        "transaction_date": D, "deemed_execution_date": D, "transaction_form_type": S,
        "transaction_code": S, "equity_swap_involved": B, "timeliness": S,
        "shares": F64, "shares_exact": S, "price_per_share": F64, "price_per_share_exact": S,
        "acquired_disposed_code": S, "shares_owned_following": F64,
        "shares_owned_following_exact": S, "value_owned_following": F64,
        "value_owned_following_exact": S, "direct_or_indirect": S, "nature_of_ownership": S,
        "footnote_ids": LS, "footnote_texts": LS, "transaction_footnote_ids": LS,
        "transaction_footnote_texts": LS, "post_holding_footnote_ids": LS,
        "post_holding_footnote_texts": LS,
        "is_acquisition": B, "has_valid_positive_price": B, "has_valid_positive_shares": B,
        "filing_lag_days": I32, "is_late_filing_gt_365d": B,
        "is_investment_company_or_bdc": B, "filing_role_bucket": S,
        "shares_ratio_post": F64, "is_initial_position": B, "is_fractional_shares": B,
        "tx_fn_mentions_10b5_1": B, "fn_mentions_weighted_avg": B,
        "price_range_low": F64, "price_range_high": F64,
        "fn_mentions_private_placement_or_offering": B, "fn_mentions_automated_plan": B,
        "fn_mentions_no_discretion": B, "fn_mentions_units_or_nav": B,
        "fn_mentions_amendment_reason": B, "fn_rules_version": S, "fn_evidence_json": S,
    },
    "deriv_transactions": {
        **_KEYS, "issuer_cik": S, "line_number": I32, "security_title": S,
        "conversion_or_exercise_price": F64, "conversion_or_exercise_price_exact": S,
        "transaction_date": D, "deemed_execution_date": D, "transaction_form_type": S,
        "transaction_code": S, "equity_swap_involved": B, "timeliness": S,
        "shares": F64, "shares_exact": S, "transaction_total_value": F64,
        "transaction_total_value_exact": S, "price_per_share": F64, "price_per_share_exact": S,
        "acquired_disposed_code": S, "exercise_date": D, "expiration_date": D,
        "underlying_security_title": S, "underlying_security_shares": F64,
        "underlying_security_shares_exact": S, "underlying_security_value": F64,
        "underlying_security_value_exact": S, "shares_owned_following": F64,
        "shares_owned_following_exact": S, "value_owned_following": F64,
        "value_owned_following_exact": S, "direct_or_indirect": S, "nature_of_ownership": S,
        "footnote_ids": LS, "footnote_texts": LS, "transaction_footnote_ids": LS,
        "post_holding_footnote_ids": LS,
    },
    "quality_events": {
        **_KEYS, "source": S, "severity": S, "code": S, "field": S, "message": S,
    },
}


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


def _x(d: Decimal | None) -> str | None:
    return None if d is None else str(d)


def _amounts(t: Any, names: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n in names:
        v = getattr(t, n)
        out[n], out[f"{n}_exact"] = _f(v), _x(v)
    return out


def filing_rows(
    f: Form4Filing, quarter: str, source_url: str, raw_path: str, accession: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """``accession`` = key from the discovery index (falls back to the SGML header value).

    Every row of every table is keyed by the same accession so a filing whose SGML header
    disagrees with the index (recorded as ``accession_mismatch``) stays joinable.
    """
    m = f.filing
    acc = accession or m.accession_number
    keys = {"quarter": quarter, "accession_number": acc}
    et = m.acceptance_datetime_et
    filings = [{
        **keys, "sgml_accession_number": m.accession_number,
        "source_url": source_url, "raw_path": raw_path,
        "parser_version": m.parser_version, "xml_ok": f.xml_ok,
        "document_type": m.document_type, "conformed_submission_type": m.conformed_submission_type,
        "schema_version": m.schema_version, "period_of_report": m.period_of_report,
        "date_of_original_submission": m.date_of_original_submission,
        "filed_as_of_date": m.filed_as_of_date,
        "conformed_period_of_report": m.conformed_period_of_report,
        "issuer_cik": m.issuer_cik, "issuer_name": m.issuer_name,
        "issuer_trading_symbol": m.issuer_trading_symbol,
        "not_subject_sec16": m.not_subject_sec16,
        "filing_aff_10b5_one": m.filing_aff_10b5_one,
        "filing_aff_10b5_one_raw": m.aff_10b5_one_raw,
        "filing_aff_10b5_one_present": m.aff_10b5_one_present,
        "regulatory_regime": m.regulatory_regime, "remarks": m.remarks,
        "acceptance_datetime_raw": m.acceptance_datetime_raw,
        "acceptance_datetime_utc": m.acceptance_datetime_utc,
        "acceptance_datetime_et": et.isoformat() if et else None,
        "acceptance_date_et": et.date() if et else None,
        "acceptance_time_et": et.time().replace(tzinfo=None) if et else None,
        "is_after_market_close_et": m.is_after_market_close_et,
        "sec_file_numbers": list(m.sec_file_numbers),
        "is_investment_company_or_bdc": m.is_investment_company_or_bdc,
        "filing_reference_date": m.filing_reference_date,
        "filing_role_bucket": m.filing_role_bucket, "n_owners": m.n_owners,
        "n_nonderiv_transactions": len(f.nonderiv_transactions),
        "n_deriv_transactions": len(f.deriv_transactions),
        "n_nonderiv_holdings": m.n_nonderiv_holdings, "n_deriv_holdings": m.n_deriv_holdings,
        "n_footnotes": len(m.footnotes), "n_quality_events": len(f.quality_events),
        "footnotes_json": json.dumps(m.footnotes, ensure_ascii=False),
    }]
    owners = [{
        **keys, "owner_index": o.owner_index, "owner_cik": o.owner_cik,
        "owner_name": o.owner_name, "is_director": o.is_director, "is_officer": o.is_officer,
        "is_ten_percent_owner": o.is_ten_percent_owner, "is_other": o.is_other,
        "officer_title": o.officer_title, "other_text": o.other_text,
        "owner_role_bucket": o.owner_role_bucket,
    } for o in f.owners]
    nd = [_nonderiv_row(t, keys, m.issuer_cik) for t in f.nonderiv_transactions]
    dv = [_deriv_row(t, keys, m.issuer_cik) for t in f.deriv_transactions]
    qe = [event_row(e, quarter, acc, "parser") for e in f.quality_events]
    for r in qe:
        r["accession_number"] = acc
    return {"filings": filings, "owners": owners, "nonderiv_transactions": nd,
            "deriv_transactions": dv, "quality_events": qe}


def _common_tx(t: NonDerivTransaction | DerivTransaction) -> dict[str, Any]:
    return {
        "line_number": t.line_number, "security_title": t.security_title,
        "transaction_date": t.transaction_date, "deemed_execution_date": t.deemed_execution_date,
        "transaction_form_type": t.transaction_form_type, "transaction_code": t.transaction_code,
        "equity_swap_involved": t.equity_swap_involved, "timeliness": t.timeliness,
        "acquired_disposed_code": t.acquired_disposed_code,
        "direct_or_indirect": t.direct_or_indirect, "nature_of_ownership": t.nature_of_ownership,
        "footnote_ids": t.footnote_ids, "footnote_texts": t.footnote_texts,
        "transaction_footnote_ids": t.transaction_footnote_ids,
        "post_holding_footnote_ids": t.post_holding_footnote_ids,
    }


def _nonderiv_row(t: NonDerivTransaction, keys: dict, issuer_cik: str | None) -> dict:
    fl = t.flags
    return {
        **keys, "issuer_cik": issuer_cik, **_common_tx(t),
        **_amounts(t, ("shares", "price_per_share", "shares_owned_following",
                       "value_owned_following")),
        "transaction_footnote_texts": t.transaction_footnote_texts,
        "post_holding_footnote_texts": t.post_holding_footnote_texts,
        "is_acquisition": t.is_acquisition,
        "has_valid_positive_price": t.has_valid_positive_price,
        "has_valid_positive_shares": t.has_valid_positive_shares,
        "filing_lag_days": t.filing_lag_days, "is_late_filing_gt_365d": t.is_late_filing_gt_365d,
        "is_investment_company_or_bdc": t.is_investment_company_or_bdc,
        "filing_role_bucket": t.filing_role_bucket, "shares_ratio_post": t.shares_ratio_post,
        "is_initial_position": t.is_initial_position,
        "is_fractional_shares": t.is_fractional_shares,
        "tx_fn_mentions_10b5_1": t.tx_fn_mentions_10b5_1,
        "fn_mentions_weighted_avg": fl.fn_mentions_weighted_avg,
        "price_range_low": _f(fl.price_range_low), "price_range_high": _f(fl.price_range_high),
        "fn_mentions_private_placement_or_offering": fl.fn_mentions_private_placement_or_offering,
        "fn_mentions_automated_plan": fl.fn_mentions_automated_plan,
        "fn_mentions_no_discretion": fl.fn_mentions_no_discretion,
        "fn_mentions_units_or_nav": fl.fn_mentions_units_or_nav,
        "fn_mentions_amendment_reason": fl.fn_mentions_amendment_reason,
        "fn_rules_version": fl.rules_version,
        "fn_evidence_json": json.dumps([asdict(e) for e in fl.evidence], ensure_ascii=False),
    }


def _deriv_row(t: DerivTransaction, keys: dict, issuer_cik: str | None) -> dict:
    return {
        **keys, "issuer_cik": issuer_cik, **_common_tx(t),
        **_amounts(t, ("conversion_or_exercise_price", "shares", "transaction_total_value",
                       "price_per_share", "underlying_security_shares",
                       "underlying_security_value", "shares_owned_following",
                       "value_owned_following")),
        "exercise_date": t.exercise_date, "expiration_date": t.expiration_date,
        "underlying_security_title": t.underlying_security_title,
    }


def event_row(e: QualityEvent, quarter: str, accession: str | None, source: str) -> dict:
    return {"quarter": quarter, "accession_number": e.accession_number or accession,
            "source": source, "severity": e.severity, "code": e.code, "field": e.field,
            "message": e.message}


def to_frame(table: str, rows: list[dict[str, Any]]) -> pl.DataFrame:
    schema = SCHEMAS[table]
    if not rows:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame([{k: r.get(k) for k in schema} for r in rows], schema=schema)


def partition_path(root: Path, table: str, quarter: str) -> Path:
    return root / table / f"quarter={quarter}" / "data.parquet"


def write_partition(root: Path, table: str, quarter: str, rows: list[dict[str, Any]]) -> Path:
    """Atomic (tmp + replace) overwrite of one quarter partition; data is rebuilt from cache."""
    path = partition_path(root, table, quarter)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    df = to_frame(table, rows).drop("quarter")  # quarter lives in the hive path
    df.write_parquet(tmp, compression="zstd", statistics=True)
    tmp.replace(path)
    return path
