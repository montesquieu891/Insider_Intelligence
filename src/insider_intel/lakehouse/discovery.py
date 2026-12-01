"""Quarter discovery: SEC DERA Form 3/4/5 data sets used ONLY as an accession index.

CLAUDE.md §4.3: DERA values (amounts, roles, ownership nature, footnotes) are never used as
data. From DERA we take only ``ACCESSION_NUMBER`` (+ ``ISSUERCIK`` to build the archive URL,
+ ``DOCUMENT_TYPE`` / ``FILING_DATE`` for audit counts). Everything else comes from the raw
``.txt`` submission.
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from insider_intel.edgar.client import PROJECT_ROOT, SecClient, SecHttpError

log = logging.getLogger(__name__)

QUARTER_RE = re.compile(r"^(\d{4})q([1-4])$")
# The SEC moved recent quarters to a second path (observed on the official index page).
DERA_BASE_URLS = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/",
    "https://www.sec.gov/files/datastandardsinnovation/data/insider-transactions-data-sets/",
)
DERA_TSV_DIR = PROJECT_ROOT / "data" / "processed" / "dera"
DISCOVERY_TABLES = ("SUBMISSION", "NONDERIV_TRANS", "REPORTINGOWNER")


@dataclass(frozen=True)
class DiscoveredFiling:
    accession_number: str
    issuer_cik: str  # 10 digits
    document_type: str
    filing_date: str | None  # DERA FILING_DATE (DD-MON-YYYY), audit only
    owner_cik: str | None = None  # first RPTOWNERCIK in DERA file order: URL fallback only


@dataclass
class QuarterDiscovery:
    quarter: str
    zip_url: str
    zip_path: str
    filings: list[DiscoveredFiling]
    counts: dict[str, Any] = field(default_factory=dict)


def parse_quarter(q: str) -> tuple[int, int]:
    m = QUARTER_RE.fullmatch(q.strip().lower())
    if not m:
        raise ValueError(f"invalid quarter {q!r}; expected e.g. 2019q2")
    return int(m.group(1)), int(m.group(2))


def filing_url(cik: str, accession: str) -> str:
    """Primary URL: the flat path used by EDGAR ``master.idx`` (canonical form)."""
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession}.txt"


def filing_nested_url(cik: str, accession: str) -> str:
    """Fallback URL: accession folder. During the backfill this form answered instant
    (~25 ms) HTTP 504s from the CDN edge while the flat form served the same file."""
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{accession}.txt")


def filing_candidate_urls(issuer_cik: str, accession: str,
                          owner_cik: str | None = None) -> list[str]:
    """Ordered, de-duplicated URL chain: flat(issuer) -> nested(issuer) -> flat(owner).

    The same submission is filed under every filer's CIK folder (issuer and each reporting
    owner), so the first reporting owner's CIK is a valid third route.
    """
    urls = [filing_url(issuer_cik, accession), filing_nested_url(issuer_cik, accession)]
    if owner_cik and owner_cik.strip().isdigit() and int(owner_cik) != int(issuer_cik):
        urls.append(filing_url(owner_cik, accession))
    return list(dict.fromkeys(urls))


def filing_cache_relpath(issuer_cik: str, accession: str) -> str:
    return f"filings/{int(issuer_cik):010d}/{accession}.txt"


def fetch_dera_zip(client: SecClient, quarter: str) -> tuple[str, Path]:
    last: SecHttpError | None = None
    for base in DERA_BASE_URLS:
        url = f"{base}{quarter}_form345.zip"
        try:
            return url, client.fetch(url, f"dera/{quarter}_form345.zip")
        except SecHttpError as exc:
            if exc.status_code != 404:
                raise
            log.warning("DERA zip not at %s (404); trying next official path", url)
            last = exc
    assert last is not None
    raise last


def _extract(zip_path: Path, quarter: str, out_root: Path) -> Path:
    out = out_root / quarter
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for t in DISCOVERY_TABLES:
            if not (out / f"{t}.tsv").exists():
                z.extract(f"{t}.tsv", out)
    return out


def _reader(path: Path) -> str:
    p = path.as_posix().replace("'", "''")
    return (f"read_csv('{p}', delim='\\t', header=true, all_varchar=true, quote='', "
            "escape='')")


def discover_from_zip(quarter: str, zip_path: Path, zip_url: str,
                      tsv_root: Path = DERA_TSV_DIR) -> QuarterDiscovery:
    d = _extract(zip_path, quarter, tsv_root)
    con = duckdb.connect()
    con.execute(f"create view sub as select * from {_reader(d / 'SUBMISSION.tsv')}")
    con.execute(f"create view nd as select * from {_reader(d / 'NONDERIV_TRANS.tsv')}")
    con.execute(
        """
        create view f4 as
        select s.*, exists (select 1 from nd where nd.ACCESSION_NUMBER = s.ACCESSION_NUMBER
                                              and nd.TRANS_CODE = 'P') as has_p
        from sub s where s.DOCUMENT_TYPE in ('4', '4/A')
        """
    )
    c = con.execute(
        """
        select count(*), count(distinct ACCESSION_NUMBER),
               count(*) filter (where DOCUMENT_TYPE = '4'),
               count(*) filter (where DOCUMENT_TYPE = '4/A'),
               count(*) filter (where has_p),
               count(*) filter (where has_p and DOCUMENT_TYPE = '4'),
               count(*) filter (where has_p and DOCUMENT_TYPE = '4/A'),
               count(*) filter (where not has_p and DOCUMENT_TYPE = '4/A'),
               count(*) filter (where has_p and (ISSUERCIK is null
                                or not regexp_full_match(ISSUERCIK, '[0-9]{1,10}')))
        from f4
        """
    ).fetchone()
    counts = {
        "submissions_total": con.execute("select count(*) from sub").fetchone()[0],
        "filings_4_4a": c[0],
        "filings_4_4a_distinct_accessions": c[1],
        "filings_4": c[2],
        "filings_4a": c[3],
        "filings_with_p": c[4],
        "filings_4_with_p": c[5],
        "filings_4a_with_p": c[6],
        "filings_4a_without_p": c[7],
        "filings_with_p_bad_issuer_cik": c[8],
    }
    # First reporting owner in DERA file order (insertion order is preserved by the scan).
    con.execute(
        f"""
        create view first_owner as
        select ACCESSION_NUMBER, arg_min(RPTOWNERCIK, rn) as owner_cik
        from (select ACCESSION_NUMBER, RPTOWNERCIK, row_number() over () as rn
              from {_reader(d / 'REPORTINGOWNER.tsv')}
              where regexp_full_match(RPTOWNERCIK, '[0-9]{{1,10}}'))
        group by ACCESSION_NUMBER
        """
    )
    rows = con.execute(
        """
        select f.ACCESSION_NUMBER, any_value(f.ISSUERCIK), any_value(f.DOCUMENT_TYPE),
               any_value(f.FILING_DATE), any_value(o.owner_cik)
        from f4 f left join first_owner o using (ACCESSION_NUMBER)
        where f.has_p and regexp_full_match(f.ISSUERCIK, '[0-9]{1,10}')
        group by f.ACCESSION_NUMBER order by f.ACCESSION_NUMBER
        """
    ).fetchall()
    filings = [DiscoveredFiling(r[0], f"{int(r[1]):010d}", r[2], r[3],
                                f"{int(r[4]):010d}" if r[4] else None) for r in rows]
    counts["discovered_accessions"] = len(filings)
    return QuarterDiscovery(quarter, zip_url, str(zip_path), filings, counts)


def discover_quarter(client: SecClient, quarter: str,
                     tsv_root: Path = DERA_TSV_DIR) -> QuarterDiscovery:
    parse_quarter(quarter)
    url, zip_path = fetch_dera_zip(client, quarter)
    return discover_from_zip(quarter, zip_path, url, tsv_root)
