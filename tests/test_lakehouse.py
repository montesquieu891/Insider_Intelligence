"""Lakehouse tests: rate limiter under threads, holdout guardrail, Parquet round trip on the
Golden Set, batch resilience and the pilot audit report. Fully offline."""

from __future__ import annotations

import shutil
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb
import httpx
import pytest

from insider_intel.edgar.client import RateLimiter, SecClient
from insider_intel.lakehouse import audit_pilot, ingest
from insider_intel.lakehouse.discovery import (
    DiscoveredFiling,
    filing_cache_relpath,
    filing_candidate_urls,
    filing_nested_url,
    filing_url,
    parse_quarter,
)
from insider_intel.lakehouse.tables import SCHEMAS, TABLES, partition_path
from insider_intel.quality import reconcile_golden as rg

UA = "Test Researcher test@example.com"
CASES = rg.load_cases()
CASES_2019 = [c for c in CASES if c["quarter"] == "2019q2"]


class CountingLimiter(RateLimiter):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.acquired = 0

    def acquire(self) -> None:
        self.acquired += 1
        super().acquire()


def no_network(request: httpx.Request) -> httpx.Response:  # pragma: no cover
    raise AssertionError(f"unexpected network request: {request.url}")


# ----------------------------------------------------------------------------
# Rate limiter / client under threads
# ----------------------------------------------------------------------------


def test_rate_limiter_is_thread_safe_real_clock() -> None:
    period, max_calls = 0.25, 8
    limiter = RateLimiter(max_calls=max_calls, period=period)
    stamps: list[float] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(10):
            limiter.acquire()
            with lock:
                stamps.append(time.monotonic())

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stamps.sort()
    assert len(stamps) == 40
    tol = 0.01  # scheduler jitter between acquire() returning and the timestamp
    for i, t0 in enumerate(stamps):
        assert sum(1 for t in stamps[i:] if t - t0 < period - tol) <= max_calls
    assert stamps[-1] - stamps[0] >= (40 / max_calls - 1) * period - tol


