# Parser 01 — Auditoría del parser Form 4 / 4A sobre el Golden Set

Generado automáticamente por `python -m insider_intel.quality.reconcile_golden` el 2026-12-01 11:17:23 Hora estándar de Argentina. Fuente DERA: DERA TSVs data\processed\dera\2019q2, data\processed\dera\2024q2. Todos los valores provienen de los archivos del Golden Set (`data/golden/filings/`) y del extracto DERA versionado (`data/golden/dera_rows.json`); nada fue editado a mano.

> **Holdout (CLAUDE.md §5):** los filings de 2024Q2 se usan sólo para validar el parser (estructura XML, `aff10b5One`). No se calcularon retornos ni features.

## 1. Golden Set

32 filings (26 del Spike 01 + 6 nuevos), 48 reporting owners, 77 transacciones no-derivadas (74 con código P), 2 transacciones derivadas. XML parseado sin error: 32/32.

| Accession | Q | Caso | Tipo | Acceptance ET | ≥16:00 | Owners | Rol filing | ND | P | D | aff10b5One crudo | Régimen | SEC FILE NUMBER | BDC/IC | Eventos |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0000097216-19-000127 | 2019q2 | a) P single Officer CEO/CFO | 4 | 2019-05-13 17:28:34 | True | 1 | officer_director | 1 | 1 | 0 | None | pre_2023_04 | 001-10702 | False | 0 |
| 0001209191-19-036114 | 2019q2 | a) P single Officer CEO/CFO | 4 | 2019-06-11 16:55:18 | True | 1 | officer_director | 1 | 1 | 0 | None | pre_2023_04 | 001-36709 | False | 0 |
| 0000919574-19-002762 | 2019q2 | b) joint filing >=3 owners + P | 4 | 2019-04-05 18:04:13 | True | 3 | ten_percent_only | 5 | 5 | 0 | None | pre_2023_04 | 001-35611 | False | 4 |
| 0001144204-19-031054 | 2019q2 | b) joint filing >=3 owners + P | 4 | 2019-06-14 18:10:59 | True | 3 | ten_percent_only | 3 | 3 | 0 | None | pre_2023_04 | 001-38667 | False | 0 |
| 0001104659-19-019002 | 2019q2 | c) Form 4/A with P | 4/A | 2019-04-01 17:02:34 | True | 1 | officer_director | 1 | 1 | 0 | None | pre_2023_04 | 001-36464 | False | 0 |
| 0001645873-19-000051 | 2019q2 | c) Form 4/A with P | 4/A | 2019-05-30 16:09:18 | True | 1 | officer_director | 1 | 1 | 0 | None | pre_2023_04 | 000-55776 | False | 0 |
| 0001127602-19-015227 | 2019q2 | d) P footnote 'weighted average' | 4 | 2019-04-11 13:17:57 | False | 1 | other_only | 7 | 7 | 0 | None | pre_2023_04 | 000-54799 | False | 0 |
| 0001640334-19-000758 | 2019q2 | d) P footnote 'private placement' | 4 | 2019-05-06 19:55:00 | True | 1 | ten_percent_and_insider | 1 | 1 | 0 | None | pre_2023_04 | 001-38793 | False | 2 |
| 0001127602-19-022696 | 2019q2 | d) P footnote '10b5-1' | 4 | 2019-06-25 11:16:00 | False | 1 | other_only | 2 | 2 | 0 | None | pre_2023_04 | 000-54799 | False | 0 |
| 0001213900-19-011548 | 2019q2 | f) P by 10% Owner only | 4 | 2019-06-26 17:28:34 | True | 1 | ten_percent_only | 1 | 1 | 0 | None | pre_2023_04 | 000-52994 | False | 0 |
| 0001179110-19-004928 | 2019q2 | f) P by 10% Owner only | 4 | 2019-04-12 16:34:57 | True | 1 | ten_percent_only | 3 | 3 | 0 | None | pre_2023_04 | 001-38122 | False | 0 |
| 0001318101-24-000004 | 2024q2 | a) P single Officer CEO/CFO | 4 | 2024-06-07 10:01:31 | False | 1 | officer_director | 1 | 1 | 0 | '0' | post_2023_04 | 001-38884 | False | 0 |
| 0001638397-24-000006 | 2024q2 | a) P single Officer CEO/CFO | 4 | 2024-04-16 16:22:45 | True | 1 | officer_director | 1 | 1 | 0 | '0' | post_2023_04 | 814-01363 | True | 0 |
| 0000950170-24-070639 | 2024q2 | b) joint filing >=3 owners + P | 4 | 2024-06-07 16:13:47 | True | 7 | ten_percent_only | 2 | 2 | 0 | 'false' | post_2023_04 | 814-01481 | True | 0 |
| 0001140361-24-029623 | 2024q2 | b) joint filing >=3 owners + P | 4 | 2024-06-10 21:00:36 | True | 4 | ten_percent_only | 2 | 2 | 0 | 'false' | post_2023_04 | 001-41462 | False | 0 |
| 0001415889-24-015531 | 2024q2 | c) Form 4/A with P | 4/A | 2024-06-05 14:35:53 | False | 1 | other_only | 2 | 2 | 0 | '0' | post_2023_04 | 811-23863 | True | 0 |
| 0001005229-24-000198 | 2024q2 | c) Form 4/A with P | 4/A | 2024-06-05 14:52:01 | False | 1 | officer_director | 5 | 4 | 0 | '0' | post_2023_04 | 001-34362 | False | 0 |
| 0001857853-24-000052 | 2024q2 | d) P footnote 'weighted average' | 4 | 2024-05-23 21:57:40 | True | 1 | officer_director | 2 | 2 | 0 | '0' | post_2023_04 | 001-40694 | False | 0 |
| 0001079973-24-000893 | 2024q2 | d) P footnote 'private placement' | 4 | 2024-06-17 15:13:41 | False | 1 | ten_percent_and_insider | 2 | 2 | 0 | '0' | post_2023_04 | 000-32917 | False | 0 |
| 0001628280-24-030380 | 2024q2 | d) P footnote '10b5-1' | 4 | 2024-06-27 18:17:45 | True | 1 | ten_percent_and_insider | 2 | 2 | 0 | '1' | post_2023_04 | 001-38903 | False | 0 |
| 0001839544-24-000028 | 2024q2 | f) P by 10% Owner only | 4 | 2024-06-17 14:37:12 | False | 1 | ten_percent_only | 1 | 1 | 0 | '0' | post_2023_04 | 811-23620 | True | 0 |
| 0001437749-24-015533 | 2024q2 | f) P by 10% Owner only | 4 | 2024-05-09 11:19:57 | False | 1 | ten_percent_only | 1 | 1 | 0 | '0' | post_2023_04 | 001-39804 | False | 0 |
| 0000950170-24-058645 | 2024q2 | e) 10b5-1 flag on (raw 'true') | 4 | 2024-05-13 16:07:41 | True | 2 | ten_percent_only | 1 | 1 | 0 | 'true' | post_2023_04 | 001-13888 | False | 0 |
| 0001437749-24-011739 | 2024q2 | e) 10b5-1 flag on (raw '1') | 4 | 2024-04-11 12:34:46 | False | 2 | ten_percent_and_insider | 6 | 6 | 0 | '1' | post_2023_04 | 001-39804 | False | 0 |
| 0000950170-24-056034 | 2024q2 | e) 10b5-1 flag off (raw 'false') | 4 | 2024-05-08 18:43:20 | True | 2 | ten_percent_only | 3 | 3 | 0 | 'false' | post_2023_04 | 001-41783 | False | 0 |
| 0001062993-24-011359 | 2024q2 | e) 10b5-1 flag off (raw '0') | 4 | 2024-05-28 17:07:32 | True | 1 | other_only | 3 | 3 | 0 | '0' | post_2023_04 | 001-32593 | False | 0 |
| 0001437749-19-011246 | 2019q2 | g) P price NULL + price footnote | 4 | 2019-06-03 14:34:56 | False | 1 | officer_director | 1 | 1 | 1 | None | pre_2023_04 | 000-25466 | False | 1 |
| 0000902664-19-002888 | 2019q2 | h) P price = 0 | 4 | 2019-06-28 16:05:24 | True | 1 | ten_percent_only | 1 | 1 | 0 | None | pre_2023_04 | 001-32720 | False | 0 |
| 0001209191-19-026088 | 2019q2 | i) P with acquired/disposed != A | 4 | 2019-04-26 11:24:35 | False | 1 | officer_director | 1 | 1 | 0 | None | pre_2023_04 | 001-13105 | False | 1 |
| 0001628280-24-014877 | 2024q2 | j) P trans_date > 2y before filing | 4 | 2024-04-04 16:09:53 | True | 1 | officer_director | 1 | 1 | 0 | '0' | post_2023_04 | 001-35517 | False | 1 |
| 0001127602-19-022773 | 2019q2 | k) Hyster-Yale Other only | 4 | 2019-06-25 12:33:48 | False | 1 | other_only | 10 | 10 | 0 | None | pre_2023_04 | 000-54799 | False | 0 |
| 0000899243-19-011176 | 2019q2 | l) P + derivative transaction | 4 | 2019-04-25 21:53:30 | True | 1 | officer_director | 3 | 1 | 1 | None | pre_2023_04 | 001-38870 | False | 0 |

Filings con `SEC FILE NUMBER` `811-`/`814-` (inversión/BDC): 4 → `0001638397-24-000006` (814-01363), `0000950170-24-070639` (814-01481), `0001415889-24-015531` (811-23863), `0001839544-24-000028` (811-23620)

### 1.1 Casos nuevos g-l: contenido XML literal

#### g) P price NULL + price footnote — `0001437749-19-011246` (2019q2)

URL: https://www.sec.gov/Archives/edgar/data/922247/000143774919011246/0001437749-19-011246.txt · emisor `0000922247` CTD HOLDINGS INC · owners: Toig Randall M. (officer_director)

`<nonDerivativeTransaction>` #1 — parser: is_acquisition=True, has_valid_positive_price=False, has_valid_positive_shares=True, filing_lag_days=3, is_late_filing_gt_365d=False, shares_ratio_post=0.15293209050521117, is_initial_position=False, filing_role_bucket=officer_director

```xml
<nonDerivativeTransaction>
            <securityTitle>
                <value>Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2019-05-31</value>
            </transactionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>P</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
            </transactionCoding>
            <transactionAmounts>
                <transactionShares>
                    <value>200000</value>
                </transactionShares>
                <transactionPricePerShare>
                    <footnoteId id="F1"/>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>1307770</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
```

- footnote `F1`: The reported securities consist of 200,000 "Units" purchased by the reporting person for $0.25 per Unit.  Each Unit consists of one share of Common Stock and a warrant to purchase one share of Common Stock.

#### h) P price = 0 — `0000902664-19-002888` (2019q2)

URL: https://www.sec.gov/Archives/edgar/data/1326428/000090266419002888/0000902664-19-002888.txt · emisor `0001326428` ROAN RESOURCES, INC. · owners: ELLIOTT ASSOCIATES, L.P. (ten_percent_only)

#### i) P with acquired/disposed != A — `0001209191-19-026088` (2019q2)

URL: https://www.sec.gov/Archives/edgar/data/1037676/000120919119026088/0001209191-19-026088.txt · emisor `0001037676` ARCH COAL INC · owners: Hamill Robert B. (officer_director)

