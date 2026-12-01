"""Golden Set tests for the Form 4 / 4A parser. Fully offline (data/golden/ only)."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from insider_intel.parsers.footnote_flags import compute_flags, extract_price_range
from insider_intel.parsers.form4 import normalize_bool, parse_submission, role_bucket
from insider_intel.parsers.sgml import parse_acceptance, parse_sgml
from insider_intel.quality import reconcile_golden as rg

CASES = rg.load_cases()
CASES_BY_ACC = {c["accession_number"]: c for c in CASES}
DERA = json.loads(rg.DERA_ROWS_PATH.read_text(encoding="utf-8"))
MANIFEST = {m["accession_number"]: m for m in json.loads(
    rg.MANIFEST_PATH.read_text(encoding="utf-8"))}
IDS = [c["accession_number"] for c in CASES]

JOINT_7 = "0000950170-24-070639"
AMEND_4A = "0001104659-19-019002"
CASE_G_PRICE_NULL = "0001437749-19-011246"
CASE_H_PRICE_ZERO_IN_DERA = "0000902664-19-002888"
CASE_I_CODE_D = "0001209191-19-026088"
CASE_J_LATE = "0001628280-24-014877"
CASE_K_HYSTER = "0001127602-19-022773"
CASE_L_DERIV = "0000899243-19-011176"
REAL_PRICE_ZERO = "0000919574-19-002762"


@pytest.fixture(scope="module")
def parsed() -> dict:
    return {c["accession_number"]: rg.parse_case(c) for c in CASES}


def codes(f) -> list[str]:
    return [e.code for e in f.quality_events]


# ----------------------------------------------------------------------------
# Golden Set integrity + full offline parsing
# ----------------------------------------------------------------------------


def test_golden_set_size_and_files() -> None:
    assert len(CASES) == 32
    assert len(set(IDS)) == 32
    for c in CASES:
        assert (rg.PROJECT_ROOT / c["golden_file"]).is_file()
    cases = {c["case"][:2] for c in CASES}
    assert {"a)", "b)", "c)", "d)", "e)", "f)", "g)", "h)", "i)", "j)", "k)", "l)"} <= cases


@pytest.mark.parametrize("acc", IDS)
def test_every_golden_filing_parses_offline(parsed, acc) -> None:
    f = parsed[acc]
    m = f.filing
    assert f.xml_ok
    assert m.accession_number == acc
    assert m.document_type in {"4", "4/A"}
    assert m.conformed_submission_type == m.document_type
    assert m.acceptance_datetime_et is not None and m.acceptance_datetime_utc is not None
    assert m.acceptance_datetime_et.tzinfo is not None
    assert m.issuer_cik is not None and len(m.issuer_cik) == 10
    assert f.owners and all(o.owner_cik and len(o.owner_cik) == 10 for o in f.owners)
    assert not [e for e in f.quality_events if e.severity == "error"]


@pytest.mark.parametrize("acc", IDS)
def test_manifest_snapshot_is_reproduced(parsed, acc) -> None:
    """golden_manifest.json is a regression fixture: parser output must not drift."""
    assert rg.snapshot(CASES_BY_ACC[acc], parsed[acc]) == MANIFEST[acc]


# ----------------------------------------------------------------------------
# Reconciliation against DERA
# ----------------------------------------------------------------------------


@pytest.mark.parametrize("acc", IDS)
def test_counts_and_aff10b5one_reconcile_with_dera(parsed, acc) -> None:
    f, d = parsed[acc], DERA[acc]
    assert len(f.owners) == len(d["REPORTINGOWNER"])
    assert len(f.nonderiv_transactions) == len(d["NONDERIV_TRANS"])
    assert len(f.deriv_transactions) == len(d["DERIV_TRANS"])
    assert len(f.filing.footnotes) == len(d["FOOTNOTES"])
    sub = d["SUBMISSION"][0]
    if "AFF10B5ONE" in sub:
        assert f.filing.aff_10b5_one == normalize_bool(sub["AFF10B5ONE"])[0]
    else:
        assert f.filing.aff_10b5_one is None and not f.filing.aff_10b5_one_present


def test_every_reconciliation_mismatch_is_an_explained_dera_bug(parsed) -> None:
    comps = [c for acc in IDS
             for c in rg.reconcile_filing(parsed[acc], DERA[acc], CASES_BY_ACC[acc]["quarter"])]
    mismatches = [c for c in comps if c.status == "mismatch"]
    assert mismatches, "expected the known DERA flattening bugs to surface"
    assert all("DERA bug" in c.note for c in mismatches), [
        (c.accession_number, c.field, c.parser_value, c.dera_value) for c in mismatches
        if "DERA bug" not in c.note]
    rounded = [c for c in comps if c.status == "dera_rounded"]
    for c in rounded:
        assert Decimal(c.parser_value).quantize(Decimal("0.01")) != Decimal(c.parser_value)


def test_dera_relationship_bug_detected_by_substring() -> None:
    assert rg.dera_relationship_flags("DirectorOther") == {
        "Director": True, "Officer": False, "TenPercentOwner": False, "Other": True}
    flags = {"Director": True, "Officer": False, "TenPercentOwner": False, "Other": True}
    assert rg.cmp_relationship(flags, "DirectorOther")[0] == "normalized"
    assert rg.cmp_relationship(flags, "Director,Other")[0] == "exact"
    assert rg.cmp_relationship(flags, "Director")[0] == "mismatch"


def test_dera_owner_flag_compaction_bug_vs_xml(parsed) -> None:
    f = parsed["0001437749-24-011739"]
    by_cik = {o.owner_cik: o for o in f.owners}
    assert by_cik["0001207097"].owner_role_bucket == "officer_director"
    assert by_cik["0001056823"].owner_role_bucket == "ten_percent_only"
    rows = {r["RPTOWNERCIK"]: r["RPTOWNER_RELATIONSHIP"]
            for r in DERA["0001437749-24-011739"]["REPORTINGOWNER"]}
    assert rows == {"0001207097": "Director,TenPercentOwner", "0001056823": None}


def test_dera_rounding_hides_sub_cent_price(parsed) -> None:
    f = parsed[CASE_H_PRICE_ZERO_IN_DERA]
    (tx,) = f.nonderiv_transactions
    assert tx.price_per_share == Decimal("0.001")
    assert tx.has_valid_positive_price is True
    assert DERA[CASE_H_PRICE_ZERO_IN_DERA]["NONDERIV_TRANS"][0]["TRANS_PRICEPERSHARE"] == "0.0"
    assert rg.cmp_dec(tx.price_per_share, "0.0")[0] == "dera_rounded"
    assert "p_price_zero" not in codes(f)


def test_dera_csv_quoting_is_normalized() -> None:
    assert rg.cmp_str('a "b" c', '"a ""b"" c"')[0] == "normalized"
    assert rg.cmp_dec(Decimal("25000"), "25000.0")[0] == "normalized"
    assert rg.cmp_dec(Decimal("8.2992"), "8.3")[0] == "dera_rounded"
    assert rg.cmp_dec(Decimal("8.2992"), "9.3")[0] == "mismatch"


# ----------------------------------------------------------------------------
# Explicit edge cases on real filings
# ----------------------------------------------------------------------------


def test_joint_filing_seven_owners_bdc(parsed) -> None:
    f = parsed[JOINT_7]
    assert len(f.owners) == 7
    assert len({o.owner_cik for o in f.owners}) == 7
    assert all(o.owner_role_bucket == "ten_percent_only" for o in f.owners)
    assert all(o.is_ten_percent_owner is True and o.is_director is False for o in f.owners)
    assert "0000908724" in {o.owner_cik for o in f.owners}  # DELL MICHAEL S
    assert f.filing.filing_role_bucket == "ten_percent_only"
    assert f.filing.sec_file_numbers == ["814-01481"]
    assert f.filing.is_investment_company_or_bdc is True
    assert all(t.is_investment_company_or_bdc for t in f.nonderiv_transactions)
    assert f.filing.aff_10b5_one is False and f.filing.aff_10b5_one_raw == "false"
    assert all(t.flags.fn_mentions_private_placement_or_offering
               for t in f.nonderiv_transactions)


def test_form4a_with_remarks(parsed) -> None:
    f = parsed[AMEND_4A]
    m = f.filing
    assert m.document_type == "4/A"
    assert m.date_of_original_submission == date(2019, 3, 26)
    assert m.remarks.startswith("*This Amended Form 4 is being filed solely to correct")
    assert m.acceptance_datetime_raw == "20190401170234"
    assert m.acceptance_datetime_et.isoformat() == "2019-04-01T17:02:34-04:00"
    assert m.acceptance_datetime_utc.isoformat() == "2019-04-01T21:02:34+00:00"
    assert m.is_after_market_close_et is True
    assert m.regulatory_regime == "pre_2023_04" and m.aff_10b5_one is None
    (o,) = f.owners
    assert (o.is_director, o.is_officer, o.is_ten_percent_owner, o.is_other) == (
        True, True, False, False)  # raw literals '1'/'1'/'0'/'0'
    assert o.officer_title == "Chief Executive Officer"
    (tx,) = f.nonderiv_transactions
    assert tx.flags.fn_mentions_amendment_reason is True
    assert m.remarks in tx.flags.amendment_reason_texts
    assert tx.flags.fn_mentions_weighted_avg is True
    assert (tx.flags.price_range_low, tx.flags.price_range_high) == (
        Decimal("1.51"), Decimal("1.55"))
    assert tx.footnote_ids == ["F1"]
    assert tx.footnote_refs == [("transactionPricePerShare", "F1")]


def test_p_price_null_with_price_footnote(parsed) -> None:
    f = parsed[CASE_G_PRICE_NULL]
    (tx,) = f.nonderiv_transactions
    assert tx.transaction_code == "P" and tx.price_per_share is None
    assert tx.has_valid_positive_price is False and tx.has_valid_positive_shares is True
    assert ("transactionPricePerShare", "F1") in tx.footnote_refs
    assert "$0.25 per Unit" in tx.footnote_texts[0]
    ev = [e for e in f.quality_events if e.code == "p_price_null"]
    assert len(ev) == 1 and "price footnote present" in ev[0].message
    (dtx,) = f.deriv_transactions  # the Unit's warrant, strictly separate
    assert dtx.security_title and "Warrant" in dtx.security_title


def test_p_price_zero_real_filing(parsed) -> None:
    f = parsed[REAL_PRICE_ZERO]
    zero = [t for t in f.nonderiv_transactions if t.price_per_share == 0]
    assert [t.line_number for t in zero] == [2, 4]
    assert all(not t.has_valid_positive_price for t in zero)
    assert codes(f).count("p_price_zero") == 2


def test_p_with_disposition_code(parsed) -> None:
    f = parsed[CASE_I_CODE_D]
    (tx,) = f.nonderiv_transactions
    assert tx.transaction_code == "P" and tx.acquired_disposed_code == "D"
    assert tx.is_acquisition is False
    assert tx.is_initial_position is False
    assert "p_not_acquisition" in codes(f)


def test_trans_date_more_than_two_years_before_filing(parsed) -> None:
    f = parsed[CASE_J_LATE]
    (tx,) = f.nonderiv_transactions
    assert tx.transaction_date == date(2020, 3, 10)
    assert tx.filing_lag_days == 1486
    assert tx.is_late_filing_gt_365d is True
    assert "late_filing_gt_365d" in codes(f)


def test_hyster_yale_other_only_10b5_1(parsed) -> None:
    f = parsed[CASE_K_HYSTER]
    assert f.filing.issuer_cik == "0001173514"
    assert f.filing.filing_role_bucket == "other_only"
    p = [t for t in f.nonderiv_transactions if t.transaction_code == "P"]
    assert len(p) == 10
    assert all(t.flags.fn_mentions_10b5_1 for t in p)
    assert all(t.filing_role_bucket == "other_only" for t in p)


def test_derivative_transactions_strictly_separate(parsed) -> None:
    f = parsed[CASE_L_DERIV]
    assert len(f.nonderiv_transactions) == 3 and len(f.deriv_transactions) == 1
    (d,) = f.deriv_transactions
    row = DERA[CASE_L_DERIV]["DERIV_TRANS"][0]
    assert d.transaction_code == row["TRANS_CODE"]
    assert d.shares == Decimal(row["TRANS_SHARES"])
    assert d.underlying_security_title == row["UNDLYNG_SEC_TITLE"]
    assert not hasattr(d, "shares_ratio_post")  # hygiene metrics are non-derivative only


def test_bdc_and_investment_company_detection(parsed) -> None:
    bdc = {a for a, f in parsed.items() if f.filing.is_investment_company_or_bdc}
    assert bdc == {"0001638397-24-000006", JOINT_7, "0001415889-24-015531",
                   "0001839544-24-000028"}
    assert parsed["0001415889-24-015531"].filing.sec_file_numbers == ["811-23863"]


def test_shares_ratio_post(parsed) -> None:
    (tx,) = parsed[CASE_G_PRICE_NULL].nonderiv_transactions
    assert tx.shares_ratio_post == pytest.approx(200000 / 1307770)
    assert tx.is_initial_position is False


def test_date_with_timezone_suffix(parsed) -> None:
    f = parsed["0001640334-19-000758"]
    assert f.filing.period_of_report == date(2019, 5, 2)
    assert codes(f).count("date_with_suffix") == 2


# ----------------------------------------------------------------------------
# Booleans, html.unescape, flags, SGML: unit tests
# ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "value", "unexpected"),
    [("1", True, False), ("true", True, False), ("TRUE", True, False), (" true ", True, False),
     ("0", False, False), ("false", False, False), ("False", False, False),
     (None, None, False), ("", None, False), ("  ", None, False),
     ("yes", None, True), ("Y", None, True), ("2", None, True), ("t", None, True)],
)
def test_normalize_bool(raw, value, unexpected) -> None:
    assert normalize_bool(raw) == (value, unexpected)


@pytest.mark.parametrize("raw", ["0", "1", "true", "false"])
def test_aff10b5one_all_encodings_in_golden(parsed, raw) -> None:
    hits = [f for f in parsed.values() if f.filing.aff_10b5_one_raw == raw]
    assert hits, f"no golden filing with aff10b5One literal {raw!r}"
    assert all(f.filing.aff_10b5_one is (raw in {"1", "true"}) for f in hits)


def test_role_bucket() -> None:
    assert role_bucket(True, None, None, None) == "officer_director"
    assert role_bucket(None, True, True, None) == "ten_percent_and_insider"
    assert role_bucket(False, False, True, True) == "ten_percent_only"
    assert role_bucket(False, False, False, True) == "other_only"
    assert role_bucket(None, None, None, None) == "unknown"


def make_submission(
    xml_body: str,
    *,
    acceptance: str = "20240515170000",
    doc_type: str = "4",
    file_number: str = "001-12345",
    filed_as_of: str | None = None,
) -> str:
    filed = filed_as_of or acceptance[:8]
    return (
        f"<SEC-DOCUMENT>0000000000-24-000001.txt : {filed}\n"
        f"<SEC-HEADER>0000000000-24-000001.hdr.sgml : {filed}\n"
        f"<ACCEPTANCE-DATETIME>{acceptance}\n"
        "ACCESSION NUMBER:\t\t0000000000-24-000001\n"
        f"CONFORMED SUBMISSION TYPE:\t{doc_type}\n"
        "PUBLIC DOCUMENT COUNT:\t\t1\n"
        f"CONFORMED PERIOD OF REPORT:\t{filed}\n"
        f"FILED AS OF DATE:\t\t{filed}\n\n"
        "REPORTING-OWNER:\t\n\n\tOWNER DATA:\t\n\t\tCENTRAL INDEX KEY:\t\t\t0000000002\n\n"
        f"\tFILING VALUES:\n\t\tFORM TYPE:\t\t{doc_type}\n"
        f"\t\tSEC FILE NUMBER:\t{file_number}\n\n"
        "ISSUER:\t\t\n\n\tCOMPANY DATA:\t\n\t\tCENTRAL INDEX KEY:\t\t\t0000000001\n"
        "</SEC-HEADER>\n<DOCUMENT>\n<TYPE>4\n<TEXT>\n<XML>\n"
        f"<?xml version=\"1.0\"?>\n<ownershipDocument>{xml_body}</ownershipDocument>\n"
        "</XML>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n"
    )


OWNER = (
    "<reportingOwner><reportingOwnerId><rptOwnerCik>2</rptOwnerCik>"
    "<rptOwnerName>X</rptOwnerName></reportingOwnerId><reportingOwnerRelationship>"
    "<isDirector>{d}</isDirector></reportingOwnerRelationship></reportingOwner>"
)


def tx_xml(code: str = "P", price: str = "10", shares: str = "100", after: str = "100",
           ad: str = "A", date_: str = "2024-05-14", fn: str = "") -> str:
    return (
        "<nonDerivativeTransaction><securityTitle><value>Common</value></securityTitle>"
        f"<transactionDate><value>{date_}</value></transactionDate>"
        f"<transactionCoding><transactionFormType>4</transactionFormType>"
        f"<transactionCode>{code}</transactionCode>"
        "<equitySwapInvolved>0</equitySwapInvolved></transactionCoding>"
        f"<transactionAmounts><transactionShares><value>{shares}</value></transactionShares>"
        f"<transactionPricePerShare><value>{price}</value>{fn}</transactionPricePerShare>"
        f"<transactionAcquiredDisposedCode><value>{ad}</value>"
        "</transactionAcquiredDisposedCode></transactionAmounts>"
        f"<postTransactionAmounts><sharesOwnedFollowingTransaction><value>{after}</value>"
        "</sharesOwnedFollowingTransaction></postTransactionAmounts>"
        "<ownershipNature><directOrIndirectOwnership><value>D</value>"
        "</directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>"
    )


def doc(*, owner_flag: str = "1", aff: str | None = "0", txs: str = "", footnotes: str = "",
        remarks: str = "", doc_type: str = "4") -> str:
    aff_xml = "" if aff is None else f"<aff10b5One>{aff}</aff10b5One>"
    return (
        f"<schemaVersion>X0508</schemaVersion><documentType>{doc_type}</documentType>"
        "<periodOfReport>2024-05-14</periodOfReport>"
        "<issuer><issuerCik>1</issuerCik><issuerName>I</issuerName>"
        "<issuerTradingSymbol>I</issuerTradingSymbol></issuer>"
        + OWNER.format(d=owner_flag) + aff_xml
        + f"<nonDerivativeTable>{txs}</nonDerivativeTable>"
        + (f"<footnotes>{footnotes}</footnotes>" if footnotes else "")
        + (f"<remarks>{remarks}</remarks>" if remarks else "")
    )


def test_unexpected_boolean_emits_event() -> None:
    f = parse_submission(make_submission(doc(owner_flag="Y", txs=tx_xml())))
    assert f.owners[0].is_director is None
    assert "unexpected_boolean" in codes(f)
    assert "owner_no_role" in codes(f)


def test_html_unescape_footnotes_and_remarks() -> None:
    fn = ('<footnote id="F1">Units &amp;quot;A&amp;quot; at a weighted average price of '
          "$1.00 to $1.10</footnote>")
    f = parse_submission(make_submission(doc(
        txs=tx_xml(fn='<footnoteId id="F1"/>'), footnotes=fn,
        remarks="Fund &amp;amp; GP")))
    assert f.filing.footnotes["F1"].startswith('Units "A" at')
    assert f.filing.remarks == "Fund & GP"
    (tx,) = f.nonderiv_transactions
    assert tx.footnote_texts == [f.filing.footnotes["F1"]]
    assert (tx.flags.price_range_low, tx.flags.price_range_high) == (
        Decimal("1.00"), Decimal("1.10"))
    assert "html_entities_unescaped" in codes(f)


def test_orphan_and_unreferenced_footnotes() -> None:
    f = parse_submission(make_submission(doc(
        txs=tx_xml(fn='<footnoteId id="F9"/>'),
        footnotes='<footnote id="F1">never referenced</footnote>')))
    assert "footnote_orphan_reference" in codes(f)
    assert "footnote_unreferenced" in codes(f)
    assert f.nonderiv_transactions[0].footnote_ids == ["F9"]
    assert f.nonderiv_transactions[0].footnote_texts == []


def test_aff10b5one_missing_post_regime_and_pre_regime() -> None:
    post = parse_submission(make_submission(doc(aff=None, txs=tx_xml())))
    assert post.filing.regulatory_regime == "post_2023_04"
    assert "aff10b5one_missing_post_regime" in codes(post)
    pre = parse_submission(make_submission(
        doc(aff=None, txs=tx_xml(date_="2019-05-14")), acceptance="20190515170000"))
    assert pre.filing.regulatory_regime == "pre_2023_04"
    assert pre.filing.aff_10b5_one is None
    assert "aff10b5one_missing_post_regime" not in codes(pre)


def test_initial_position_and_shares_after_lt_shares() -> None:
    f = parse_submission(make_submission(doc(txs=tx_xml(shares="100", after="100")
                                                 + tx_xml(shares="100", after="50"))))
    first, second = f.nonderiv_transactions
    assert first.is_initial_position is True and first.shares_ratio_post == 1.0
    assert second.shares_ratio_post is None and second.is_initial_position is False
    assert "shares_after_lt_shares" in codes(f)


def test_bad_values_do_not_raise() -> None:
    f = parse_submission(make_submission(doc(
        txs=tx_xml(code="Q", price="ten", shares="", date_="2024-13-45"))))
    c = codes(f)
    assert {"unknown_transaction_code", "non_numeric", "bad_date",
            "transaction_date_missing"} <= set(c)
    (tx,) = f.nonderiv_transactions
    assert tx.price_per_share is None and tx.shares is None


def test_bdc_prefix_detection_in_sgml() -> None:
    assert parse_sgml(make_submission(doc(), file_number="814-00001")
                      ).is_investment_company_or_bdc
    assert parse_sgml(make_submission(doc(), file_number="811-00001")
                      ).is_investment_company_or_bdc
    assert not parse_sgml(make_submission(doc(), file_number="001-00001")
                          ).is_investment_company_or_bdc


def test_acceptance_after_close_boundary() -> None:
    at_close = parse_sgml(make_submission(doc(), acceptance="20240515160000"))
    before = parse_sgml(make_submission(doc(), acceptance="20240515155959"))
    assert at_close.is_after_market_close_et is True
    assert before.is_after_market_close_et is False
    assert at_close.acceptance_datetime_utc.isoformat() == "2024-05-15T20:00:00+00:00"


def test_acceptance_dst() -> None:
    _, winter_utc, problem = parse_acceptance("20240115170000")
    assert winter_utc.hour == 22 and problem is None
    _, _, ambiguous = parse_acceptance("20231105013000")
    assert ambiguous is not None
    _, _, gap = parse_acceptance("20240310023000")
    assert gap == "nonexistent_et_wall_time"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("prices ranging from $1.51 to $1.55, inclusive", ("1.51", "1.55")),
     ("average price between $64.97 and $64.99.", ("64.97", "64.99")),
     ("from $1,234.50 - $1,240.00", ("1234.50", "1240.00")),
     ("from $.95 through $1.05", (".95", "1.05")),
     ("at a price of $0.001 per share", None),
     ("from $5.00 to $4.00", None)],
)
def test_extract_price_range(text, expected) -> None:
    got = extract_price_range(text)
    assert got == (None if expected is None else (Decimal(expected[0]), Decimal(expected[1])))


def _tx(*texts: str):
    return [(f"F{i}", t) for i, t in enumerate(texts, 1)]


def test_footnote_flags_rules() -> None:
    fl = compute_flags(_tx("Purchased under a Rule 10b5-1 plan.",
                           "Bought in the Issuer's initial public offering."), [], None, "4")
    assert fl.fn_mentions_10b5_1 and fl.fn_mentions_private_placement_or_offering
    assert not fl.fn_mentions_amendment_reason
    assert {e.source for e in fl.evidence} == {"F1", "F2"}
    assert {e.scope for e in fl.evidence} == {"transaction"}
    for txt in ("private placement", "private purchase", "Subscription Agreement",
                "directed share program", "public offering"):
        assert compute_flags(_tx(txt), [], None, "4").fn_mentions_private_placement_or_offering
    assert not compute_flags(_tx("Rule 10b-5 anti-fraud"), [], None, "4").fn_mentions_10b5_1
    assert not compute_flags(_tx("Rule 10b5-2 duty"), [], None, "4").fn_mentions_10b5_1
    amend = compute_flags([], [], "Filed to correct the share count.", "4/A")
    assert amend.fn_mentions_amendment_reason
    assert amend.amendment_reason_texts == ["Filed to correct the share count."]
    not_amend = compute_flags([], [], "Filed to correct the share count.", "4")
    assert not not_amend.fn_mentions_amendment_reason


@pytest.mark.parametrize(
    "text",
    ["Purchased through payroll deductions", "the Deferred Compensation Plan",
     "Employee Stock Purchase Plan", "acquired under the ESPP", "the Company's 401(k) plan",
     "Long-Term Incentive Plan", "awards under the LTIP", "dividend reinvestment plan",
     "shares purchased through the DRIP"],
)
def test_automated_plan_patterns(text) -> None:
    assert compute_flags(_tx(text), [], None, "4").fn_mentions_automated_plan


@pytest.mark.parametrize(
    "text",
    ["Mr. X does not exercise investment discretion over the shares",
     "but does not participate in investment decisions", "The adviser has no investment "
     "discretion", "The purchases were made by Fund and not the Reporting Persons."],
)
def test_no_discretion_patterns(text) -> None:
    assert compute_flags(_tx(text), [], None, "4").fn_mentions_no_discretion
    # reporter-level flag also fires from post-holding footnotes and remarks
    assert compute_flags([], _tx(text), None, "4").fn_mentions_no_discretion
    assert compute_flags([], [], text, "4").fn_mentions_no_discretion


@pytest.mark.parametrize(
    ("text", "expected"),
    [("200,000 Units; each Unit consists of one share and a warrant", True),
     ("Units comprised of one share and one warrant", True),
     ("priced at the fund's net asset value", True), ("updated NAV data", True),
     ("common units purchased on the open market", False),
     ("restricted stock units granted under the plan", False)],
)
def test_units_or_nav_patterns(text, expected) -> None:
    assert compute_flags(_tx(text), [], None, "4").fn_mentions_units_or_nav is expected


def test_purchase_flags_ignore_post_holding_footnotes() -> None:
    fl = compute_flags([], _tx("Total includes 106 shares purchased through the DRIP.",
                               "Purchased under a Rule 10b5-1 plan at net asset value"),
                       None, "4")
    assert not any(getattr(fl, name) for name in (
        "fn_mentions_automated_plan", "fn_mentions_10b5_1", "fn_mentions_units_or_nav"))


@pytest.mark.parametrize(
    "text", ["The price has been updated to reflect final NAV data.", "Filed to restate column 5",
             "This amendment corrects the date", "Amended to add a footnote"])
def test_amendment_reason_patterns(text) -> None:
    assert compute_flags(_tx(text), [], None, "4/A").fn_mentions_amendment_reason
    assert not compute_flags(_tx(text), [], None, "4").fn_mentions_amendment_reason


# ----------------------------------------------------------------------------
# Parser 01 -> T1 closure: regression on the 5 precision fixes (Golden Set)
# ----------------------------------------------------------------------------


def _p(parsed, acc):
    return [t for t in parsed[acc].nonderiv_transactions if t.transaction_code == "P"]


@pytest.mark.parametrize("acc", ["0000097216-19-000127", "0001062993-24-011359"])
def test_fix_automated_plan_golden(parsed, acc) -> None:
    assert all(t.flags.fn_mentions_automated_plan for t in _p(parsed, acc))


@pytest.mark.parametrize("acc", ["0001437749-24-015533", "0001144204-19-031054"])
def test_fix_no_discretion_golden(parsed, acc) -> None:
    assert all(t.flags.fn_mentions_no_discretion for t in _p(parsed, acc))


def test_fix_no_discretion_scope_is_reporter_level(parsed) -> None:
    # 0001437749-24-015533: the only footnote hangs from sharesOwnedFollowingTransaction.
    (tx,) = _p(parsed, "0001437749-24-015533")
    assert tx.transaction_footnote_ids == [] and tx.post_holding_footnote_ids == ["F1"]
    assert {e.scope for e in tx.flags.evidence} == {"post_holding"}


@pytest.mark.parametrize("acc", [CASE_G_PRICE_NULL, "0001839544-24-000028"])
def test_fix_units_or_nav_golden(parsed, acc) -> None:
    assert all(t.flags.fn_mentions_units_or_nav for t in _p(parsed, acc))


def test_fix_drip_note_is_post_holding_only(parsed) -> None:
    (tx,) = _p(parsed, "0001318101-24-000004")
    assert tx.post_holding_footnote_ids == ["F1"]
    assert "DRIP" in tx.post_holding_footnote_texts[0]
    assert tx.transaction_footnote_ids == [] and tx.transaction_footnote_texts == []
    assert tx.footnote_ids == ["F1"]  # union kept for compatibility
    assert tx.flags.fn_mentions_automated_plan is False


def test_fix_rsu_note_is_post_holding_only(parsed) -> None:
    (tx,) = _p(parsed, CASE_J_LATE)
    assert tx.post_holding_footnote_ids == ["F1"]
    assert not any(getattr(tx.flags, f) for f in (
        "fn_mentions_automated_plan", "fn_mentions_units_or_nav", "fn_mentions_10b5_1"))


def test_fix_shares_ratio_none_for_disposition(parsed) -> None:
    (tx,) = _p(parsed, CASE_I_CODE_D)
    assert tx.is_acquisition is False
    assert tx.shares_ratio_post is None
    assert tx.is_initial_position is False


def test_fix_amendment_reason_updated_to_reflect(parsed) -> None:
    p = _p(parsed, "0001415889-24-015531")
    assert p and all(t.flags.fn_mentions_amendment_reason for t in p)
    assert any("updated to reflect" in txt for t in p for txt in t.flags.amendment_reason_texts)


def test_fix_10b5_1_filing_vs_transaction_names(parsed) -> None:
    # checkbox '1'; the "Rule 10b5-1 plan" footnote (F2) is anchored by the filer on
    # sharesOwnedFollowingTransaction -> post-holding scope -> the transaction-level flag is
    # False by design (known false negative of the transaction-only scope, see audit).
    f = parsed["0001437749-24-011739"]
    assert f.filing.filing_aff_10b5_one is True
    assert [t.tx_fn_mentions_10b5_1 for t in f.nonderiv_transactions] == [False] * 6
    assert all(any("10b5-1" in x for x in t.post_holding_footnote_texts)
               for t in f.nonderiv_transactions[:5])
    hy = parsed[CASE_K_HYSTER]  # pre-regime: no checkbox, mention on transactionShares
    assert hy.filing.filing_aff_10b5_one is None
    assert all(t.tx_fn_mentions_10b5_1 for t in _p(parsed, CASE_K_HYSTER))
    g = parsed["0001437749-24-015533"]  # checkbox '0', no mention
    assert g.filing.filing_aff_10b5_one is False
    assert not g.nonderiv_transactions[0].tx_fn_mentions_10b5_1


@pytest.mark.parametrize(
    ("shares", "expected"),
    [("4.519", True), ("100.0", False), ("0.005", True), ("100", False), ("1,000", False),
     ("3876.188", True), ("0.0", False)],
)
def test_is_fractional_shares(shares, expected) -> None:
    f = parse_submission(make_submission(doc(txs=tx_xml(shares=shares, after="5000"))))
    assert f.nonderiv_transactions[0].is_fractional_shares is expected


def test_is_fractional_shares_null_when_shares_missing() -> None:
    f = parse_submission(make_submission(doc(txs=tx_xml(shares=""))))
    assert f.nonderiv_transactions[0].shares is None
    assert f.nonderiv_transactions[0].is_fractional_shares is None


def test_is_fractional_shares_on_golden(parsed) -> None:
    (tx,) = parsed["0001638397-24-000006"].nonderiv_transactions  # 3876.188 shares
    assert tx.is_fractional_shares is True
    (tx,) = parsed[CASE_I_CODE_D].nonderiv_transactions  # 1000 shares
    assert tx.is_fractional_shares is False


@pytest.mark.parametrize(
    "text",
    ["The date of execution was determined in accordance with SEC Rule 16a-3(g)(2) and (g)(4).",
     "pursuant to Rule 16a-3 (g)", "under Rule 16a3(g)(1)", "per rule 16A-3( g )"],
)
def test_rule_16a3g_is_automated_plan(text) -> None:
    fl = compute_flags(_tx(text), [], None, "4")
    assert fl.fn_mentions_automated_plan
    assert any("16" in e.matched for e in fl.evidence)


@pytest.mark.parametrize("text", ["Rule 16a-3(f)", "Rule 16b-3 exempt grant", "Rule 16a-1"])
def test_rule_16a3g_negatives(text) -> None:
    assert not compute_flags(_tx(text), [], None, "4").fn_mentions_automated_plan


def test_footnote_rules_version_v3(parsed) -> None:
    assert all(t.flags.rules_version == "v3"
               for f in parsed.values() for t in f.nonderiv_transactions)


# v3: literal phrasings verified in docs/pilot_identical_price_inspection.md
@pytest.mark.parametrize(
    "text",
    ["Represents the number of shares of Common Stock that the Reporting Person purchased in "
     "the Issuer's rights offering.",  # Summit Therapeutics
     "The reportable securities were acquired pursuant to the Securities Purchase Agreement "
     "dated April 7, 2022 between the Issuer, North Bridge Venture Partners V-A, L.P.",  # Lyra
     ],
)
def test_v3_offering_phrasings_on_transaction_footnotes(text) -> None:
    fl = compute_flags(_tx(text), [], None, "4")
    assert fl.fn_mentions_private_placement_or_offering
    assert {e.scope for e in fl.evidence} == {"transaction"}


@pytest.mark.parametrize(
    ("text", "matched"),
    [("Represents shares acquired pursuant to a directed share program in connection with the "
      "Issuer's initial public offering of Common Stock.", "directed share program"),  # BYND
     ("Includes shares purchased in the Issuer's initial public offering.",
      "initial public offering")],
)
def test_v3_offering_phrasings_on_post_holding_footnotes(text, matched) -> None:
    fl = compute_flags([], _tx(text), None, "4")
    assert fl.fn_mentions_private_placement_or_offering
    (ev,) = [e for e in fl.evidence if e.flag == "fn_mentions_private_placement_or_offering"]
    assert ev.scope == "post_holding" and ev.matched.lower() == matched
    assert not fl.fn_mentions_automated_plan and not fl.fn_mentions_10b5_1


@pytest.mark.parametrize(
    "text", ["Rights offering", "securities purchase agreement", "private placement",
             "public offering"])
def test_v3_other_offering_phrasings_stay_transaction_only(text) -> None:
    # only "directed share program" / "initial public offering" are read from post-holding
    assert not compute_flags([], _tx(text), None, "4").fn_mentions_private_placement_or_offering


@pytest.mark.parametrize(
    "text",
    ["Shares acquired pursuant to the terms of the Farmers National Banc Corp. Share Ownership "
     "Plan.",
     "Shares purchased through the Director Stock Purchase Plan.",  # Mid Penn
     "Represents shares of common stock acquired through the reinvestment of dividends received"
     " on restricted stock awarded to the Reporting Person",  # Simon Property Group
     ],
)
def test_v3_automated_plan_phrasings(text) -> None:
    fl = compute_flags(_tx(text), [], None, "4")
    assert fl.fn_mentions_automated_plan
    assert not fl.fn_mentions_private_placement_or_offering


@pytest.mark.parametrize(
    "text",
    ["Balance includes shares acquired through the Dividend Reinvestment Plan.",  # Mid Penn
     "Includes 23.9865 shares acquired via dividend reinvestment since reporting person's last "
     "filing 10/12/2018.",  # First Financial
     "Includes 5,000 restricted stock units that vest in three annual installments.",
     "Includes shares acquired through the reinvestment of dividends and the Employee Stock "
     "Purchase Plan.",
     "Includes shares held in a Rule 10b5-1 trading plan."],
)
def test_v3_post_holding_plan_texts_still_ignored(text) -> None:
    fl = compute_flags([], _tx(text), None, "4")
    assert not fl.fn_mentions_automated_plan
    assert not fl.fn_mentions_10b5_1
    assert not fl.fn_mentions_private_placement_or_offering


def test_transaction_and_post_holding_split_is_a_partition(parsed) -> None:
    for f in parsed.values():
        for t in [*f.nonderiv_transactions, *f.deriv_transactions]:
            assert set(t.footnote_ids) == set(t.transaction_footnote_ids) | set(
                t.post_holding_footnote_ids)
            post_tags = {tag for tag, _ in t.footnote_refs
                         if tag in {"sharesOwnedFollowingTransaction",
                                    "valueOwnedFollowingTransaction"}}
            if not post_tags:
                assert t.post_holding_footnote_ids == []


# ----------------------------------------------------------------------------
# Zero unhandled exceptions
# ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["", "garbage", "<SEC-HEADER>\n</SEC-HEADER>",
     "<ownershipDocument><unclosed></ownershipDocument>",
     make_submission("<documentType>4</documentType>"),
     make_submission(doc(), acceptance="2024XX15170000")],
)
def test_malformed_inputs_never_raise(text) -> None:
    f = parse_submission(text)
    assert f.quality_events
    assert any(e.severity in {"error", "warning"} for e in f.quality_events)


@pytest.mark.parametrize("acc", IDS)
def test_truncated_golden_filings_never_raise(acc) -> None:
    raw = (rg.PROJECT_ROOT / CASES_BY_ACC[acc]["golden_file"]).read_text(
        encoding="utf-8", errors="replace")
    for frac in (0.05, 0.2, 0.4, 0.6, 0.8, 0.95):
        f = parse_submission(raw[: int(len(raw) * frac)])
        assert isinstance(f.quality_events, list)


def test_acceptance_types() -> None:
    f = parse_submission(make_submission(doc(txs=tx_xml())))
    assert isinstance(f.filing.acceptance_datetime_et, datetime)
    assert f.filing.filing_reference_date == date(2024, 5, 15)
    assert f.nonderiv_transactions[0].filing_lag_days == 1