def test_client_counters_and_limiter_shared_across_threads(tmp_path) -> None:
    calls: list[str] = []
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        with lock:
            calls.append(str(request.url))
        return httpx.Response(200, content=b"x")

    limiter = CountingLimiter(max_calls=1000, period=1.0)
    client = SecClient(UA, cache_root=tmp_path, env_file=None,
                       transport=httpx.MockTransport(handler), rate_limiter=limiter)
    urls = [f"https://www.sec.gov/x/{i}.txt" for i in range(40)]

    def fetch(i: int) -> None:
        client.fetch(urls[i], f"f/{i}.txt")

    threads = [threading.Thread(target=lambda k=k: [fetch(i) for i in range(k, 40, 4)])
               for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 40 == client.network_requests == limiter.acquired
    for i in range(40):  # second pass: all cache hits, limiter untouched
        client.fetch(urls[i], f"f/{i}.txt")
    assert client.cache_hits == 40 and limiter.acquired == 40 and len(calls) == 40


def test_transport_error_is_retried(tmp_path) -> None:
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            raise httpx.ConnectTimeout("boom", request=request)
        return httpx.Response(200, content=b"ok")

    client = SecClient(UA, cache_root=tmp_path, env_file=None,
                       transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert client.fetch_bytes("https://www.sec.gov/a.txt", "a.txt") == b"ok"
    assert client.transport_errors == 1 and client.network_requests == 2


# ----------------------------------------------------------------------------
# Holdout guardrail
# ----------------------------------------------------------------------------


@pytest.mark.parametrize("q", ["2023q1", "2023q4", "2024q2", "2026q3"])
def test_holdout_quarters_refused_by_default(q) -> None:
    assert ingest.is_holdout(q)
    with pytest.raises(ingest.HoldoutError):
        ingest.check_quarters(["2019q1", q], allow_holdout_structure_only=False)
    assert q in ingest.check_quarters([q], allow_holdout_structure_only=True)


@pytest.mark.parametrize("q", ["2019q1", "2022q4", "2006q1"])
def test_in_sample_quarters_allowed(q) -> None:
    assert not ingest.is_holdout(q)
    assert ingest.check_quarters([q], allow_holdout_structure_only=False) == [q]


@pytest.mark.parametrize("q", ["2019", "2019q5", "19q1", "2019Q", ""])
def test_invalid_quarter_rejected(q) -> None:
    with pytest.raises(ValueError):
        parse_quarter(q)


def test_cli_refuses_holdout_before_any_network(monkeypatch) -> None:
    def boom(*a, **k):  # pragma: no cover
        raise AssertionError("SecClient must not be created for a refused holdout run")

    monkeypatch.setattr(ingest, "SecClient", boom)
    assert ingest.main(["--quarters", "2022q4", "2023q1"]) == 2
    assert audit_pilot.main(["--quarters", "2023q2", "--out", "x.md"]) == 2


def test_cli_help_documents_holdout_flag(capsys) -> None:
    with pytest.raises(SystemExit):
        ingest.main(["--help"])
    out = capsys.readouterr().out
    assert "--allow-holdout-structure-only" in out and "2023q1" in out


# ----------------------------------------------------------------------------
# Golden Set -> Parquet round trip (offline) + resilience
# ----------------------------------------------------------------------------


def _seed_cache(cache_root: Path, cases: list[dict]) -> list[DiscoveredFiling]:
    items = []
    for c in cases:
        acc, cik = c["accession_number"], c["issuer_cik"]
        dst = cache_root / filing_cache_relpath(cik, acc)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rg.PROJECT_ROOT / c["golden_file"], dst)
        items.append(DiscoveredFiling(acc, cik, c["dera_document_type"], None))
    return items


@pytest.fixture(scope="module")
def lake(tmp_path_factory) -> dict:
    base = tmp_path_factory.mktemp("lake")
    cache, root = base / "raw", base / "lakehouse"
    limiter = CountingLimiter()
    metas = {}
    fallback = CASES_2019[1]  # NOT pre-cached: primary (flat) 504s, nested path serves it
    fallback_bytes = (rg.PROJECT_ROOT / fallback["golden_file"]).read_bytes()
    fallback_primary = filing_url(fallback["issuer_cik"], fallback["accession_number"])
    fallback_alt = filing_nested_url(fallback["issuer_cik"], fallback["accession_number"])
    for q in ("2019q2", "2024q2"):
        cases_q = [c for c in CASES if c["quarter"] == q and c is not fallback]
        items = _seed_cache(cache, cases_q)
        if q == "2019q2":
            items.append(DiscoveredFiling(fallback["accession_number"], fallback["issuer_cik"],
                                          fallback["dera_document_type"], None))
            # 1) permanent 404 (not cached) 2) corrupt XML in cache
            items.append(DiscoveredFiling("0000000000-19-000404", "0000000001", "4", None))
            bad = cache / filing_cache_relpath("0000000002", "0000000000-19-000666")
            bad.parent.mkdir(parents=True, exist_ok=True)
            txt = (rg.PROJECT_ROOT / CASES_2019[0]["golden_file"]).read_text(encoding="utf-8")
            bad.write_text(txt.replace("</ownershipDocument>", "<broken></ownershipDocument>"),
                           encoding="utf-8")
            items.append(DiscoveredFiling("0000000000-19-000666", "0000000002", "4", None))

        def handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            if "000000000019000404" in u or "0000000000-19-000404" in u:
                return httpx.Response(404)
            if u == fallback_primary:
                return httpx.Response(504)
            if u == fallback_alt:
                return httpx.Response(200, content=fallback_bytes)
            return no_network(request)

        client = SecClient(UA, cache_root=cache, env_file=None, sleep=lambda s: None,
                           transport=httpx.MockTransport(handler), rate_limiter=limiter)
        metas[q] = ingest.ingest_items(client, q, items, out_root=root, workers=4)
    return {"root": root, "metas": metas, "limiter": limiter, "fallback": fallback,
            "cache": cache}


def test_five_tables_written_per_quarter(lake) -> None:
    for q in ("2019q2", "2024q2"):
        for t in TABLES:
            assert partition_path(lake["root"], t, q).is_file()
        assert (lake["root"] / "_runs" / f"{q}.json").is_file()


def test_parquet_round_trip_matches_parser(lake) -> None:
    con = duckdb.connect()
    root = lake["root"]

    def read(t: str) -> str:
        return (f"read_parquet('{partition_path(root, t, '*').as_posix()}', "
                "hive_partitioning = true)")

    parsed = {c["accession_number"]: rg.parse_case(c) for c in CASES}
    n_f = con.execute(f"select count(*) from {read('filings')} where xml_ok").fetchone()[0]
    assert n_f == len(CASES)
    for t, expected in (
        ("owners", sum(len(f.owners) for f in parsed.values())),
        ("nonderiv_transactions", sum(len(f.nonderiv_transactions) for f in parsed.values())),
        ("deriv_transactions", sum(len(f.deriv_transactions) for f in parsed.values())),
    ):
        got = con.execute(f"select count(*) from {read(t)} where accession_number in "
                          f"({','.join(repr(a) for a in parsed)})").fetchone()[0]
        assert got == expected, t
    for t, schema in SCHEMAS.items():
        cols = {r[0] for r in con.execute(f"describe select * from {read(t)}").fetchall()}
        assert set(schema) <= cols, (t, set(schema) - cols)
    row = con.execute(
        f"select filing_aff_10b5_one, filing_aff_10b5_one_raw, sec_file_numbers, "
        f"is_investment_company_or_bdc, acceptance_datetime_utc, acceptance_time_et, quarter "
        f"from {read('filings')} where accession_number = '0000950170-24-070639'"
    ).fetchone()
    assert row[0] is False and row[1] == "false" and row[2] == ["814-01481"] and row[3]
    assert row[4] == datetime(2024, 6, 7, 20, 13, 47, tzinfo=UTC)  # same instant, any tz
    assert str(row[5]) == "16:13:47"
    assert row[6] == "2024q2"
    tx = con.execute(
        f"select tx_fn_mentions_10b5_1, shares_ratio_post, is_initial_position, "
        f"price_per_share_exact, transaction_date from {read('nonderiv_transactions')} "
        "where accession_number = '0001209191-19-026088'").fetchone()
    assert tx[0] is False and tx[1] is None and tx[2] is False
    assert tx[3] is not None and isinstance(tx[4], date)
    exact = con.execute(
        f"select price_per_share, price_per_share_exact from {read('nonderiv_transactions')} "
        "where accession_number = '0000902664-19-002888'").fetchone()
    assert exact == (0.001, "0.001")  # DERA would say 0.0


def test_batch_survives_404_and_corrupt_xml(lake) -> None:
    meta = lake["metas"]["2019q2"]
    assert meta["outcomes"] == {"ok": len(CASES_2019), "fetch_failed": 1, "xml_unusable": 1}
    codes = {(e["accession_number"], e["code"]) for e in meta["errors"]}
    assert ("0000000000-19-000404", "fetch_failed") in codes
    assert ("0000000000-19-000666", "xml_unusable") in codes
    assert any(e["code"] == "xml_syntax_error" for e in meta["errors"])
    # 404: flat (no retry) + nested = 2, no long pass (permanent);
    # 504: flat 1 + 2 fast retries + nested 200 = 4
    assert meta["network_fetches"] == 6
    assert meta["cache_hits"] == (len(CASES_2019) - 1) + 1  # seeded golden + corrupt file
    assert lake["limiter"].acquired == 6


def test_nested_fallback_after_fast_504(lake) -> None:
    fb = lake["fallback"]
    acc = fb["accession_number"]
    cached = lake["cache"] / filing_cache_relpath(fb["issuer_cik"], acc)
    assert cached.read_bytes() == (rg.PROJECT_ROOT / fb["golden_file"]).read_bytes()
    con = duckdb.connect()
    root = lake["root"]
    src = con.execute(
        f"select source_url from read_parquet('{partition_path(root, 'filings', '2019q2')}') "
        f"where accession_number = '{acc}'").fetchone()[0]
    assert src == filing_nested_url(fb["issuer_cik"], acc)
    ev = con.execute(
        f"select severity, code, message from read_parquet("
        f"'{partition_path(root, 'quality_events', '2019q2')}') "
        f"where accession_number = '{acc}' and source = 'ingest'").fetchall()
    assert [(s, c) for s, c, _ in ev] == [("warning", "fetch_fallback_url")]
    assert "HTTP 504 x3" in ev[0][2]


def test_golden_lakehouse_has_no_errors_besides_injected_ones(lake) -> None:
    con = duckdb.connect()
    p = partition_path(lake["root"], "quality_events", "*").as_posix()
    errs = con.execute(f"select distinct accession_number from read_parquet('{p}', "
                       "hive_partitioning=true) where severity = 'error'").fetchall()
    assert {e[0] for e in errs} == {"0000000000-19-000404", "0000000000-19-000666"}


# ----------------------------------------------------------------------------
# Cluster logic + pilot audit
# ----------------------------------------------------------------------------


def test_economic_units_collapse_joint_filings() -> None:
    owners = {"A": ["1", "2", "3"], "B": ["2"], "C": ["9"]}
    assert audit_pilot.economic_units(["A", "B"], owners) == 1
    assert audit_pilot.economic_units(["A", "B", "C"], owners) == 2
    assert audit_pilot.economic_units(["Z"], owners) == 1


def test_build_episodes_greedy_window() -> None:
    d = date(2019, 4, 1)
    owners = {"A": ["1", "2", "3"], "B": ["4"], "C": ["5"], "D": ["6"]}
    purchases = [("X", d, "A"), ("X", date(2019, 4, 7), "B"), ("X", date(2019, 4, 8), "C"),
                 ("Y", d, "D")]
    eps = audit_pilot.build_episodes(purchases, owners, window_days=7)
    by = {(e.issuer_cik, e.start): e for e in eps}
    first = by[("X", d)]
    assert first.accessions == {"A", "B"} and first.naive_buyers == 4
    assert first.economic_units == 2
    assert by[("X", date(2019, 4, 8))].accessions == {"C"}
    assert len(eps) == 3


def test_audit_pilot_report_runs(lake, tmp_path) -> None:
    out = tmp_path / "pilot.md"
    report = audit_pilot.run(["2019q2"], out, root=lake["root"])
    assert out.read_text(encoding="utf-8") == report
    for header in ("## 1. Embudo", "## 2. Clusters", "## 3. Reloj", "## 4. Top 10",
                   "## 5. Resumen"):
        assert header in report
    assert "Nivel 4" in report and "fetch_failed" in report
    with pytest.raises(ingest.HoldoutError):
        audit_pilot.run(["2024q2"], out, root=lake["root"])
    assert audit_pilot.run(["2024q2"], out, root=lake["root"],
                           allow_holdout_structure_only=True)


def test_audit_requires_ingested_partitions(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        audit_pilot.run(["2019q1"], tmp_path / "x.md", root=tmp_path)


# ----------------------------------------------------------------------------
# Business-day lag, md5 sampling, offline L4 inspection
# ----------------------------------------------------------------------------

FRI, SAT = date(2019, 4, 5), date(2019, 4, 6)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [(FRI, date(2019, 4, 8), 1),   # Fri -> Mon
     (FRI, date(2019, 4, 9), 2),   # Fri -> Tue: on time
     (FRI, date(2019, 4, 10), 3),  # Fri -> Wed: late
     (SAT, date(2019, 4, 9), 2),   # Sat -> Tue
     (FRI, FRI, 0), (FRI, SAT, 0), (date(2019, 4, 1), date(2019, 4, 15), 10),
     (date(2019, 4, 9), FRI, -2), (None, FRI, None)],
)
def test_weekdays_between(start, end, expected) -> None:
    assert audit_pilot.weekdays_between(start, end) == expected


def test_weekdays_between_matches_brute_force() -> None:
    from datetime import timedelta

    base = date(2019, 1, 1)
    for a in range(0, 15):
        for b in range(a, a + 40):
            s, e = base + timedelta(days=a), base + timedelta(days=b)
            brute = sum(1 for k in range(1, b - a + 1) if (s + timedelta(days=k)).weekday() < 5)
            assert audit_pilot.weekdays_between(s, e) == brute


def test_weekdays_sql_macro_matches_python() -> None:
    from datetime import timedelta

    con = duckdb.connect()
    audit_pilot.register_macros(con)
    base = date(2018, 12, 20)
    pairs = [(base + timedelta(days=a), base + timedelta(days=b))
             for a in range(0, 12) for b in range(a - 10, a + 45)]
    got = con.execute(
        "select weekdays_between(a, b) from (select unnest(?) as a, unnest(?) as b)",
        [[p[0] for p in pairs], [p[1] for p in pairs]]).fetchall()
    assert [g[0] for g in got] == [audit_pilot.weekdays_between(a, b) for a, b in pairs]
    assert con.execute("select weekdays_between(null::date, date '2019-04-05')"
                       ).fetchone()[0] is None


def _fake_filings(n: int) -> list[DiscoveredFiling]:
    return [DiscoveredFiling(f"{1000000 + i:010d}-19-{i:06d}", "0000000001", "4", None)
            for i in range(n)]


def test_limit_selects_by_md5_not_lexicographic() -> None:
    import hashlib

    filings = _fake_filings(200)
    picked = ingest.select_items(filings, 25)
    expected = sorted(filings, key=lambda f: hashlib.md5(f.accession_number.encode()
                                                         ).hexdigest())[:25]
    assert picked == expected
    assert picked != filings[:25]
    assert ingest.select_items(filings, 25) == picked  # deterministic
    assert ingest.select_items(filings, None) == filings  # no limit: whole quarter, as-is
    assert ingest.selection_label(25).startswith("md5")


def test_md5_key_matches_duckdb() -> None:
    accs = [f.accession_number for f in _fake_filings(20)]
    got = duckdb.execute("select a, md5(a) from (select unnest(?) as a)", [accs]).fetchall()
    assert all(ingest.md5_key(a) == h for a, h in got)


def test_run_metadata_records_selection(lake) -> None:
    assert lake["metas"]["2019q2"]["selection"] == "all"


def test_no_network_guard_blocks_sockets() -> None:
    import socket

    from insider_intel.lakehouse import inspect_l4

    with inspect_l4.no_network_guard() as g, pytest.raises(inspect_l4.NetworkAttempted):
        socket.create_connection(("www.sec.gov", 443), timeout=1)
    assert g["attempts"] == 1
    assert socket.create_connection is not None  # restored


def test_inspect_l4_report_runs_offline(lake, tmp_path) -> None:
    from insider_intel.lakehouse import inspect_l4

    out = tmp_path / "inspect.md"
    report = inspect_l4.run(["2019q2"], out, root=lake["root"])
    assert "## A. Clusters L4" in report and "## B. Emisores" in report
    assert "intentos de conexión = **0**" in report
    with pytest.raises(ingest.HoldoutError):
        inspect_l4.run(["2024q2"], out, root=lake["root"])


def test_audit_report_has_weekday_and_staleness_columns(lake, tmp_path) -> None:
    report = audit_pilot.run(["2019q2"], tmp_path / "a.md", root=lake["root"])
    assert "filing_lag_weekdays" in report and "> 30 días" in report
    assert "No descuenta" in report


# ----------------------------------------------------------------------------
# Level 5, cluster diagnostics, offline re-parse
# ----------------------------------------------------------------------------


def test_level5_is_level4_plus_whole_shares() -> None:
    assert audit_pilot.LEVELS["L5"].startswith(f"({audit_pilot.LEVELS['L4']})")
    assert "is_fractional_shares is false" in audit_pilot.LEVELS["L5"]
    assert "L5" in audit_pilot.LEVEL_LABELS


def test_audit_report_has_level5_and_diagnostics(lake, tmp_path) -> None:
    report = audit_pilot.run(["2019q2"], tmp_path / "a.md", root=lake["root"])
    assert "Nivel 5" in report and "Económico — L5" in report
    assert "L4 → L5" in report and "is_fractional_shares = True" in report
    assert "all_buyers_identical_price" in report and "Form 4/A" in report
    assert "Volumen por comprador" in report and "p90" in report
    con = audit_pilot.connect(lake["root"], ["2019q2"])
    l4, l5, frac = con.execute(
        "select count(*) filter (where L4), count(*) filter (where L5), "
        "count(*) filter (where L4 and is_fractional_shares) from pl").fetchone()
    assert l5 == l4 - frac and frac >= 1  # golden 2019 has fractional rows (e.g. 3.2057)


def test_percentile_matches_duckdb_quantile_cont() -> None:
    vals = [5.0, 1.0, 9.0, 3.0, 7.0, 2.0]
    for p in audit_pilot.PERCENTILES:
        want = duckdb.execute("select quantile_cont(x, ?) from (select unnest(?) as x)",
                              [p, vals]).fetchone()[0]
        assert audit_pilot.percentile(vals, p) == pytest.approx(want)
    assert audit_pilot.percentile([], 0.5) is None


def test_cluster_diagnostics_identical_price_volume_and_4a() -> None:
    d0 = date(2019, 4, 1)
    owners = {"A": ["1"], "B": ["2"], "C": ["3", "4"], "D": ["5"], "E": ["6"]}
    ep = audit_pilot.build_episodes(
        [("X", d0, "A"), ("X", d0, "B"), ("X", d0, "C")], owners)[0]
    rows = [("X", d0, "A", "100", "38.36", "4"), ("X", d0, "B", "200", "38.360", "4"),
            ("X", d0, "C", "50", "38.36", "4/A")]
    (diag,) = audit_pilot.cluster_diagnostics([ep], rows, owners)
    assert diag.all_buyers_identical_price is True  # "38.36" == "38.360"
    assert diag.has_form4a is True
    assert diag.total_value == pytest.approx(350 * 38.36)
    assert sorted(diag.value_by_unit.values()) == pytest.approx(
        sorted([100 * 38.36, 200 * 38.36, 50 * 38.36]))
    ep2 = audit_pilot.build_episodes([("Y", d0, "D"), ("Y", d0, "E")], owners)[0]
    (diag2,) = audit_pilot.cluster_diagnostics(
        [ep2], [("Y", d0, "D", "10", "5.00", "4"), ("Y", d0, "E", "10", "5.01", "4")], owners)
    assert diag2.all_buyers_identical_price is False and diag2.has_form4a is False


def test_unit_of_accession_merges_joint_filings() -> None:
    owners = {"A": ["1", "2"], "B": ["2"], "C": ["9"]}
    units = audit_pilot.unit_of_accession(["A", "B", "C"], owners)
    assert units["A"] == units["B"] != units["C"]


def test_reparse_cached_is_offline_and_same_accessions(lake, tmp_path) -> None:
    root = tmp_path / "lh"
    shutil.copytree(lake["root"], root)
    disc = root / "_discovery"
    disc.mkdir()
    con = duckdb.connect()
    accs = con.execute(
        f"select accession_number from read_parquet("
        f"'{partition_path(root, 'filings', '2019q2').as_posix()}') "
        "union select accession_number from read_parquet("
        f"'{partition_path(root, 'quality_events', '2019q2').as_posix()}') "
        "where source = 'ingest'").fetchall()
    cik = {c["accession_number"]: c["issuer_cik"] for c in CASES}
    cik |= {"0000000000-19-000404": "0000000001", "0000000000-19-000666": "0000000002"}
    import polars as pl

    pl.DataFrame({"accession_number": [a for (a,) in accs],
                  "issuer_cik": [cik[a] for (a,) in accs],
                  "document_type": ["4"] * len(accs), "filing_date": [None] * len(accs)},
                 schema={"accession_number": pl.Utf8, "issuer_cik": pl.Utf8,
                         "document_type": pl.Utf8, "filing_date": pl.Utf8}
                 ).write_parquet(disc / "2019q2.parquet")
    items = ingest.cached_items("2019q2", root)
    assert {i.accession_number for i in items} == {a for (a,) in accs}

    from insider_intel.lakehouse.offline import no_network_guard

    with no_network_guard() as guard:
        meta = ingest.reparse_cached("2019q2", out_root=root, workers=4,
                                     cache_root=lake["cache"])
    assert guard["attempts"] == 0  # no socket opened
    # the injected 404 accession was never cached: flat + nested hit the offline transport
    # (which answers 404 -> no retries, no long pass)
    assert meta["network_fetches"] == 2
    assert meta["outcomes"]["fetch_failed"] == 1  # the 404 accession (never cached)
    assert meta["selection"].startswith("reparse_cached(")
    assert meta["rows"]["filings"] == lake["metas"]["2019q2"]["rows"]["filings"]


def test_filing_url_and_cache_path() -> None:
    assert filing_url("0000097216", "0000097216-19-000127") == (
        "https://www.sec.gov/Archives/edgar/data/97216/0000097216-19-000127.txt")
    assert filing_nested_url("0000097216", "0000097216-19-000127") == (
        "https://www.sec.gov/Archives/edgar/data/97216/000009721619000127/"
        "0000097216-19-000127.txt")
    assert filing_cache_relpath("97216", "0000097216-19-000127") == (
        "filings/0000097216/0000097216-19-000127.txt")


def test_candidate_url_chain_order_and_dedup() -> None:
    acc = "0000097216-19-000127"
    assert filing_candidate_urls("97216", acc, "0001475480") == [
        filing_url("97216", acc), filing_nested_url("97216", acc),
        filing_url("1475480", acc)]
    assert filing_candidate_urls("97216", acc, None) == [
        filing_url("97216", acc), filing_nested_url("97216", acc)]
    assert filing_candidate_urls("97216", acc, "0000097216") == [
        filing_url("97216", acc), filing_nested_url("97216", acc)]


# ----------------------------------------------------------------------------
# Fast fallback policy, URL chain, --rate
# ----------------------------------------------------------------------------

ACC = "0000097216-19-000127"
ITEM = DiscoveredFiling(ACC, "0000097216", "4", None, "0001475480")
FLAT, NESTED, OWNER = filing_candidate_urls("0000097216", ACC, "0001475480")


def _client(tmp_path, responder, sleeps):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return responder(str(request.url), len(calls))

    c = SecClient(UA, cache_root=tmp_path, env_file=None, sleep=sleeps.append,
                  transport=httpx.MockTransport(handler),
                  rate_limiter=RateLimiter(max_calls=1000))
    return c, calls


def test_fast_policy_504_two_short_retries_then_raise(tmp_path) -> None:
    from insider_intel.edgar.client import FAST_FALLBACK_POLICY, SecHttpError

    sleeps: list[float] = []
    c, calls = _client(tmp_path, lambda u, n: httpx.Response(504), sleeps)
    with pytest.raises(SecHttpError) as exc:
        c.fetch(FLAT, "x.txt", policy=FAST_FALLBACK_POLICY)
    assert exc.value.status_code == 504 and exc.value.attempts == 3
    assert len(calls) == 3 and sleeps == [0.5, 1.5]


def test_fast_policy_404_no_retry(tmp_path) -> None:
    from insider_intel.edgar.client import FAST_FALLBACK_POLICY, SecHttpError

    sleeps: list[float] = []
    c, calls = _client(tmp_path, lambda u, n: httpx.Response(404), sleeps)
    with pytest.raises(SecHttpError):
        c.fetch(FLAT, "x.txt", policy=FAST_FALLBACK_POLICY)
    assert len(calls) == 1 and sleeps == []


def test_fast_policy_keeps_long_backoff_for_throttling(tmp_path) -> None:
    from insider_intel.edgar.client import FAST_FALLBACK_POLICY

    sleeps: list[float] = []
    c, _calls = _client(
        tmp_path, lambda u, n: httpx.Response(429 if n < 3 else 200, content=b"ok"), sleeps)
    assert c.fetch_bytes(FLAT, "x.txt") == b"ok"  # default policy
    sleeps.clear()
    c2, _ = _client(tmp_path / "b",
                    lambda u, n: httpx.Response(503 if n < 3 else 200, content=b"ok"), sleeps)
    assert c2.fetch(FLAT, "y.txt", policy=FAST_FALLBACK_POLICY).read_bytes() == b"ok"
    assert sleeps == [1.0, 2.0]  # exponential, not the fast 0.5/1.5 schedule


def test_fast_policy_transport_error(tmp_path) -> None:
    from insider_intel.edgar.client import FAST_FALLBACK_POLICY

    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, content=b"ok")

    sleeps: list[float] = []
    c = SecClient(UA, cache_root=tmp_path, env_file=None, sleep=sleeps.append,
                  transport=httpx.MockTransport(handler))
    assert c.fetch(FLAT, "x.txt", policy=FAST_FALLBACK_POLICY).read_bytes() == b"ok"
    assert sleeps == [0.5, 1.5] and c.transport_errors == 2