`<nonDerivativeTransaction>` #1 — parser: is_acquisition=False, has_valid_positive_price=True, has_valid_positive_shares=True, filing_lag_days=0, is_late_filing_gt_365d=False, shares_ratio_post=None, is_initial_position=False, filing_role_bucket=officer_director

```xml
<nonDerivativeTransaction>
            <securityTitle>
                <value>Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2019-04-26</value>
            </transactionDate>
            <deemedExecutionDate></deemedExecutionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>P</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
            </transactionCoding>
            <transactionTimeliness>
                <value></value>
            </transactionTimeliness>
            <transactionAmounts>
                <transactionShares>
                    <value>1000</value>
                </transactionShares>
                <transactionPricePerShare>
                    <value>98.97</value>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>D</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>1000</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
```

#### j) P trans_date > 2y before filing — `0001628280-24-014877` (2024q2)

URL: https://www.sec.gov/Archives/edgar/data/1529377/000162828024014877/0001628280-24-014877.txt · emisor `0001529377` Ares Commercial Real Estate Corp · owners: Donohoe Bryan Patrick (officer_director)

`<nonDerivativeTransaction>` #1 — parser: is_acquisition=True, has_valid_positive_price=True, has_valid_positive_shares=True, filing_lag_days=1486, is_late_filing_gt_365d=True, shares_ratio_post=0.08504811071523789, is_initial_position=False, filing_role_bucket=officer_director

```xml
<nonDerivativeTransaction>
            <securityTitle>
                <value>Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2020-03-10</value>
            </transactionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>P</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
            </transactionCoding>
            <transactionAmounts>
                <transactionShares>
                    <value>3509</value>
                </transactionShares>
                <transactionPricePerShare>
                    <value>14.325</value>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>41259</value>
                    <footnoteId id="F1"/>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
```

- footnote `F1`: Reported amount reflects the amount held as of the date of the transaction which include 37,750 restricted stock units granted under the Ares Commercial Real Estate Corporation Amended and Restated 2012 Equity Incentive Plan. Each restricted stock unit represents the right to receive one share of the Issuer's common stock upon vesting. The restricted stock units vest in installments in accordance with the applicable restricted stock unit award agreement.

#### k) Hyster-Yale Other only — `0001127602-19-022773` (2019q2)

URL: https://www.sec.gov/Archives/edgar/data/1173514/000112760219022773/0001127602-19-022773.txt · emisor `0001173514` HYSTER-YALE MATERIALS HANDLING, INC. · owners: WILLIAMS CLARA R (other_only)

`<nonDerivativeTransaction>` #1 — parser: is_acquisition=True, has_valid_positive_price=True, has_valid_positive_shares=True, filing_lag_days=4, is_late_filing_gt_365d=False, shares_ratio_post=0.0008799275945293644, is_initial_position=False, filing_role_bucket=other_only

```xml
<nonDerivativeTransaction>
            <securityTitle>
                <value>Class A Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2019-06-21</value>
            </transactionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>P</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
            </transactionCoding>
            <transactionTimeliness></transactionTimeliness>
            <transactionAmounts>
                <transactionShares>
                    <value>105</value>
                    <footnoteId id="F1"/>
                </transactionShares>
                <transactionPricePerShare>
                    <value>53.2468</value>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>119328</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>I</value>
                </directOrIndirectOwnership>
                <natureOfOwnership>
                    <value>Held by trust for the benefit of Reporting Person</value>
                </natureOfOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
```

- footnote `F1`: Shares purchased pursuant to 10b5-1 plan.

#### l) P + derivative transaction — `0000899243-19-011176` (2019q2)

URL: https://www.sec.gov/Archives/edgar/data/1745797/000089924319011176/0000899243-19-011176.txt · emisor `0001745797` Brigham Minerals, Inc. · owners: Williams Blake C. (officer_director)

`<nonDerivativeTransaction>` #2 — parser: is_acquisition=True, has_valid_positive_price=True, has_valid_positive_shares=True, filing_lag_days=2, is_late_filing_gt_365d=False, shares_ratio_post=0.2475523585205933, is_initial_position=False, filing_role_bucket=officer_director

```xml
<nonDerivativeTransaction>
            <securityTitle>
                <value>Class A Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2019-04-23</value>
            </transactionDate>
            <deemedExecutionDate></deemedExecutionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>P</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
            </transactionCoding>
            <transactionTimeliness>
                <value></value>
            </transactionTimeliness>
            <transactionAmounts>
                <transactionShares>
                    <value>19444</value>
                    <footnoteId id="F2"/>
                </transactionShares>
                <transactionPricePerShare>
                    <value>18.00</value>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>78545</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
```

- footnote `F2`: Reporting Person purchased the shares of Class A common stock reported herein directly from the underwriters in connection with the Issuer's initial public offering (the "Offering").

`<derivativeTransaction>` #1 — parser: derivative row

```xml
<derivativeTransaction>
            <securityTitle>
                <value>Brigham Minerals Holdings, LLC Units</value>
            </securityTitle>
            <conversionOrExercisePrice>
                <value>0.00</value>
            </conversionOrExercisePrice>
            <transactionDate>
                <value>2019-04-23</value>
            </transactionDate>
            <deemedExecutionDate></deemedExecutionDate>
            <transactionCoding>
                <transactionFormType>4</transactionFormType>
                <transactionCode>A</transactionCode>
                <equitySwapInvolved>0</equitySwapInvolved>
                <footnoteId id="F5"/>
            </transactionCoding>
            <transactionTimeliness>
                <value></value>
            </transactionTimeliness>
            <transactionAmounts>
                <transactionShares>
                    <value>101324</value>
                </transactionShares>
                <transactionPricePerShare>
                    <value>0.00</value>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <exerciseDate>
                <footnoteId id="F6"/>
            </exerciseDate>
            <expirationDate>
                <footnoteId id="F6"/>
            </expirationDate>
            <underlyingSecurity>
                <underlyingSecurityTitle>
                    <value>Class A Common Stock</value>
                </underlyingSecurityTitle>
                <underlyingSecurityShares>
                    <value>101324</value>
                </underlyingSecurityShares>
            </underlyingSecurity>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>101324</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </derivativeTransaction>
```

- footnote `F5`: 33,779 of the BMH LLC Units owned by the Reporting Person are subject to time-based vesting requirements requiring the continued employment of the Reporting Person through each vesting date.

- footnote `F6`: Subject to the terms of the BMH LLC Agreement, each holder of BMH LLC Units may cause BMH LLC to acquire all or a portion of its BMH LLC Units for, at BMH LLC's election, (i) shares of Class A common stock of the Issuer (at a redemption ratio of one share of Class A common stock for each BMH LLC Unit redeemed, subject to conversion rate adjustments for stock splits, stock dividends and reclassification and other similar transactions) or (ii) an equivalent amount of cash.

## 2. Reconciliación Parser XML vs. DERA TSV

Emparejamiento: filing por `ACCESSION_NUMBER`; owners por `RPTOWNERCIK`; transacciones por ordinal (XML en orden de documento vs DERA ordenado por `*_TRANS_SK`); footnotes por `FOOTNOTE_ID`. *Acuerdo* = exact + normalized + both_null.

`dera_rounded` = el XML trae más decimales y DERA publica el valor redondeado a 2 decimales (half-up): discrepancia atribuible a DERA, no se cuenta como acuerdo.

Total comparaciones: **1948** — exact 1286, normalized 168, both_null 451, dera_rounded **30**, mismatch **13**.

| Tabla | Campo | N | exact | normalized | both_null | dera_rounded | mismatch | % acuerdo | % exact |
|---|---|---|---|---|---|---|---|---|---|
| SUBMISSION | row_present | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | DOCUMENT_TYPE | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | ISSUERCIK | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | ISSUERNAME | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | ISSUERTRADINGSYMBOL | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | REMARKS | 32 | 1 | 0 | 31 | 0 | 0 | 100.0% | 3.1% |
| SUBMISSION | PERIOD_OF_REPORT | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | DATE_OF_ORIG_SUB | 32 | 4 | 0 | 28 | 0 | 0 | 100.0% | 12.5% |
| SUBMISSION | FILING_DATE (vs SGML FILED AS OF) | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| SUBMISSION | NOT_SUBJECT_SEC16 | 32 | 20 | 0 | 12 | 0 | 0 | 100.0% | 62.5% |
| SUBMISSION | AFF10B5ONE | 32 | 16 | 0 | 16 | 0 | 0 | 100.0% | 50.0% |
| COUNTS | n_owners | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| COUNTS | n_nonderiv_transactions | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| COUNTS | n_deriv_transactions | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| COUNTS | n_footnotes | 32 | 32 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| REPORTINGOWNER | RPTOWNERNAME | 48 | 48 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| REPORTINGOWNER | RPTOWNER_RELATIONSHIP | 48 | 46 | 0 | 0 | 0 | 2 | 95.8% | 95.8% |
| REPORTINGOWNER | RPTOWNER_TITLE | 48 | 12 | 0 | 36 | 0 | 0 | 100.0% | 25.0% |
| REPORTINGOWNER | RPTOWNER_TXT | 48 | 5 | 0 | 43 | 0 | 0 | 100.0% | 10.4% |
| NONDERIV_TRANS | SECURITY_TITLE | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | TRANS_DATE | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | DEEMED_EXECUTION_DATE | 77 | 0 | 0 | 77 | 0 | 0 | 100.0% | 0.0% |
| NONDERIV_TRANS | TRANS_FORM_TYPE | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | TRANS_CODE | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | EQUITY_SWAP_INVOLVED | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | TRANS_TIMELINESS | 77 | 0 | 0 | 77 | 0 | 0 | 100.0% | 0.0% |
| NONDERIV_TRANS | TRANS_SHARES | 77 | 2 | 71 | 0 | 4 | 0 | 94.8% | 2.6% |
| NONDERIV_TRANS | TRANS_PRICEPERSHARE | 77 | 50 | 8 | 1 | 18 | 0 | 76.6% | 64.9% |
| NONDERIV_TRANS | TRANS_ACQUIRED_DISP_CD | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | SHRS_OWND_FOLWNG_TRANS | 77 | 1 | 68 | 0 | 8 | 0 | 89.6% | 1.3% |
| NONDERIV_TRANS | VALU_OWND_FOLWNG_TRANS | 77 | 0 | 0 | 77 | 0 | 0 | 100.0% | 0.0% |
| NONDERIV_TRANS | DIRECT_INDIRECT_OWNERSHIP | 77 | 77 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| NONDERIV_TRANS | NATURE_OF_OWNERSHIP | 77 | 35 | 0 | 34 | 0 | 8 | 89.6% | 45.5% |
| NONDERIV_TRANS | *_FN (union of footnote ids) | 77 | 70 | 0 | 4 | 0 | 3 | 96.1% | 90.9% |
| FOOTNOTES | FOOTNOTE_TXT | 77 | 65 | 12 | 0 | 0 | 0 | 100.0% | 84.4% |
| DERIV_TRANS | SECURITY_TITLE | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | TRANS_DATE | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | DEEMED_EXECUTION_DATE | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | TRANS_FORM_TYPE | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | TRANS_CODE | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | EQUITY_SWAP_INVOLVED | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | TRANS_TIMELINESS | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | TRANS_SHARES | 2 | 0 | 2 | 0 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | TRANS_PRICEPERSHARE | 2 | 0 | 1 | 1 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | TRANS_ACQUIRED_DISP_CD | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | SHRS_OWND_FOLWNG_TRANS | 2 | 0 | 2 | 0 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | VALU_OWND_FOLWNG_TRANS | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | DIRECT_INDIRECT_OWNERSHIP | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | NATURE_OF_OWNERSHIP | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | CONV_EXERCISE_PRICE | 2 | 0 | 2 | 0 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | TRANS_TOTAL_VALUE | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | EXCERCISE_DATE | 2 | 1 | 0 | 1 | 0 | 0 | 100.0% | 50.0% |
| DERIV_TRANS | EXPIRATION_DATE | 2 | 1 | 0 | 1 | 0 | 0 | 100.0% | 50.0% |
| DERIV_TRANS | UNDLYNG_SEC_TITLE | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| DERIV_TRANS | UNDLYNG_SEC_SHARES | 2 | 0 | 2 | 0 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | UNDLYNG_SEC_VALUE | 2 | 0 | 0 | 2 | 0 | 0 | 100.0% | 0.0% |
| DERIV_TRANS | *_FN (union of footnote ids) | 2 | 2 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |

