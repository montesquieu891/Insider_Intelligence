"""Build the versioned Golden Set (data/golden/) from the Spike 01 sample + new edge cases.

1. Re-derive the 26 Spike 01 accessions (deterministic md5 ordering, same code path).
2. Select new edge cases g-l deterministically (min md5(ACCESSION_NUMBER) across
   2019Q2 + 2024Q2 unless the case pins a quarter):
     g) P with TRANS_PRICEPERSHARE NULL and a price footnote
     h) P with TRANS_PRICEPERSHARE = 0
     i) P row with TRANS_ACQUIRED_DISP_CD != 'A'
     j) P row with TRANS_DATE more than 2 years before FILING_DATE
     k) HYSTER-YALE (0001173514) filing, role 'Other only', 2019Q2
     l) Form 4 with P plus >= 1 DERIV_TRANS row, 2019Q2 (added: the Spike 01 sample has
        no <derivativeTransaction> at all, so the derivative parser had no real fixture)
3. Download missing .txt through the Fair Access client (cache-first, data/raw/filings/).
4. Copy every .txt byte-for-byte to data/golden/filings/<accession>.txt and write
   data/golden/golden_cases.json.

Run:  python -m insider_intel.quality.build_golden
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil

import duckdb

from insider_intel.edgar import spike
from insider_intel.edgar.client import PROJECT_ROOT, SecClient

log = logging.getLogger("insider_intel.build_golden")

GOLDEN_DIR = PROJECT_ROOT / "data" / "golden"
GOLDEN_FILINGS = GOLDEN_DIR / "filings"
CASES_PATH = GOLDEN_DIR / "golden_cases.json"
HYSTER_YALE_CIK = "0001173514"
P_FORM4 = "s.DOCUMENT_TYPE in ('4','4/A') and n.TRANS_CODE = 'P'"

NEW_CASES: list[tuple[str, tuple[str, ...], str]] = [
    ("g) P price NULL + price footnote", spike.QUARTERS,
     f"{P_FORM4} and n.TRANS_PRICEPERSHARE is null and n.TRANS_PRICEPERSHARE_FN is not null"),
    ("h) P price = 0", spike.QUARTERS,
     f"{P_FORM4} and try_cast(n.TRANS_PRICEPERSHARE as double) = 0"),
    ("i) P with acquired/disposed != A", spike.QUARTERS,
     f"{P_FORM4} and coalesce(n.TRANS_ACQUIRED_DISP_CD,'') <> 'A'"),
    ("j) P trans_date > 2y before filing", spike.QUARTERS,
     f"{P_FORM4} and try_strptime(s.FILING_DATE,'%d-%b-%Y') - "
     "try_strptime(n.TRANS_DATE,'%d-%b-%Y') > interval 730 days"),
    ("k) Hyster-Yale Other only", ("2019q2",),
     f"{P_FORM4} and s.DOCUMENT_TYPE = '4' and s.ISSUERCIK = '{HYSTER_YALE_CIK}' "
     "and o.any_oth and not (o.any_dir or o.any_off or o.any_ten)"),
    ("l) P + derivative transaction", ("2019q2",),
     f"{P_FORM4} and s.DOCUMENT_TYPE = '4' and exists "
     "(select 1 from dt_{q} d where d.ACCESSION_NUMBER = s.ACCESSION_NUMBER)"),
]


def select_new_cases(
    con: duckdb.DuckDBPyConnection, exclude: set[str]
) -> list[spike.SampleItem]:
    out: list[spike.SampleItem] = []
    chosen = set(exclude)
    for case, quarters, where in NEW_CASES:
        best: tuple | None = None
        for q in quarters:
            excl = ",".join(f"'{a}'" for a in chosen)
            aff = "s.AFF10B5ONE" if q != spike.QUARTERS[0] else "null"
            row = con.execute(
                f"""
                select md5(s.ACCESSION_NUMBER) h, s.ACCESSION_NUMBER, s.ISSUERCIK,
                       s.DOCUMENT_TYPE, o.n_owners, o.relationships, {aff}
                from nd_{q} n join sub_{q} s using (ACCESSION_NUMBER)
                join owners_{q} o using (ACCESSION_NUMBER)
                where {where.format(q=q)} and s.ACCESSION_NUMBER not in ({excl})
                order by h limit 1
                """
            ).fetchone()
            if row and (best is None or row[0] < best[0]):
                best = (*row, q)
        if best is None:
            raise RuntimeError(f"no DERA row satisfies case {case!r}")
        _, acc, cik, doc, n_owners, rels, aff, q = best
        out.append(spike.SampleItem(q, case, acc, cik, doc, n_owners, rels, aff))
        chosen.add(acc)
    return out


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    events: list[spike.QualityEvent] = []
    con = duckdb.connect()
    for q in spike.QUARTERS:
        spike.register_views(con, q, events)
    base = spike.select_sample(con, events)
    log.info("spike sample re-derived: %d accessions", len(base))
    new = select_new_cases(con, {i.accession_number for i in base})
    for it in new:
        log.info("new case %-40s %s %s owners=%s rel=%s", it.case, it.quarter,
                 it.accession_number, it.dera_n_owners, it.dera_relationships)

    GOLDEN_FILINGS.mkdir(parents=True, exist_ok=True)
    cases = []
    with SecClient() as client:
        for it in [*base, *new]:
            url = spike.filing_url(it.issuer_cik, it.accession_number)
            rel = f"filings/{int(it.issuer_cik):010d}/{it.accession_number}.txt"
            raw_path = client.fetch(url, rel)
            dst = GOLDEN_FILINGS / f"{it.accession_number}.txt"
            if not dst.exists():
                shutil.copyfile(raw_path, dst)
            src_b, dst_b = raw_path.read_bytes(), dst.read_bytes()
            if src_b != dst_b:
                raise RuntimeError(f"golden copy differs from raw cache: {dst}")
            cases.append({
                "accession_number": it.accession_number,
                "quarter": it.quarter,
                "case": it.case,
                "origin": "spike_01" if it in base else "parser_01",
                "issuer_cik": f"{int(it.issuer_cik):010d}",
                "dera_document_type": it.document_type,
                "dera_n_owners": it.dera_n_owners,
                "dera_relationships": it.dera_relationships,
                "dera_aff10b5one": it.dera_aff10b5one,
                "source_url": url,
                "golden_file": dst.relative_to(PROJECT_ROOT).as_posix(),
                "sha256": sha256_bytes(dst_b),
                "size_bytes": len(dst_b),
            })
        log.info("network requests=%d cache hits=%d", client.network_requests,
                 client.cache_hits)
    CASES_PATH.write_text(json.dumps(cases, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    log.info("golden set: %d filings -> %s", len(cases), CASES_PATH)


if __name__ == "__main__":
    main()