def test_chain_reaches_owner_cik_url(tmp_path) -> None:
    sleeps: list[float] = []
    c, calls = _client(tmp_path, lambda u, n: httpx.Response(200, content=b"<x/>")
                       if u == OWNER else httpx.Response(504), sleeps)
    path, url, failures = ingest.fetch_filing(c, ITEM)
    assert url == OWNER and path.read_bytes() == b"<x/>"
    assert calls == [FLAT] * 3 + [NESTED] * 3 + [OWNER]
    assert len(failures) == 2 and sleeps == [0.5, 1.5, 0.5, 1.5]
    assert path == tmp_path / filing_cache_relpath(ITEM.issuer_cik, ACC)  # one cache key


def test_chain_primary_first_and_cache_short_circuits(tmp_path) -> None:
    sleeps: list[float] = []
    c, calls = _client(tmp_path, lambda u, n: httpx.Response(200, content=b"ok"), sleeps)
    assert ingest.fetch_filing(c, ITEM)[1:] == (FLAT, [])
    assert ingest.fetch_filing(c, ITEM)[1:] == (FLAT, [])  # cache hit, no new request
    assert calls == [FLAT]


def test_chain_all_404_gives_up_without_long_pass(tmp_path) -> None:
    sleeps: list[float] = []
    c, calls = _client(tmp_path, lambda u, n: httpx.Response(404), sleeps)
    with pytest.raises(ingest.FilingFetchError) as exc:
        ingest.fetch_filing(c, ITEM)
    assert calls == [FLAT, NESTED, OWNER] and sleeps == []
    assert "long-backoff" not in str(exc.value)