### 2.1 Discrepancias (mismatch y dera_rounded), detalle literal

| Status | Accession | Tabla | Clave | Campo | Parser (XML) | DERA | Nota |
|---|---|---|---|---|---|---|---|
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 3 / SK 663934 | *_FN (union of footnote ids) | 'F1' | 'F1,F2' | only parser=[] only DERA=['F2'] \| DERA bug: sparse <natureOfOwnership/footnoteId> values compacted to the top rows (XML by line [None, 'F1', None, 'F1', 'F2'] -> DERA by row ['F1', 'F1', 'F2', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 4 / SK 663935 | *_FN (union of footnote ids) | 'F1' | '' | only parser=['F1'] only DERA=[] \| DERA bug: sparse <natureOfOwnership/footnoteId> values compacted to the top rows (XML by line [None, 'F1', None, 'F1', 'F2'] -> DERA by row ['F1', 'F1', 'F2', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 5 / SK 663936 | *_FN (union of footnote ids) | 'F2' | '' | only parser=['F2'] only DERA=[] \| DERA bug: sparse <natureOfOwnership/footnoteId> values compacted to the top rows (XML by line [None, 'F1', None, 'F1', 'F2'] -> DERA by row ['F1', 'F1', 'F2', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 1 / SK 663932 | NATURE_OF_OWNERSHIP | None | 'See Footnote' |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line [None, 'See Footnote', None, 'See Footnote', 'See Footnote'] -> DERA by row ['See Footnote', 'See Footnote', 'See Footnote', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 3 / SK 663934 | NATURE_OF_OWNERSHIP | None | 'See Footnote' |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line [None, 'See Footnote', None, 'See Footnote', 'See Footnote'] -> DERA by row ['See Footnote', 'See Footnote', 'See Footnote', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 4 / SK 663935 | NATURE_OF_OWNERSHIP | 'See Footnote' | None |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line [None, 'See Footnote', None, 'See Footnote', 'See Footnote'] -> DERA by row ['See Footnote', 'See Footnote', 'See Footnote', None, None]) |
| mismatch | 0000919574-19-002762 | NONDERIV_TRANS | line 5 / SK 663936 | NATURE_OF_OWNERSHIP | 'See Footnote' | None |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line [None, 'See Footnote', None, 'See Footnote', 'See Footnote'] -> DERA by row ['See Footnote', 'See Footnote', 'See Footnote', None, None]) |
| mismatch | 0001437749-24-011739 | NONDERIV_TRANS | line 3 / SK 7666622 | NATURE_OF_OWNERSHIP | None | 'Horizon Common Inc' |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', None, 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC'] -> DERA by row ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC', None]) |
| mismatch | 0001437749-24-011739 | NONDERIV_TRANS | line 4 / SK 7666623 | NATURE_OF_OWNERSHIP | 'Horizon Common Inc' | 'Polestar Offshore Fund Ltd' |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', None, 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC'] -> DERA by row ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC', None]) |
| mismatch | 0001437749-24-011739 | NONDERIV_TRANS | line 5 / SK 7666624 | NATURE_OF_OWNERSHIP | 'Polestar Offshore Fund Ltd' | 'Horizon Kinetics Asset Management LLC' |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', None, 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC'] -> DERA by row ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC', None]) |
| mismatch | 0001437749-24-011739 | NONDERIV_TRANS | line 6 / SK 7666625 | NATURE_OF_OWNERSHIP | 'Horizon Kinetics Asset Management LLC' | None |  \| DERA bug: sparse <natureOfOwnership> values compacted to the top rows (XML by line ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', None, 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC'] -> DERA by row ['Horizon Kinetics Hard Assets LLC', 'Horizon Credit Opportunity Fund LP', 'Horizon Common Inc', 'Polestar Offshore Fund Ltd', 'Horizon Kinetics Asset Management LLC', None]) |
| mismatch | 0001437749-24-011739 | REPORTINGOWNER | owner 0001207097 | RPTOWNER_RELATIONSHIP | 'Director' | 'Director,TenPercentOwner' | DERA flags {'Director': True, 'Officer': False, 'TenPercentOwner': True, 'Other': False} vs XML flags {'Director': True, 'Officer': False, 'TenPercentOwner': False, 'Other': False} \| DERA bug: relationship flags of the joint filing's owners merged/shifted (union of XML owners = {'Director': True, 'Officer': False, 'TenPercentOwner': True, 'Other': False}) |
| mismatch | 0001437749-24-011739 | REPORTINGOWNER | owner 0001056823 | RPTOWNER_RELATIONSHIP | 'TenPercentOwner' | None | DERA flags {'Director': False, 'Officer': False, 'TenPercentOwner': False, 'Other': False} vs XML flags {'Director': False, 'Officer': False, 'TenPercentOwner': True, 'Other': False} \| DERA bug: relationship flags of the joint filing's owners merged/shifted (union of XML owners = {'Director': True, 'Officer': False, 'TenPercentOwner': True, 'Other': False}) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 1 / SK 7525360 | SHRS_OWND_FOLWNG_TRANS | '26821.2775' | '26821.28' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 2 / SK 7525361 | SHRS_OWND_FOLWNG_TRANS | '26825.2775' | '26825.28' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 3 / SK 7525362 | SHRS_OWND_FOLWNG_TRANS | '26829.2775' | '26829.28' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 4 / SK 7525363 | SHRS_OWND_FOLWNG_TRANS | '26833.2775' | '26833.28' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 5 / SK 7525364 | SHRS_OWND_FOLWNG_TRANS | '26360.3202' | '26360.32' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001638397-24-000006 | NONDERIV_TRANS | line 1 / SK 7319635 | SHRS_OWND_FOLWNG_TRANS | '19052.429' | '19052.43' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001645873-19-000051 | NONDERIV_TRANS | line 1 / SK 545228 | SHRS_OWND_FOLWNG_TRANS | '2481.2432' | '2481.24' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001839544-24-000028 | NONDERIV_TRANS | line 1 / SK 8171679 | SHRS_OWND_FOLWNG_TRANS | '9080375.775' | '9080375.78' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0000902664-19-002888 | NONDERIV_TRANS | line 1 / SK 661012 | TRANS_PRICEPERSHARE | '0.001' | '0.0' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0000950170-24-058645 | NONDERIV_TRANS | line 1 / SK 8369744 | TRANS_PRICEPERSHARE | '1.7405' | '1.74' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001127602-19-022696 | NONDERIV_TRANS | line 1 / SK 842491 | TRANS_PRICEPERSHARE | '53.2468' | '53.25' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001127602-19-022696 | NONDERIV_TRANS | line 2 / SK 842492 | TRANS_PRICEPERSHARE | '53.8062' | '53.81' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001127602-19-022773 | NONDERIV_TRANS | line 1 / SK 522369 | TRANS_PRICEPERSHARE | '53.2468' | '53.25' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001127602-19-022773 | NONDERIV_TRANS | line 6 / SK 522374 | TRANS_PRICEPERSHARE | '53.8062' | '53.81' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001144204-19-031054 | NONDERIV_TRANS | line 1 / SK 722434 | TRANS_PRICEPERSHARE | '8.2992' | '8.3' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001144204-19-031054 | NONDERIV_TRANS | line 2 / SK 722435 | TRANS_PRICEPERSHARE | '7.9466' | '7.95' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001144204-19-031054 | NONDERIV_TRANS | line 3 / SK 722436 | TRANS_PRICEPERSHARE | '7.9107' | '7.91' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001179110-19-004928 | NONDERIV_TRANS | line 1 / SK 796764 | TRANS_PRICEPERSHARE | '22.435' | '22.44' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001179110-19-004928 | NONDERIV_TRANS | line 2 / SK 796765 | TRANS_PRICEPERSHARE | '22.883' | '22.88' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001179110-19-004928 | NONDERIV_TRANS | line 3 / SK 796766 | TRANS_PRICEPERSHARE | '22.923' | '22.92' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001213900-19-011548 | NONDERIV_TRANS | line 1 / SK 674280 | TRANS_PRICEPERSHARE | '0.315' | '0.32' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001628280-24-014877 | NONDERIV_TRANS | line 1 / SK 8410817 | TRANS_PRICEPERSHARE | '14.325' | '14.33' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001628280-24-030380 | NONDERIV_TRANS | line 1 / SK 7867215 | TRANS_PRICEPERSHARE | '12.9995' | '13.0' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001839544-24-000028 | NONDERIV_TRANS | line 1 / SK 8171679 | TRANS_PRICEPERSHARE | '16.5866' | '16.59' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001857853-24-000052 | NONDERIV_TRANS | line 1 / SK 8435430 | TRANS_PRICEPERSHARE | '2.2097' | '2.21' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001857853-24-000052 | NONDERIV_TRANS | line 2 / SK 8435431 | TRANS_PRICEPERSHARE | '2.1668' | '2.17' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001005229-24-000198 | NONDERIV_TRANS | line 5 / SK 7525364 | TRANS_SHARES | '472.9573' | '472.96' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001638397-24-000006 | NONDERIV_TRANS | line 1 / SK 7319635 | TRANS_SHARES | '3876.188' | '3876.19' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001645873-19-000051 | NONDERIV_TRANS | line 1 / SK 545228 | TRANS_SHARES | '3.2057' | '3.21' | DERA rounded the XML value to 2 decimals (half-up) |
| dera_rounded | 0001839544-24-000028 | NONDERIV_TRANS | line 1 / SK 8171679 | TRANS_SHARES | '1205791.3192' | '1205791.32' | DERA rounded the XML value to 2 decimals (half-up) |

### 2.2 Coincidencias sólo tras normalizar, detalle literal

| Nota | Tabla | Campo | Cantidad |
|---|---|---|---|
| numerically equal, DERA float repr | NONDERIV_TRANS | TRANS_SHARES | 71 |
| numerically equal, DERA float repr | NONDERIV_TRANS | SHRS_OWND_FOLWNG_TRANS | 68 |
| DERA CSV-style quoting ("..." with doubled "") inside a TSV | FOOTNOTES | FOOTNOTE_TXT | 12 |
| numerically equal, DERA float repr | NONDERIV_TRANS | TRANS_PRICEPERSHARE | 8 |
| numerically equal, DERA float repr | DERIV_TRANS | TRANS_SHARES | 2 |
| numerically equal, DERA float repr | DERIV_TRANS | SHRS_OWND_FOLWNG_TRANS | 2 |
| numerically equal, DERA float repr | DERIV_TRANS | CONV_EXERCISE_PRICE | 2 |
| numerically equal, DERA float repr | DERIV_TRANS | UNDLYNG_SEC_SHARES | 2 |
| numerically equal, DERA float repr | DERIV_TRANS | TRANS_PRICEPERSHARE | 1 |

| Accession | Tabla | Clave | Campo | Parser (XML) | DERA | Nota |
|---|---|---|---|---|---|---|
| 0000097216-19-000127 | NONDERIV_TRANS | line 1 / SK 719925 | TRANS_SHARES | '439' | '439.0' | numerically equal, DERA float repr |
| 0000097216-19-000127 | NONDERIV_TRANS | line 1 / SK 719925 | SHRS_OWND_FOLWNG_TRANS | '211749' | '211749.0' | numerically equal, DERA float repr |
| 0001209191-19-036114 | NONDERIV_TRANS | line 1 / SK 480349 | TRANS_SHARES | '17391' | '17391.0' | numerically equal, DERA float repr |
| 0001209191-19-036114 | NONDERIV_TRANS | line 1 / SK 480349 | SHRS_OWND_FOLWNG_TRANS | '94891' | '94891.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 1 / SK 663932 | TRANS_SHARES | '20000' | '20000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 1 / SK 663932 | SHRS_OWND_FOLWNG_TRANS | '5620000' | '5620000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 2 / SK 663933 | TRANS_SHARES | '0' | '0.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 2 / SK 663933 | TRANS_PRICEPERSHARE | '0' | '0.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 2 / SK 663933 | SHRS_OWND_FOLWNG_TRANS | '5620000' | '5620000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 3 / SK 663934 | TRANS_SHARES | '30000' | '30000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 3 / SK 663934 | SHRS_OWND_FOLWNG_TRANS | '5650000' | '5650000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 4 / SK 663935 | TRANS_SHARES | '0' | '0.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 4 / SK 663935 | TRANS_PRICEPERSHARE | '0' | '0.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 4 / SK 663935 | SHRS_OWND_FOLWNG_TRANS | '5650000' | '5650000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 5 / SK 663936 | TRANS_SHARES | '35000' | '35000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | NONDERIV_TRANS | line 5 / SK 663936 | SHRS_OWND_FOLWNG_TRANS | '300000' | '300000.0' | numerically equal, DERA float repr |
| 0000919574-19-002762 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the "Master Fund"), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC ("Armistice Capital"), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose.' | '"The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the ""Master Fund""), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC (""Armistice Capital""), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001144204-19-031054 | NONDERIV_TRANS | line 1 / SK 722434 | TRANS_SHARES | '7500' | '7500.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | NONDERIV_TRANS | line 1 / SK 722434 | SHRS_OWND_FOLWNG_TRANS | '22827298' | '22827298.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | NONDERIV_TRANS | line 2 / SK 722435 | TRANS_SHARES | '7367' | '7367.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | NONDERIV_TRANS | line 2 / SK 722435 | SHRS_OWND_FOLWNG_TRANS | '22834665' | '22834665.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | NONDERIV_TRANS | line 3 / SK 722436 | TRANS_SHARES | '7144' | '7144.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | NONDERIV_TRANS | line 3 / SK 722436 | SHRS_OWND_FOLWNG_TRANS | '22841809' | '22841809.0' | numerically equal, DERA float repr |
| 0001144204-19-031054 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'Dexxon Holdings Ltd. ("Dexxon"), Dexcel Pharma Technologies Ltd. ("DPT") and Dan Oren (together with Dexxon and DPT the "Reporting Persons") are filing this Form 4 because they may be deemed to have dispositive power and, therefore, beneficial ownership, over the common shares (the "Common Shares") of Urovant Sciences Ltd. held by Roivant Sciences Ltd. ("Roivant"). Roivant\'s bye-laws provide Dexxon and DPT, voting unanimously with three other major shareholders of Roivant, with the right to override certain decisions of Roivant\'s board of directors, including with respect to dispositions of the Common Shares.' | '"Dexxon Holdings Ltd. (""Dexxon""), Dexcel Pharma Technologies Ltd. (""DPT"") and Dan Oren (together with Dexxon and DPT the ""Reporting Persons"") are filing this Form 4 because they may be deemed to have dispositive power and, therefore, beneficial ownership, over the common shares (the ""Common Shares"") of Urovant Sciences Ltd. held by Roivant Sciences Ltd. (""Roivant""). Roivant\'s bye-laws provide Dexxon and DPT, voting unanimously with three other major shareholders of Roivant, with the right to override certain decisions of Roivant\'s board of directors, including with respect to dispositions of the Common Shares."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001104659-19-019002 | NONDERIV_TRANS | line 1 / SK 723404 | TRANS_SHARES | '25000' | '25000.0' | numerically equal, DERA float repr |
| 0001104659-19-019002 | NONDERIV_TRANS | line 1 / SK 723404 | SHRS_OWND_FOLWNG_TRANS | '238568' | '238568.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 1 / SK 838815 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 1 / SK 838815 | SHRS_OWND_FOLWNG_TRANS | '102' | '102.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 2 / SK 838816 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 2 / SK 838816 | SHRS_OWND_FOLWNG_TRANS | '513' | '513.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 3 / SK 838817 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 3 / SK 838817 | SHRS_OWND_FOLWNG_TRANS | '609' | '609.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 4 / SK 838818 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 4 / SK 838818 | SHRS_OWND_FOLWNG_TRANS | '609' | '609.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 5 / SK 838819 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 5 / SK 838819 | SHRS_OWND_FOLWNG_TRANS | '609' | '609.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 6 / SK 838820 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 6 / SK 838820 | SHRS_OWND_FOLWNG_TRANS | '514' | '514.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 7 / SK 838821 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-015227 | NONDERIV_TRANS | line 7 / SK 838821 | SHRS_OWND_FOLWNG_TRANS | '610' | '610.0' | numerically equal, DERA float repr |
| 0001640334-19-000758 | NONDERIV_TRANS | line 1 / SK 675900 | TRANS_SHARES | '11100' | '11100.0' | numerically equal, DERA float repr |
| 0001640334-19-000758 | NONDERIV_TRANS | line 1 / SK 675900 | SHRS_OWND_FOLWNG_TRANS | '1526933' | '1526933.0' | numerically equal, DERA float repr |
| 0001127602-19-022696 | NONDERIV_TRANS | line 1 / SK 842491 | TRANS_SHARES | '67' | '67.0' | numerically equal, DERA float repr |
| 0001127602-19-022696 | NONDERIV_TRANS | line 1 / SK 842491 | SHRS_OWND_FOLWNG_TRANS | '4466' | '4466.0' | numerically equal, DERA float repr |
| 0001127602-19-022696 | NONDERIV_TRANS | line 2 / SK 842492 | TRANS_SHARES | '98' | '98.0' | numerically equal, DERA float repr |
| 0001127602-19-022696 | NONDERIV_TRANS | line 2 / SK 842492 | SHRS_OWND_FOLWNG_TRANS | '4564' | '4564.0' | numerically equal, DERA float repr |
| 0001213900-19-011548 | NONDERIV_TRANS | line 1 / SK 674280 | TRANS_SHARES | '77500' | '77500.0' | numerically equal, DERA float repr |
| 0001213900-19-011548 | NONDERIV_TRANS | line 1 / SK 674280 | SHRS_OWND_FOLWNG_TRANS | '16342900' | '16342900.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 1 / SK 796764 | TRANS_SHARES | '1985' | '1985.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 1 / SK 796764 | SHRS_OWND_FOLWNG_TRANS | '7789718' | '7789718.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 2 / SK 796765 | TRANS_SHARES | '2800' | '2800.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 2 / SK 796765 | SHRS_OWND_FOLWNG_TRANS | '7789718' | '7789718.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 3 / SK 796766 | TRANS_SHARES | '2522' | '2522.0' | numerically equal, DERA float repr |
| 0001179110-19-004928 | NONDERIV_TRANS | line 3 / SK 796766 | SHRS_OWND_FOLWNG_TRANS | '7789718' | '7789718.0' | numerically equal, DERA float repr |
| 0001318101-24-000004 | NONDERIV_TRANS | line 1 / SK 7204165 | TRANS_SHARES | '100' | '100.0' | numerically equal, DERA float repr |
| 0001318101-24-000004 | NONDERIV_TRANS | line 1 / SK 7204165 | SHRS_OWND_FOLWNG_TRANS | '11364' | '11364.0' | numerically equal, DERA float repr |
| 0000950170-24-070639 | NONDERIV_TRANS | line 1 / SK 7176814 | TRANS_SHARES | '2375241' | '2375241.0' | numerically equal, DERA float repr |
| 0000950170-24-070639 | NONDERIV_TRANS | line 1 / SK 7176814 | SHRS_OWND_FOLWNG_TRANS | '20248751' | '20248751.0' | numerically equal, DERA float repr |
| 0000950170-24-070639 | NONDERIV_TRANS | line 2 / SK 7176815 | TRANS_SHARES | '431862' | '431862.0' | numerically equal, DERA float repr |
| 0000950170-24-070639 | NONDERIV_TRANS | line 2 / SK 7176815 | SHRS_OWND_FOLWNG_TRANS | '3681591' | '3681591.0' | numerically equal, DERA float repr |
| 0000950170-24-070639 | FOOTNOTES | footnote F3 | FOOTNOTE_TXT | 'Noble Environmental Investments, LLC ("Noble Investments") is the record holder of these shares of the issuer\'s common stock. MSD Portfolio L.P. Investment ("MSD Portfolio") indirectly owns Noble Investments through wholly-owned subsidiaries of MSD Portfolio, and MSD Portfolio may be deemed to beneficially own securities owned by Noble Investments. MSD Capital, L.P. ("MSD Capital") is the general partner of MSD Portfolio and may be deemed to beneficially own securities owned by MSD Portfolio. MSD Capital Management LLC ("MSD Capital Management") is the general partner of MSD Capital and may be deemed to beneficially own securities owned by MSD Capital. [Cont.]' | '"Noble Environmental Investments, LLC (""Noble Investments"") is the record holder of these shares of the issuer\'s common stock. MSD Portfolio L.P. Investment (""MSD Portfolio"") indirectly owns Noble Investments through wholly-owned subsidiaries of MSD Portfolio, and MSD Portfolio may be deemed to beneficially own securities owned by Noble Investments. MSD Capital, L.P. (""MSD Capital"") is the general partner of MSD Portfolio and may be deemed to beneficially own securities owned by MSD Portfolio. MSD Capital Management LLC (""MSD Capital Management"") is the general partner of MSD Capital and may be deemed to beneficially own securities owned by MSD Capital. [Cont.]"' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0000950170-24-070639 | FOOTNOTES | footnote F5 | FOOTNOTE_TXT | 'MSD Portfolio L.P. - MSD Personal Income ("MSD Personal Income") is the record holder of these shares of the issuer\'s common stock. MSD Capital is the general partner of MSD Personal Income and may be deemed to beneficially own securities owned by MSD Personal Income. MSD Capital Management and each of Messrs. Dell, Lemkau and Lisker may be deemed to beneficially own securities owned by MSD Personal Income.' | '"MSD Portfolio L.P. - MSD Personal Income (""MSD Personal Income"") is the record holder of these shares of the issuer\'s common stock. MSD Capital is the general partner of MSD Personal Income and may be deemed to beneficially own securities owned by MSD Personal Income. MSD Capital Management and each of Messrs. Dell, Lemkau and Lisker may be deemed to beneficially own securities owned by MSD Personal Income."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001140361-24-029623 | NONDERIV_TRANS | line 1 / SK 7180644 | TRANS_SHARES | '1500' | '1500.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | NONDERIV_TRANS | line 1 / SK 7180644 | TRANS_PRICEPERSHARE | '13' | '13.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | NONDERIV_TRANS | line 1 / SK 7180644 | SHRS_OWND_FOLWNG_TRANS | '1460669' | '1460669.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | NONDERIV_TRANS | line 2 / SK 7180645 | TRANS_SHARES | '100' | '100.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | NONDERIV_TRANS | line 2 / SK 7180645 | TRANS_PRICEPERSHARE | '13' | '13.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | NONDERIV_TRANS | line 2 / SK 7180645 | SHRS_OWND_FOLWNG_TRANS | '1460769' | '1460769.0' | numerically equal, DERA float repr |
| 0001140361-24-029623 | FOOTNOTES | footnote F2 | FOOTNOTE_TXT | 'The reported securities are held directly by ZUU Funders Co. Ltd. ("Funders") and may be deemed to be held indirectly by ZUU Target Fund for SBC Medical Group HD Investment Partnership (the "Fund"), ZUU Co. Ltd. ("ZUU"), and Kazumasa Tomita ("Mr. Tomita" and, together with Funders, the Fund, and ZUU, the "Reporting Persons").  Funders is the operating partner of the Fund and a wholly-owned subsidiary of ZUU.  ZUU is majority owned and controlled by Mr. Tomita.  The filing of this Form 4 shall not be construed as an admission that the Reporting Persons are or were for the purposes of Section 16(a) of the Securities Exchange Act of 1934, as amended, or otherwise the beneficial owners of any of the securities of the issuer reported herein. Pursuant to Rule 16a-1, the Reporting Persons disclaim such beneficial ownership, except to the extent of their pecuniary interest.' | '"The reported securities are held directly by ZUU Funders Co. Ltd. (""Funders"") and may be deemed to be held indirectly by ZUU Target Fund for SBC Medical Group HD Investment Partnership (the ""Fund""), ZUU Co. Ltd. (""ZUU""), and Kazumasa Tomita (""Mr. Tomita"" and, together with Funders, the Fund, and ZUU, the ""Reporting Persons"").  Funders is the operating partner of the Fund and a wholly-owned subsidiary of ZUU.  ZUU is majority owned and controlled by Mr. Tomita.  The filing of this Form 4 shall not be construed as an admission that the Reporting Persons are or were for the purposes of Section 16(a) of the Securities Exchange Act of 1934, as amended, or otherwise the beneficial owners of any of the securities of the issuer reported herein. Pursuant to Rule 16a-1, the Reporting Persons disclaim such beneficial ownership, except to the extent of their pecuniary interest."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001415889-24-015531 | NONDERIV_TRANS | line 2 / SK 7078254 | SHRS_OWND_FOLWNG_TRANS | '13964466.5900' | '13964466.59' | numerically equal, DERA float repr |
| 0001005229-24-000198 | NONDERIV_TRANS | line 1 / SK 7525360 | TRANS_SHARES | '4' | '4.0' | numerically equal, DERA float repr |
| 0001005229-24-000198 | NONDERIV_TRANS | line 2 / SK 7525361 | TRANS_SHARES | '4' | '4.0' | numerically equal, DERA float repr |
| 0001005229-24-000198 | NONDERIV_TRANS | line 3 / SK 7525362 | TRANS_SHARES | '4' | '4.0' | numerically equal, DERA float repr |
| 0001005229-24-000198 | NONDERIV_TRANS | line 4 / SK 7525363 | TRANS_SHARES | '4' | '4.0' | numerically equal, DERA float repr |
| 0001857853-24-000052 | NONDERIV_TRANS | line 1 / SK 8435430 | TRANS_SHARES | '63323' | '63323.0' | numerically equal, DERA float repr |
| 0001857853-24-000052 | NONDERIV_TRANS | line 1 / SK 8435430 | SHRS_OWND_FOLWNG_TRANS | '7263887' | '7263887.0' | numerically equal, DERA float repr |
| 0001857853-24-000052 | NONDERIV_TRANS | line 2 / SK 8435431 | TRANS_SHARES | '165000' | '165000.0' | numerically equal, DERA float repr |
| 0001857853-24-000052 | NONDERIV_TRANS | line 2 / SK 8435431 | SHRS_OWND_FOLWNG_TRANS | '7428887' | '7428887.0' | numerically equal, DERA float repr |
| 0001079973-24-000893 | NONDERIV_TRANS | line 1 / SK 7447927 | TRANS_SHARES | '3400000' | '3400000.0' | numerically equal, DERA float repr |
| 0001079973-24-000893 | NONDERIV_TRANS | line 1 / SK 7447927 | SHRS_OWND_FOLWNG_TRANS | '65114444' | '65114444.0' | numerically equal, DERA float repr |
| 0001079973-24-000893 | NONDERIV_TRANS | line 2 / SK 7447928 | TRANS_SHARES | '3100000' | '3100000.0' | numerically equal, DERA float repr |
| 0001079973-24-000893 | NONDERIV_TRANS | line 2 / SK 7447928 | SHRS_OWND_FOLWNG_TRANS | '68214444' | '68214444.0' | numerically equal, DERA float repr |
| 0001628280-24-030380 | NONDERIV_TRANS | line 1 / SK 7867215 | TRANS_SHARES | '8856' | '8856.0' | numerically equal, DERA float repr |
| 0001628280-24-030380 | NONDERIV_TRANS | line 1 / SK 7867215 | SHRS_OWND_FOLWNG_TRANS | '266374' | '266374.0' | numerically equal, DERA float repr |
| 0001628280-24-030380 | NONDERIV_TRANS | line 2 / SK 7867216 | TRANS_SHARES | '3176' | '3176.0' | numerically equal, DERA float repr |
| 0001628280-24-030380 | NONDERIV_TRANS | line 2 / SK 7867216 | TRANS_PRICEPERSHARE | '13' | '13.0' | numerically equal, DERA float repr |
| 0001628280-24-030380 | NONDERIV_TRANS | line 2 / SK 7867216 | SHRS_OWND_FOLWNG_TRANS | '269550' | '269550.0' | numerically equal, DERA float repr |
| 0001437749-24-015533 | NONDERIV_TRANS | line 1 / SK 8480496 | TRANS_SHARES | '3' | '3.0' | numerically equal, DERA float repr |
| 0001437749-24-015533 | NONDERIV_TRANS | line 1 / SK 8480496 | SHRS_OWND_FOLWNG_TRANS | '1084983' | '1084983.0' | numerically equal, DERA float repr |
| 0000950170-24-058645 | NONDERIV_TRANS | line 1 / SK 8369744 | TRANS_SHARES | '500000' | '500000.0' | numerically equal, DERA float repr |
| 0000950170-24-058645 | NONDERIV_TRANS | line 1 / SK 8369744 | SHRS_OWND_FOLWNG_TRANS | '31025291' | '31025291.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 1 / SK 7666620 | TRANS_SHARES | '2' | '2.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 1 / SK 7666620 | SHRS_OWND_FOLWNG_TRANS | '315560' | '315560.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 2 / SK 7666621 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 2 / SK 7666621 | SHRS_OWND_FOLWNG_TRANS | '5461' | '5461.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 3 / SK 7666622 | TRANS_SHARES | '3' | '3.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 3 / SK 7666622 | SHRS_OWND_FOLWNG_TRANS | '7641' | '7641.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 4 / SK 7666623 | TRANS_SHARES | '2' | '2.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 4 / SK 7666623 | SHRS_OWND_FOLWNG_TRANS | '5432' | '5432.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 5 / SK 7666624 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 5 / SK 7666624 | SHRS_OWND_FOLWNG_TRANS | '130243' | '130243.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 6 / SK 7666625 | TRANS_SHARES | '3' | '3.0' | numerically equal, DERA float repr |
| 0001437749-24-011739 | NONDERIV_TRANS | line 6 / SK 7666625 | SHRS_OWND_FOLWNG_TRANS | '591864' | '591864.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 1 / SK 7070495 | TRANS_SHARES | '1828009' | '1828009.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 1 / SK 7070495 | SHRS_OWND_FOLWNG_TRANS | '14973187' | '14973187.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 2 / SK 7070496 | TRANS_SHARES | '996300' | '996300.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 2 / SK 7070496 | SHRS_OWND_FOLWNG_TRANS | '15969487' | '15969487.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 3 / SK 7070497 | TRANS_SHARES | '622346' | '622346.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | NONDERIV_TRANS | line 3 / SK 7070497 | SHRS_OWND_FOLWNG_TRANS | '16591833' | '16591833.0' | numerically equal, DERA float repr |
| 0000950170-24-056034 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $9.21 to $9.96, inclusive. The reporting persons undertake to provide to Vestis Corporation (the "Issuer"), any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the ranges set forth in footnotes (1), (4), and (5) to this Form 4.' | '"The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $9.21 to $9.96, inclusive. The reporting persons undertake to provide to Vestis Corporation (the ""Issuer""), any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the ranges set forth in footnotes (1), (4), and (5) to this Form 4."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0000950170-24-056034 | FOOTNOTES | footnote F2 | FOOTNOTE_TXT | 'Investment funds advised by Corvex Management LP ("Corvex") directly hold 16,591,833 shares of common stock of the Issuer reported herein. Mr. Meister may be deemed to indirectly beneficially own these shares by virtue of Mr. Meister\'s control of the general partner of Corvex.' | '"Investment funds advised by Corvex Management LP (""Corvex"") directly hold 16,591,833 shares of common stock of the Issuer reported herein. Mr. Meister may be deemed to indirectly beneficially own these shares by virtue of Mr. Meister\'s control of the general partner of Corvex."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001062993-24-011359 | NONDERIV_TRANS | line 1 / SK 7285235 | TRANS_SHARES | '10000' | '10000.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | NONDERIV_TRANS | line 1 / SK 7285235 | SHRS_OWND_FOLWNG_TRANS | '107981' | '107981.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | NONDERIV_TRANS | line 2 / SK 7285236 | TRANS_SHARES | '10000' | '10000.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | NONDERIV_TRANS | line 2 / SK 7285236 | SHRS_OWND_FOLWNG_TRANS | '117981' | '117981.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | NONDERIV_TRANS | line 3 / SK 7285237 | TRANS_SHARES | '10000' | '10000.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | NONDERIV_TRANS | line 3 / SK 7285237 | SHRS_OWND_FOLWNG_TRANS | '127981' | '127981.0' | numerically equal, DERA float repr |
| 0001062993-24-011359 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'Global GP LLC is purchasing common units for the purpose of satisfying obligations pursuant to awards previously granted to directors and officers under the Global Partners LP Long-Term Incentive Plan ("LTIP"). The reporting person disclaims any pecuniary interest in these securities, and this report shall not be deemed an admission that the reporting person is the beneficial owner of the securities for the purpose of Section 16.' | '"Global GP LLC is purchasing common units for the purpose of satisfying obligations pursuant to awards previously granted to directors and officers under the Global Partners LP Long-Term Incentive Plan (""LTIP""). The reporting person disclaims any pecuniary interest in these securities, and this report shall not be deemed an admission that the reporting person is the beneficial owner of the securities for the purpose of Section 16."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001437749-19-011246 | NONDERIV_TRANS | line 1 / SK 692779 | TRANS_SHARES | '200000' | '200000.0' | numerically equal, DERA float repr |
| 0001437749-19-011246 | NONDERIV_TRANS | line 1 / SK 692779 | SHRS_OWND_FOLWNG_TRANS | '1307770' | '1307770.0' | numerically equal, DERA float repr |
| 0001437749-19-011246 | DERIV_TRANS | line 1 / SK 271250 | TRANS_SHARES | '200000' | '200000.0' | numerically equal, DERA float repr |
| 0001437749-19-011246 | DERIV_TRANS | line 1 / SK 271250 | SHRS_OWND_FOLWNG_TRANS | '200000' | '200000.0' | numerically equal, DERA float repr |
| 0001437749-19-011246 | DERIV_TRANS | line 1 / SK 271250 | CONV_EXERCISE_PRICE | '0.30' | '0.3' | numerically equal, DERA float repr |
| 0001437749-19-011246 | DERIV_TRANS | line 1 / SK 271250 | UNDLYNG_SEC_SHARES | '200000' | '200000.0' | numerically equal, DERA float repr |
| 0001437749-19-011246 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'The reported securities consist of 200,000 "Units" purchased by the reporting person for $0.25 per Unit.  Each Unit consists of one share of Common Stock and a warrant to purchase one share of Common Stock.' | '"The reported securities consist of 200,000 ""Units"" purchased by the reporting person for $0.25 per Unit.  Each Unit consists of one share of Common Stock and a warrant to purchase one share of Common Stock."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0000902664-19-002888 | NONDERIV_TRANS | line 1 / SK 661012 | TRANS_SHARES | '170844' | '170844.0' | numerically equal, DERA float repr |
| 0000902664-19-002888 | NONDERIV_TRANS | line 1 / SK 661012 | SHRS_OWND_FOLWNG_TRANS | '5225017' | '5225017.0' | numerically equal, DERA float repr |
| 0000902664-19-002888 | FOOTNOTES | footnote F1 | FOOTNOTE_TXT | 'This Form 4 is filed by Elliott Associates, L.P. (the "Reporting Person"). The Reporting Person may be deemed to be a member of a Section 13(d) group that collectively beneficially owns more than 10% of the Issuer\'s outstanding common stock. The Reporting Person disclaims beneficial ownership of the securities reported herein except to the extent of its pecuniary interest therein.' | '"This Form 4 is filed by Elliott Associates, L.P. (the ""Reporting Person""). The Reporting Person may be deemed to be a member of a Section 13(d) group that collectively beneficially owns more than 10% of the Issuer\'s outstanding common stock. The Reporting Person disclaims beneficial ownership of the securities reported herein except to the extent of its pecuniary interest therein."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0001209191-19-026088 | NONDERIV_TRANS | line 1 / SK 424811 | TRANS_SHARES | '1000' | '1000.0' | numerically equal, DERA float repr |
| 0001209191-19-026088 | NONDERIV_TRANS | line 1 / SK 424811 | SHRS_OWND_FOLWNG_TRANS | '1000' | '1000.0' | numerically equal, DERA float repr |
| 0001628280-24-014877 | NONDERIV_TRANS | line 1 / SK 8410817 | TRANS_SHARES | '3509' | '3509.0' | numerically equal, DERA float repr |
| 0001628280-24-014877 | NONDERIV_TRANS | line 1 / SK 8410817 | SHRS_OWND_FOLWNG_TRANS | '41259' | '41259.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 1 / SK 522369 | TRANS_SHARES | '105' | '105.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 1 / SK 522369 | SHRS_OWND_FOLWNG_TRANS | '119328' | '119328.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 2 / SK 522370 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 2 / SK 522370 | SHRS_OWND_FOLWNG_TRANS | '525' | '525.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 3 / SK 522371 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 3 / SK 522371 | SHRS_OWND_FOLWNG_TRANS | '622' | '622.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 4 / SK 522372 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 4 / SK 522372 | SHRS_OWND_FOLWNG_TRANS | '621' | '621.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 5 / SK 522373 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 5 / SK 522373 | SHRS_OWND_FOLWNG_TRANS | '621' | '621.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 6 / SK 522374 | TRANS_SHARES | '153' | '153.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 6 / SK 522374 | SHRS_OWND_FOLWNG_TRANS | '119481' | '119481.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 7 / SK 522375 | TRANS_SHARES | '1' | '1.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 7 / SK 522375 | SHRS_OWND_FOLWNG_TRANS | '526' | '526.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 8 / SK 522376 | TRANS_SHARES | '2' | '2.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 8 / SK 522376 | SHRS_OWND_FOLWNG_TRANS | '624' | '624.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 9 / SK 522377 | TRANS_SHARES | '2' | '2.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 9 / SK 522377 | SHRS_OWND_FOLWNG_TRANS | '623' | '623.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 10 / SK 522378 | TRANS_SHARES | '2' | '2.0' | numerically equal, DERA float repr |
| 0001127602-19-022773 | NONDERIV_TRANS | line 10 / SK 522378 | SHRS_OWND_FOLWNG_TRANS | '623' | '623.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 1 / SK 740495 | TRANS_SHARES | '59101' | '59101.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 1 / SK 740495 | TRANS_PRICEPERSHARE | '0.00' | '0.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 1 / SK 740495 | SHRS_OWND_FOLWNG_TRANS | '59101' | '59101.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 2 / SK 740496 | TRANS_SHARES | '19444' | '19444.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 2 / SK 740496 | TRANS_PRICEPERSHARE | '18.00' | '18.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 2 / SK 740496 | SHRS_OWND_FOLWNG_TRANS | '78545' | '78545.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 3 / SK 740497 | TRANS_SHARES | '101324' | '101324.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 3 / SK 740497 | TRANS_PRICEPERSHARE | '0.00' | '0.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | NONDERIV_TRANS | line 3 / SK 740497 | SHRS_OWND_FOLWNG_TRANS | '101324' | '101324.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | DERIV_TRANS | line 1 / SK 290200 | TRANS_SHARES | '101324' | '101324.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | DERIV_TRANS | line 1 / SK 290200 | TRANS_PRICEPERSHARE | '0.00' | '0.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | DERIV_TRANS | line 1 / SK 290200 | SHRS_OWND_FOLWNG_TRANS | '101324' | '101324.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | DERIV_TRANS | line 1 / SK 290200 | CONV_EXERCISE_PRICE | '0.00' | '0.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | DERIV_TRANS | line 1 / SK 290200 | UNDLYNG_SEC_SHARES | '101324' | '101324.0' | numerically equal, DERA float repr |
| 0000899243-19-011176 | FOOTNOTES | footnote F2 | FOOTNOTE_TXT | 'Reporting Person purchased the shares of Class A common stock reported herein directly from the underwriters in connection with the Issuer\'s initial public offering (the "Offering").' | '"Reporting Person purchased the shares of Class A common stock reported herein directly from the underwriters in connection with the Issuer\'s initial public offering (the ""Offering"")."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |
| 0000899243-19-011176 | FOOTNOTES | footnote F4 | FOOTNOTE_TXT | 'Upon the closing of the Offering, (i) the Limited Liability Company Agreement of Brigham Minerals Holdings, LLC ("BMH LLC"), of which the Issuer is the managing member, was amended and restated (as amended and restated, the "BMH LLC Agreement") to, among other things, convert all of the membership interests in BMH LLC held by its existing owners, into a single class of units in BMH LLC referred to as BMH LLC Units and (ii) BMH LLC distributed to its members, including the Reporting Person, one share of Class B common stock for each BMH LLC Unit held by such members.' | '"Upon the closing of the Offering, (i) the Limited Liability Company Agreement of Brigham Minerals Holdings, LLC (""BMH LLC""), of which the Issuer is the managing member, was amended and restated (as amended and restated, the ""BMH LLC Agreement"") to, among other things, convert all of the membership interests in BMH LLC held by its existing owners, into a single class of units in BMH LLC referred to as BMH LLC Units and (ii) BMH LLC distributed to its members, including the Reporting Person, one share of Class B common stock for each BMH LLC Unit held by such members."' | DERA CSV-style quoting ("..." with doubled "") inside a TSV |

## 3. `quality_events` disparados sobre el Golden Set

| Severidad | Código | Cantidad |
|---|---|---|
| info | date_with_suffix | 2 |
| warning | late_filing_gt_365d | 1 |
| warning | p_not_acquisition | 1 |
| warning | p_price_null | 1 |
| warning | p_price_zero | 2 |
| warning | p_shares_null_or_non_positive | 2 |

Listado completo:

| Accession | Severidad | Código | Campo | Mensaje |
|---|---|---|---|---|
| 0000919574-19-002762 | warning | p_price_zero | nonDerivativeTransaction[2].transactionPricePerShare | P transaction with price 0 |
| 0000919574-19-002762 | warning | p_shares_null_or_non_positive | nonDerivativeTransaction[2].transactionShares | P transaction shares=0 |
| 0000919574-19-002762 | warning | p_price_zero | nonDerivativeTransaction[4].transactionPricePerShare | P transaction with price 0 |
| 0000919574-19-002762 | warning | p_shares_null_or_non_positive | nonDerivativeTransaction[4].transactionShares | P transaction shares=0 |
| 0001640334-19-000758 | info | date_with_suffix | periodOfReport | date carries suffix '2019-05-02-06:00'; kept date part |
| 0001640334-19-000758 | info | date_with_suffix | nonDerivativeTransaction[1].transactionDate | date carries suffix '2019-05-02-06:00'; kept date part |
| 0001437749-19-011246 | warning | p_price_null | nonDerivativeTransaction[1].transactionPricePerShare | P transaction without price (price footnote present) |
| 0001209191-19-026088 | warning | p_not_acquisition | nonDerivativeTransaction[1].transactionAcquiredDisposedCode | P transaction with acquiredDisposedCode='D' |
| 0001628280-24-014877 | warning | late_filing_gt_365d | nonDerivativeTransaction[1].transactionDate | transaction 2020-03-10 is 1486 days before filing 2024-04-04 |

## 4. Flags de footnotes v0 sobre las compras P

Una fila por evidencia (flag disparado → fuente → texto literal que lo disparó). Debajo, las compras P sin ningún flag, con sus footnotes, para auditar falsos negativos.

| Flag | Compras P con flag | de |
|---|---|---|
| fn_mentions_10b5_1 | 27 | 74 |
| fn_mentions_weighted_avg | 27 | 74 |
| fn_mentions_private_placement_or_offering | 6 | 74 |
| fn_mentions_automated_plan | 11 | 74 |
| fn_mentions_units_or_nav | 5 | 74 |
| fn_mentions_no_discretion | 10 | 74 |
| fn_mentions_amendment_reason | 7 | 74 |
| price_range extraído | 27 | 74 |

| Accession | Línea | Flag | Scope | Fuente | Match | Rango | Texto literal |
|---|---|---|---|---|---|---|---|
| 0000097216-19-000127 | 1 | fn_mentions_automated_plan | transaction | F1 | payroll deduction |  | Represents shares purchased through payroll deductions through the Company's Deferred Compensation Plan. |
| 0001144204-19-031054 | 1 | fn_mentions_10b5_1 | transaction | F3 | 10b5-1 |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001144204-19-031054 | 1 | fn_mentions_weighted_avg | transaction | F4 | weighted average | 8.16 to 8.77 | The price reported in Column 4 is the weighted average price. Roivant informed the Reporting Persons that the Common Shares were purchased in multiple transactions at prices ranging from $8.16 to $8.77, inclusive. |
| 0001144204-19-031054 | 1 | fn_mentions_no_discretion | transaction | F3 | not the Reporting Person |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001144204-19-031054 | 2 | fn_mentions_10b5_1 | transaction | F3 | 10b5-1 |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001144204-19-031054 | 2 | fn_mentions_weighted_avg | transaction | F5 | weighted average | 7.67 to 8.39 | The price reported in Column 4 is the weighted average price. Roivant informed the Reporting Persons that the Common Shares were purchased in multiple transactions at prices ranging from $7.67 to $8.39, inclusive. |
| 0001144204-19-031054 | 2 | fn_mentions_no_discretion | transaction | F3 | not the Reporting Person |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001144204-19-031054 | 3 | fn_mentions_10b5_1 | transaction | F3 | 10b5-1 |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001144204-19-031054 | 3 | fn_mentions_weighted_avg | transaction | F6 | weighted average | 7.65 to 8.00 | The price reported in Column 4 is the weighted average price. Roivant informed the Reporting Persons that the Common Shares were purchased in multiple transactions at prices ranging from $7.65 to $8.00, inclusive. |
| 0001144204-19-031054 | 3 | fn_mentions_no_discretion | transaction | F3 | not the Reporting Person |  | Roivant informed the Reporting Persons that the transaction was a series of open market purchases made by Roivant under a trading plan established by Roivant pursuant to Rule 10b5-1 under the Securities Exchange Act of 1934, as amended, and in accordance with the safe harbor of Rule 10b-18 under the Securities Exchange Act of 1934, as amended. The purchases were made by Roivant and not the Reporting Persons. |
| 0001104659-19-019002 | 1 | fn_mentions_weighted_avg | transaction | F1 | weighted average | 1.51 to 1.55 | The price reported in Column 4 is a weighted average price. These shares were acquired in multiple transactions at prices ranging from $1.51 to $1.55, inclusive. The reporting person undertakes to provide to Agile Therapeutics, Inc., any security holder of Agile Therapeutics, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares sold at each separate price within the ranges set forth in this footnote. |
| 0001104659-19-019002 | 1 | fn_mentions_amendment_reason | remarks | remarks | Amended |  | *This Amended Form 4 is being filed solely to correct the ''Date of Earliest Transaction Required to be Reported'', which was initially reported as 01/29/2019; the correct date is 03/25/2019, when the transaction occurred. |
| 0001127602-19-015227 | 1 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 1 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 64.97 to 64.99 | 2019-Apr-9-Weighted Average - Share Price represents average price between $64.97 and $64.99. |
| 0001127602-19-015227 | 2 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 2 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 64.97 to 64.99 | 2019-Apr-9-Weighted Average - Share Price represents average price between $64.97 and $64.99. |
| 0001127602-19-015227 | 3 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 3 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 64.97 to 64.99 | 2019-Apr-9-Weighted Average - Share Price represents average price between $64.97 and $64.99. |
| 0001127602-19-015227 | 4 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 4 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 64.97 to 64.99 | 2019-Apr-9-Weighted Average - Share Price represents average price between $64.97 and $64.99. |
| 0001127602-19-015227 | 5 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 5 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 64.97 to 64.99 | 2019-Apr-9-Weighted Average - Share Price represents average price between $64.97 and $64.99. |
| 0001127602-19-015227 | 6 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 6 | fn_mentions_weighted_avg | transaction | F4 | Weighted Average | 64.85 to 64.99 | 2019-Apr-10-Weighted Average - Share Price represents average price between $64.85 and $64.99. |
| 0001127602-19-015227 | 7 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan |
| 0001127602-19-015227 | 7 | fn_mentions_weighted_avg | transaction | F4 | Weighted Average | 64.85 to 64.99 | 2019-Apr-10-Weighted Average - Share Price represents average price between $64.85 and $64.99. |
| 0001640334-19-000758 | 1 | fn_mentions_private_placement_or_offering | transaction | F1 | private placement |  | Includes 11,100 shares of the Issuer's common stock acquired by the Reporting Person in connection with a private placement effected as of May 2, 2019. |
| 0001127602-19-022696 | 1 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022696 | 2 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001179110-19-004928 | 1 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001179110-19-004928 | 1 | fn_mentions_automated_plan | transaction | F1 | stock purchase plan |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001179110-19-004928 | 2 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001179110-19-004928 | 2 | fn_mentions_automated_plan | transaction | F1 | stock purchase plan |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001179110-19-004928 | 3 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001179110-19-004928 | 3 | fn_mentions_automated_plan | transaction | F1 | stock purchase plan |  | On April 10-12, 2019, the Reporting Person purchased an aggregate of 7,307 shares of common stock of Safehold Inc. (NYSE:SAFE), in open market transactions pursuant to a Rule 10b5-1 stock purchase plan adopted by the Reporting Person on January 19, 2019. |
| 0001638397-24-000006 | 1 | fn_mentions_units_or_nav | transaction | F1 | net asset value |  | The effective purchase date of these shares is April 2, 2024, however, the number of shares purchased was not known until the net asset value of the fund was finalized on April 15, 2024. |
| 0000950170-24-070639 | 1 | fn_mentions_private_placement_or_offering | transaction | F1 | subscription agreement |  | Represents a purchase of securities from the issuer in the form of a capital call. Under the terms of subscription agreements between the reporting persons and the issuer, the reporting persons are required to fund drawdowns to purchase shares of the issuer's common stock up to the amount of their respective capital commitments on an as-needed basis with a minimum ten business days' prior notice to the reporting persons. |
| 0000950170-24-070639 | 2 | fn_mentions_private_placement_or_offering | transaction | F1 | subscription agreement |  | Represents a purchase of securities from the issuer in the form of a capital call. Under the terms of subscription agreements between the reporting persons and the issuer, the reporting persons are required to fund drawdowns to purchase shares of the issuer's common stock up to the amount of their respective capital commitments on an as-needed basis with a minimum ten business days' prior notice to the reporting persons. |
| 0001415889-24-015531 | 1 | fn_mentions_units_or_nav | transaction | F1 | NAV |  | The number of shares has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 1 | fn_mentions_units_or_nav | transaction | F2 | NAV |  | The price per share has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 1 | fn_mentions_amendment_reason | transaction | F1 | updated to reflect |  | The number of shares has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 1 | fn_mentions_amendment_reason | transaction | F2 | updated to reflect |  | The price per share has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 2 | fn_mentions_units_or_nav | transaction | F3 | NAV |  | The number of shares has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 2 | fn_mentions_units_or_nav | transaction | F4 | NAV |  | The price per share has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 2 | fn_mentions_amendment_reason | transaction | F3 | updated to reflect |  | The number of shares has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001415889-24-015531 | 2 | fn_mentions_amendment_reason | transaction | F4 | updated to reflect |  | The price per share has been updated to reflect updated NAV data received subsequent to the filing date. |
| 0001005229-24-000198 | 1 | fn_mentions_automated_plan | transaction | F1 | dividend reinvestment |  | Shares were acquired under a broker automatic dividend reinvestment plan. |
| 0001005229-24-000198 | 1 | fn_mentions_amendment_reason | post_holding | F3 | amendment |  | This amendment is being filed to correct the amount of securities beneficially owned following the reported transactions due to incorrect Form 4 filed on May 22, 2024 which has been amended on Form 4A filed on June 5, 2024. |
| 0001005229-24-000198 | 2 | fn_mentions_automated_plan | transaction | F1 | dividend reinvestment |  | Shares were acquired under a broker automatic dividend reinvestment plan. |
| 0001005229-24-000198 | 2 | fn_mentions_amendment_reason | post_holding | F3 | amendment |  | This amendment is being filed to correct the amount of securities beneficially owned following the reported transactions due to incorrect Form 4 filed on May 22, 2024 which has been amended on Form 4A filed on June 5, 2024. |
| 0001005229-24-000198 | 3 | fn_mentions_automated_plan | transaction | F1 | dividend reinvestment |  | Shares were acquired under a broker automatic dividend reinvestment plan. |
| 0001005229-24-000198 | 3 | fn_mentions_amendment_reason | post_holding | F3 | amendment |  | This amendment is being filed to correct the amount of securities beneficially owned following the reported transactions due to incorrect Form 4 filed on May 22, 2024 which has been amended on Form 4A filed on June 5, 2024. |
| 0001005229-24-000198 | 4 | fn_mentions_automated_plan | transaction | F1 | dividend reinvestment |  | Shares were acquired under a broker automatic dividend reinvestment plan. |
| 0001005229-24-000198 | 4 | fn_mentions_amendment_reason | post_holding | F3 | amendment |  | This amendment is being filed to correct the amount of securities beneficially owned following the reported transactions due to incorrect Form 4 filed on May 22, 2024 which has been amended on Form 4A filed on June 5, 2024. |
| 0001857853-24-000052 | 1 | fn_mentions_weighted_avg | transaction | F1 | weighted average | 2.14 to 2.25 | The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $2.14 to $2.25. The reporting person undertakes to provide the Issuer, any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth in this footnote. |
| 0001857853-24-000052 | 2 | fn_mentions_weighted_avg | transaction | F2 | weighted average | 2.11 to 2.24 | The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $2.11 to $2.24. The reporting person undertakes to provide the Issuer, any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth in this footnote. |
| 0001079973-24-000893 | 1 | fn_mentions_private_placement_or_offering | transaction | F1 | private placement |  | Shares purchased in private placement of the Company. |
| 0001079973-24-000893 | 2 | fn_mentions_private_placement_or_offering | transaction | F1 | private placement |  | Shares purchased in private placement of the Company. |
| 0001628280-24-030380 | 1 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | This purchase was effected pursuant to a Rule 10b5-1 trading plan adopted by the Reporting Person on December 14, 2023. |
| 0001628280-24-030380 | 2 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | This purchase was effected pursuant to a Rule 10b5-1 trading plan adopted by the Reporting Person on December 14, 2023. |
| 0001839544-24-000028 | 1 | fn_mentions_units_or_nav | transaction | F1 | net asset value |  | This figure is approximate. Due to the timing of the Fund's determination of its net asset value, the price per share, and the number of shares of the Fund that corresponds to, or held as a result of, the purchase cannot be determined at the time of this filing. |
| 0001437749-24-015533 | 1 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares. The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein. Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 1 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 2 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 3 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 4 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 5 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 6 | fn_mentions_no_discretion | post_holding | F1 | does not exercise investment discretion |  | On February 28, 2024, Horizon Kinetics Asset Management LLC (HKAM) filed an amendment to its Schedule 13D, in which it noted beneficial ownership of 1,271,975 shares and Murray Stahl's direct interest in 2,474 shares and his indirect interest in approximately 53,550 shares.  The extent of HKAM's pecuniary interest in the shares beneficially owned is disclosed herein, and the accounts in which Mr. Stahl has a controlling interest are reported as separate line items.  Mr. Stahl does not exercise investment discretion with respect to the securities of the issuer. |
| 0001437749-24-011739 | 6 | fn_mentions_no_discretion | post_holding | F3 | does not participate in investment decisions |  | The amount of common shares of the Issuer reported excludes partnerships and other accounts in which Mr. Stahl has a controlling interest and are reported separately. These accounts are managed by HKAM, in which Mr. Stahl serves as Chairman, Chief Executive Officer and Chief Investment Manager but does not participate in investment decisions with respect to the securities of the Issuer. |
| 0000950170-24-056034 | 1 | fn_mentions_weighted_avg | transaction | F1 | weighted average | 9.21 to 9.96 | The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $9.21 to $9.96, inclusive. The reporting persons undertake to provide to Vestis Corporation (the "Issuer"), any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the ranges set forth in footnotes (1), (4), and (5) to this Form 4. |
| 0000950170-24-056034 | 2 | fn_mentions_weighted_avg | transaction | F4 | weighted average | 10.21 to 10.62 | The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $10.21 to $10.62, inclusive. |
| 0000950170-24-056034 | 3 | fn_mentions_weighted_avg | transaction | F5 | weighted average | 10.02 to 10.66 | The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $10.02 to $10.66, inclusive. |
| 0001062993-24-011359 | 1 | fn_mentions_automated_plan | transaction | F1 | Long-Term Incentive Plan |  | Global GP LLC is purchasing common units for the purpose of satisfying obligations pursuant to awards previously granted to directors and officers under the Global Partners LP Long-Term Incentive Plan ("LTIP"). The reporting person disclaims any pecuniary interest in these securities, and this report shall not be deemed an admission that the reporting person is the beneficial owner of the securities for the purpose of Section 16. |
| 0001062993-24-011359 | 1 | fn_mentions_weighted_avg | transaction | F2 | weighted average | 44.01 to 45.39 | The price reported in Column 4 is a weighted average price. These common units were purchased in multiple transactions at prices ranging from $44.01 to $45.39, inclusive. The reporting person undertakes to provide to Global Partners LP, any security holder of Global Partners LP, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of common units purchased at each separate price within the ranges set forth in this footnote (2) to this Form 4. |
| 0001062993-24-011359 | 2 | fn_mentions_automated_plan | transaction | F1 | Long-Term Incentive Plan |  | Global GP LLC is purchasing common units for the purpose of satisfying obligations pursuant to awards previously granted to directors and officers under the Global Partners LP Long-Term Incentive Plan ("LTIP"). The reporting person disclaims any pecuniary interest in these securities, and this report shall not be deemed an admission that the reporting person is the beneficial owner of the securities for the purpose of Section 16. |
| 0001062993-24-011359 | 2 | fn_mentions_weighted_avg | transaction | F3 | weighted average | 44.49 to 45.23 | The price reported in Column 4 is a weighted average price.  These common units were purchased in multiple transactions at prices ranging from $44.49 to $45.23, inclusive. The reporting person undertakes to provide to Global Partners LP, any security holder of Global Partners LP, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of common units purchased at each separate price within the ranges set forth in this footnote (3) to this Form 4. |
| 0001062993-24-011359 | 3 | fn_mentions_automated_plan | transaction | F1 | Long-Term Incentive Plan |  | Global GP LLC is purchasing common units for the purpose of satisfying obligations pursuant to awards previously granted to directors and officers under the Global Partners LP Long-Term Incentive Plan ("LTIP"). The reporting person disclaims any pecuniary interest in these securities, and this report shall not be deemed an admission that the reporting person is the beneficial owner of the securities for the purpose of Section 16. |
| 0001062993-24-011359 | 3 | fn_mentions_weighted_avg | transaction | F4 | weighted average | 43.97 to 45.75 | The price reported in Column 4 is a weighted average price.  These common units were purchased in multiple transactions at prices ranging from $43.97 to $45.75, inclusive. The reporting person undertakes to provide to Global Partners LP, any security holder of Global Partners LP, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of common units purchased at each separate price within the ranges set forth in this footnote (4) to this Form 4. |
| 0001437749-19-011246 | 1 | fn_mentions_units_or_nav | transaction | F1 | Units + Unit consists of |  | The reported securities consist of 200,000 "Units" purchased by the reporting person for $0.25 per Unit.  Each Unit consists of one share of Common Stock and a warrant to purchase one share of Common Stock. |
| 0001127602-19-022773 | 1 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 2 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 2 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 52.77 to 53.42 | 2019-Jun-21-Weighted Average-Share Price represents average price between $52.77 and $53.42. |
| 0001127602-19-022773 | 3 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 3 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 52.77 to 53.42 | 2019-Jun-21-Weighted Average-Share Price represents average price between $52.77 and $53.42. |
| 0001127602-19-022773 | 4 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 4 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 52.77 to 53.42 | 2019-Jun-21-Weighted Average-Share Price represents average price between $52.77 and $53.42. |
| 0001127602-19-022773 | 5 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 5 | fn_mentions_weighted_avg | transaction | F2 | Weighted Average | 52.77 to 53.42 | 2019-Jun-21-Weighted Average-Share Price represents average price between $52.77 and $53.42. |
| 0001127602-19-022773 | 6 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 7 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 7 | fn_mentions_weighted_avg | transaction | F3 | Weighted Average | 53.41 to 53.99 | 2019-Jun-24-Weighted Average-Share Price represents average price between $53.41 and $53.99. |
| 0001127602-19-022773 | 8 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 8 | fn_mentions_weighted_avg | transaction | F3 | Weighted Average | 53.41 to 53.99 | 2019-Jun-24-Weighted Average-Share Price represents average price between $53.41 and $53.99. |
| 0001127602-19-022773 | 9 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 9 | fn_mentions_weighted_avg | transaction | F3 | Weighted Average | 53.41 to 53.99 | 2019-Jun-24-Weighted Average-Share Price represents average price between $53.41 and $53.99. |
| 0001127602-19-022773 | 10 | fn_mentions_10b5_1 | transaction | F1 | 10b5-1 |  | Shares purchased pursuant to 10b5-1 plan. |
| 0001127602-19-022773 | 10 | fn_mentions_weighted_avg | transaction | F3 | Weighted Average | 53.41 to 53.99 | 2019-Jun-24-Weighted Average-Share Price represents average price between $53.41 and $53.99. |
| 0000899243-19-011176 | 2 | fn_mentions_private_placement_or_offering | transaction | F2 | initial public offering |  | Reporting Person purchased the shares of Class A common stock reported herein directly from the underwriters in connection with the Issuer's initial public offering (the "Offering"). |

### 4.1 Compras P sin ningún flag

| Accession | Línea | Footnotes (literal) | Remarks |
|---|---|---|---|
| 0001209191-19-036114 | 1 | (sin footnotes) |  |
| 0000919574-19-002762 | 1 | [F1] The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the "Master Fund"), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC ("Armistice Capital"), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose. |  |
| 0000919574-19-002762 | 2 | [F1] The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the "Master Fund"), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC ("Armistice Capital"), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose. |  |
| 0000919574-19-002762 | 3 | [F1] The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the "Master Fund"), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC ("Armistice Capital"), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose. |  |
| 0000919574-19-002762 | 4 | [F1] The reported securities are directly owned by Armistice Capital Master Fund Ltd., a Cayman Islands corporation (the "Master Fund"), and may be deemed to be indirectly beneficially owned by Armistice Capital, LLC ("Armistice Capital"), as the investment manager of the Master Fund.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose. |  |
| 0000919574-19-002762 | 5 | [F2] The reported securities are directly owned by a separately managed account client of Armistice Capital, and may be deemed to be indirectly beneficially owned by Armistice Capital as the investment manager of such separately managed account.  The reported securities may also be deemed to be indirectly beneficially owned by Steven Boyd as Managing Member of Armistice Capital.  Armistice Capital and Steven Boyd disclaim beneficial ownership of the reported securities except to the extent of their respective pecuniary interest therein, and this report shall not be deemed an admission that either of them are the beneficial owners of the securities for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, or for any other purpose. |  |
| 0001645873-19-000051 | 1 | (sin footnotes) |  |
| 0001213900-19-011548 | 1 | (sin footnotes) |  |
| 0001318101-24-000004 | 1 | [F1] Total shares includes 106 shares purchased through the DRIP. |  |
| 0001140361-24-029623 | 1 | [F2] The reported securities are held directly by ZUU Funders Co. Ltd. ("Funders") and may be deemed to be held indirectly by ZUU Target Fund for SBC Medical Group HD Investment Partnership (the "Fund"), ZUU Co. Ltd. ("ZUU"), and Kazumasa Tomita ("Mr. Tomita" and, together with Funders, the Fund, and ZUU, the "Reporting Persons").  Funders is the operating partner of the Fund and a wholly-owned subsidiary of ZUU.  ZUU is majority owned and controlled by Mr. Tomita.  The filing of this Form 4 shall not be construed as an admission that the Reporting Persons are or were for the purposes of Section 16(a) of the Securities Exchange Act of 1934, as amended, or otherwise the beneficial owners of any of the securities of the issuer reported herein. Pursuant to Rule 16a-1, the Reporting Persons disclaim such beneficial ownership, except to the extent of their pecuniary interest. |  |
| 0001140361-24-029623 | 2 | [F2] The reported securities are held directly by ZUU Funders Co. Ltd. ("Funders") and may be deemed to be held indirectly by ZUU Target Fund for SBC Medical Group HD Investment Partnership (the "Fund"), ZUU Co. Ltd. ("ZUU"), and Kazumasa Tomita ("Mr. Tomita" and, together with Funders, the Fund, and ZUU, the "Reporting Persons").  Funders is the operating partner of the Fund and a wholly-owned subsidiary of ZUU.  ZUU is majority owned and controlled by Mr. Tomita.  The filing of this Form 4 shall not be construed as an admission that the Reporting Persons are or were for the purposes of Section 16(a) of the Securities Exchange Act of 1934, as amended, or otherwise the beneficial owners of any of the securities of the issuer reported herein. Pursuant to Rule 16a-1, the Reporting Persons disclaim such beneficial ownership, except to the extent of their pecuniary interest. |  |
| 0000950170-24-058645 | 1 | [F1] In addition, WJS Investments Limited, an affiliated entity of Colonial House Capital Limited, beneficially owns 1,128,640 shares of Common stock, $0.01 par value per share, of the Issuer. |  |
| 0000902664-19-002888 | 1 | [F1] This Form 4 is filed by Elliott Associates, L.P. (the "Reporting Person"). The Reporting Person may be deemed to be a member of a Section 13(d) group that collectively beneficially owns more than 10% of the Issuer's outstanding common stock. The Reporting Person disclaims beneficial ownership of the securities reported herein except to the extent of its pecuniary interest therein. ‖ [F2] Securities are owned by The Liverpool Limited Partnership, a Bermuda limited partnership and a wholly-owned subsidiary of the Reporting Person. |  |
| 0001209191-19-026088 | 1 | (sin footnotes) |  |
| 0001628280-24-014877 | 1 | [F1] Reported amount reflects the amount held as of the date of the transaction which include 37,750 restricted stock units granted under the Ares Commercial Real Estate Corporation Amended and Restated 2012 Equity Incentive Plan. Each restricted stock unit represents the right to receive one share of the Issuer's common stock upon vesting. The restricted stock units vest in installments in accordance with the applicable restricted stock unit award agreement. |  |