def test_chain_all_504_ends_with_long_backoff_pass_on_primary(tmp_path) -> None:
    sleeps: list[float] = []

    def responder(u: str, n: int) -> httpx.Response:
        return httpx.Response(200, content=b"ok") if n == 11 else httpx.Response(504)

    c, calls = _client(tmp_path, responder, sleeps)
    path, url, _failures = ingest.fetch_filing(c, ITEM)
    assert url == FLAT and path.read_bytes() == b"ok"
    assert calls[:9] == [FLAT] * 3 + [NESTED] * 3 + [OWNER] * 3
    assert calls[9:] == [FLAT, FLAT]  # long pass: 1 failure + success
    assert sleeps[-1] == 1.0  # long exponential schedule starts at backoff_base


def test_rate_limiter_from_rate() -> None:
    six = RateLimiter.from_rate(6)
    assert (six.max_calls, six.period) == (6, 1.0)
    frac = RateLimiter.from_rate(6.5)
    assert frac.max_calls == 1 and frac.period == pytest.approx(1 / 6.5)
    for bad in (0, -1, 8.01, 9):
        with pytest.raises(ValueError):
            RateLimiter.from_rate(bad)
    assert RateLimiter.from_rate(8).max_calls == 8


def test_fractional_rate_never_exceeds_ceil_per_second() -> None:
    from math import ceil

    class Clock:
        def __init__(self) -> None:
            self.t = 0.0

        def __call__(self) -> float:
            return self.t

        def sleep(self, s: float) -> None:
            self.t += s

    clk = Clock()
    lim = RateLimiter.from_rate(6.5, clock=clk, sleep=clk.sleep)
    stamps = []
    for _ in range(60):
        lim.acquire()
        stamps.append(clk.t)
    for i, t0 in enumerate(stamps):
        assert sum(1 for t in stamps[i:] if t - t0 < 1.0) <= ceil(6.5)


@pytest.mark.parametrize("value", ["9", "8.5", "0", "-2", "abc"])
def test_cli_rejects_bad_rate_before_network(monkeypatch, value) -> None:
    def boom(*a, **k):  # pragma: no cover
        raise AssertionError("no client may be created")

    monkeypatch.setattr(ingest, "SecClient", boom)
    with pytest.raises(SystemExit) as exc:
        ingest.main(["--quarters", "2019q1", "--rate", value])
    assert exc.value.code == 2


def test_cli_rate_default_and_max() -> None:
    p = ingest.build_parser()
    assert p.parse_args(["--quarters", "2019q1"]).rate == 6.0
    assert p.parse_args(["--quarters", "2019q1", "--rate", "8"]).rate == 8.0
    assert p.parse_args(["--quarters", "2019q1", "--rate", "2.5"]).rate == 2.5


def test_cli_uses_rate_for_the_shared_limiter(monkeypatch) -> None:
    seen = {}

    class FakeClient:
        def __init__(self, *a, rate_limiter=None, **k) -> None:
            seen["limiter"] = rate_limiter

        def __enter__(self):
            return self

        def __exit__(self, *e) -> None:
            pass

    monkeypatch.setattr(ingest, "SecClient", FakeClient)
    monkeypatch.setattr(ingest, "ingest_quarter", lambda *a, **k: {
        "duration_seconds": 0, "rows": {}, "outcomes": {}, "network_fetches": 0,
        "cache_hits": 0, "quality_events_by_severity": {}})
    assert ingest.main(["--quarters", "2019q1", "--rate", "5"]) == 0
    assert seen["limiter"].max_calls == 5 and seen["limiter"].period == 1.0


def test_discovery_first_owner_cik_in_file_order(tmp_path) -> None:
    import zipfile

    from insider_intel.lakehouse.discovery import discover_from_zip

    hdr_sub = ("ACCESSION_NUMBER\tFILING_DATE\tPERIOD_OF_REPORT\tDOCUMENT_TYPE\tISSUERCIK\t"
               "ISSUERNAME\n")
    sub = hdr_sub + "A-1\t01-APR-2019\t29-MAR-2019\t4\t0000000010\tX\n" + \
        "A-2\t01-APR-2019\t29-MAR-2019\t4/A\t11\tY\n" + \
        "A-3\t01-APR-2019\t29-MAR-2019\t4\t12\tZ\n"
    nd = "ACCESSION_NUMBER\tTRANS_CODE\nA-1\tP\nA-2\tP\nA-3\tS\n"
    ro = ("ACCESSION_NUMBER\tRPTOWNERCIK\nA-1\t0000000900\nA-1\t0000000100\n"
          "A-2\t555\n")
    zp = tmp_path / "2019q2_form345.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("SUBMISSION.tsv", sub)
        z.writestr("NONDERIV_TRANS.tsv", nd)
        z.writestr("REPORTINGOWNER.tsv", ro)
    d = discover_from_zip("2019q2", zp, "https://www.sec.gov/x.zip", tmp_path / "tsv")
    got = {f.accession_number: (f.issuer_cik, f.owner_cik) for f in d.filings}
    assert got == {"A-1": ("0000000010", "0000000900"), "A-2": ("0000000011", "0000000555")}
    assert d.counts["filings_4a_with_p"] == 1 and d.counts["filings_with_p"] == 2


# ----------------------------------------------------------------------------
# Phase 2 closure: L1 lag window, L5 top issuers, sensitivity table, identical-price inspection
# ----------------------------------------------------------------------------


def test_level1_requires_lag_between_0_and_365() -> None:
    assert "filing_lag_days between 0 and 365" in audit_pilot.LEVELS["L1"]
    con = duckdb.connect()
    got = con.execute(
        "select lag, (" + audit_pilot.LEVELS["L1"] + ") from (select unnest([-1, 0, 365, 366, "
        "null]) as filing_lag_days, filing_lag_days as lag, true as is_acquisition, "
        "true as has_valid_positive_price, true as has_valid_positive_shares, "
        "coalesce(filing_lag_days > 365, null) as is_late_filing_gt_365d)").fetchall()
    # NULL lag is never truthy -> excluded from L1 (as before, via is_late_filing_gt_365d)
    assert {lag: bool(ok) for lag, ok in got} == {-1: False, 0: True, 365: True, 366: False,
                                                  None: False}


@pytest.mark.parametrize("title,expected", [
    ("CEO", True), ("President & CEO", True), ("EVP & CFO", True), ("Co-CEO", True),
    ("Chief Operating Officer", True), ("President", True), ("Vice President", False),
    ("Senior Vice-President", False), ("SVP, General Counsel", False), ("VP Finance", False),
    ("Chairman", False), (None, False), ("", False),
])
def test_is_c_level(title, expected) -> None:
    assert audit_pilot.is_c_level(title) is expected


def test_role_composition_and_materiality() -> None:
    roles = {"A": [(True, False, None)], "B": [(False, True, "VP Sales")],
             "C": [(True, True, "President and CEO")], "D": [(False, False, None)]}
    assert audit_pilot.role_composition(["A", "B", "C"], roles) == "c_level"
    assert audit_pilot.role_composition(["A", "B"], roles) == "officer_non_c"
    assert audit_pilot.role_composition(["A"], roles) == "directors_only"
    assert audit_pilot.role_composition(["D"], roles) == "other"
    d0 = date(2019, 4, 1)
    owners = {"A": ["1"], "B": ["2"], "C": ["3"]}
    (ep,) = audit_pilot.build_episodes([("X", d0, a) for a in "ABC"], owners)
    rows = [("X", d0, "A", "1000", "10", "4"), ("X", d0, "B", "1000", "10", "4"),
            ("X", d0, "C", "999", "10", "4")]
    (diag,) = audit_pilot.cluster_diagnostics([ep], rows, owners)
    assert audit_pilot.is_material(diag, "A") is False  # third unit buys $9,990
    assert audit_pilot.is_material(diag, "B") is False  # total $29,990
    rows[2] = ("X", d0, "C", "4000", "10", "4")
    (diag,) = audit_pilot.cluster_diagnostics([ep], rows, owners)
    assert audit_pilot.is_material(diag, "A") and audit_pilot.is_material(diag, "B")


def test_audit_report_top10_level5_sensitivity_and_guard(lake, tmp_path) -> None:
    report = audit_pilot.run(["2019q2"], tmp_path / "a.md", root=lake["root"])
    assert "## 4. Top 10 emisores por filas P: Nivel 0 vs Nivel 5" in report
    assert "**Nivel 5" in report.split("## 4.")[1]
    assert "Sensibilidad de clusters L5" in report and "lag ≤ 15 · mat. A" in report
    assert "lag ≤ 30 · mat. B" in report and "5a. de (4)" in report
    assert "filing_lag_days < 0" in report
    assert "intentos de conexión = **0**" in report


def test_inspect_identical_price_runs_offline(lake, tmp_path) -> None:
    from insider_intel.lakehouse import inspect_identical_price as iip

    out = tmp_path / "ident.md"
    report = iip.run(["2019q2"], out, root=lake["root"])
    assert out.read_text(encoding="utf-8") == report
    assert "## 0. Panorama" in report and "## Índice de casos" in report
    assert iip._norm_price("10.00") == "10" and iip._norm_price("0.9700") == "0.97"
    assert "intentos de conexión = **0**" in report
    with pytest.raises(ingest.HoldoutError):
        iip.run(["2024q2"], out, root=lake["root"])


def test_identical_price_case_selection_and_fallback(monkeypatch) -> None:
    from insider_intel.lakehouse import inspect_identical_price as iip

    # 2 requested issuers per group; one of each is missing -> one fallback per group
    monkeypatch.setattr(iip, "GROUP_1", (("0001639825", "PELOTON"), ("G1MISS", "missing")))
    monkeypatch.setattr(iip, "GROUP_2", (("0000723646", "FRANKLIN"), ("G2MISS", "missing")))

    def diag(cik: str, day: int, units: int, value: float) -> audit_pilot.ClusterDiag:
        ep = audit_pilot.Episode(cik, date(2019, 1, day), date(2019, 1, day), {f"{cik}{day}"},
                                 units, units)
        return audit_pilot.ClusterDiag(ep, True, False, value, {})

    peloton = iip.GROUP_1[0][0]
    franklin = iip.GROUP_2[0][0]
    diags = [diag(peloton, 1, 3, 10.0), diag(peloton, 2, 3, 99.0),
             diag(franklin, 3, 4, 1.0), diag(franklin, 4, 6, 1.0), diag(franklin, 5, 6, 1.0),
             diag("X1", 6, 3, 500.0), diag("X2", 7, 3, 50.0), diag("X2", 8, 3, 50.0)]
    cases = iip.select_cases(diags)
    by = {(c.group, c.diag.episode.issuer_cik): c for c in cases}
    assert by[(1, peloton)].diag.total_value == 99.0  # largest volume
    assert by[(2, franklin)].diag.episode.start == date(2019, 1, 4)  # most units, earliest
    assert by[(2, franklin)].issuer_episodes == 3
    fallback = [c for c in cases if c.requested is None]
    assert {c.diag.episode.issuer_cik for c in fallback} == {"X1", "X2"}
    assert by[(1, "X1")].group == 1 and by[(2, "X2")].group == 2  # G1 by volume, G2 by count
