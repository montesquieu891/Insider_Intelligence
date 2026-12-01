# Spike 01 — Realidad de SEC DERA Form 3/4/5 y filings EDGAR crudos

Generado automáticamente por `python -m insider_intel.edgar.spike` el 2026-12-01 03:34:49 (UTC). Todo número de este documento sale de los archivos descargados; nada fue editado a mano.

> **Holdout (CLAUDE.md §5):** 2024Q2 pertenece al período bloqueado 2023-2026. Aquí sólo se usa para inspección estructural (esquema, codificación de `aff10b5One`, conteos de filings). No se calcularon retornos, umbrales ni features.

## 0. Fuentes y reproducibilidad

| Trimestre | URL | Bytes | SHA-256 |
|---|---|---|---|
| 2019q2 | https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2019q2_form345.zip | 10594521 | 0d6d5fb5cc922dee8ca7451156a44ba76c5e1db65b02bb6473fe16354087c308 |
| 2024q2 | https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2024q2_form345.zip | 10286787 | 782abee663e466b243f953625ae319da93c3e896816007d5a375e558c94dc7c1 |


Nota: la URL inicialmente indicada (`.../form-345-data-sets/<q>_form345.zip`) devolvió **HTTP 404** para ambos trimestres; la ruta vigente publicada en la página índice oficial es `.../insider-transactions-data-sets/`.

Requests de red en esta ejecución: **0**; cache hits: **28** (rate limit 8 req/s).

Contenido de los zips (archivo, bytes descomprimidos):

- **2019q2**: `DERIV_HOLDING.tsv` (2,760,122), `DERIV_TRANS.tsv` (4,886,920), `FOOTNOTES.tsv` (30,047,900), `insider_transactions_metadata.json` (37,339), `insider_transactions_readme.htm` (745,509), `NONDERIV_HOLDING.tsv` (2,516,779), `NONDERIV_TRANS.tsv` (8,255,688), `OWNER_SIGNATURE.tsv` (4,515,650), `REPORTINGOWNER.tsv` (8,081,024), `SUBMISSION.tsv` (5,532,681)
- **2024q2**: `DERIV_HOLDING.tsv` (1,209,358), `DERIV_TRANS.tsv` (4,550,871), `FOOTNOTES.tsv` (32,008,449), `NONDERIV_HOLDING.tsv` (1,743,544), `NONDERIV_TRANS.tsv` (7,757,856), `OWNER_SIGNATURE.tsv` (4,500,730), `REPORTINGOWNER.tsv` (7,917,935), `SUBMISSION.tsv` (5,649,172), `FORM_345_metadata.json` (39,131), `FORM_345_readme.htm` (393,653)

Diferencia a nivel de archivos: los metadatos/readme cambiaron de nombre (`insider_transactions_metadata.json` / `insider_transactions_readme.htm` en 2019Q2 vs `FORM_345_metadata.json` / `FORM_345_readme.htm` en 2024Q2). Los 8 TSV son los mismos.

## 1. Diff exacto de columnas DERA 2019Q2 vs 2024Q2

| Tabla | Columnas comunes | Sólo 2019q2 | Sólo 2024q2 | Cambió el orden |
|---|---|---|---|---|
| SUBMISSION | 13 | — | AFF10B5ONE | no |
| REPORTINGOWNER | 13 | — | — | no |
| NONDERIV_TRANS | 28 | — | — | no |
| DERIV_TRANS | 42 | — | — | no |
| FOOTNOTES | 3 | — | — | no |

Columnas completas (idénticas salvo lo indicado):

- `SUBMISSION`: `ACCESSION_NUMBER`, `FILING_DATE`, `PERIOD_OF_REPORT`, `DATE_OF_ORIG_SUB`, `NO_SECURITIES_OWNED`, `NOT_SUBJECT_SEC16`, `FORM3_HOLDINGS_REPORTED`, `FORM4_TRANS_REPORTED`, `DOCUMENT_TYPE`, `ISSUERCIK`, `ISSUERNAME`, `ISSUERTRADINGSYMBOL`, `REMARKS`, `AFF10B5ONE`
- `REPORTINGOWNER`: `ACCESSION_NUMBER`, `RPTOWNERCIK`, `RPTOWNERNAME`, `RPTOWNER_RELATIONSHIP`, `RPTOWNER_TITLE`, `RPTOWNER_TXT`, `RPTOWNER_STREET1`, `RPTOWNER_STREET2`, `RPTOWNER_CITY`, `RPTOWNER_STATE`, `RPTOWNER_ZIPCODE`, `RPTOWNER_STATE_DESC`, `FILE_NUMBER`
- `NONDERIV_TRANS`: `ACCESSION_NUMBER`, `NONDERIV_TRANS_SK`, `SECURITY_TITLE`, `SECURITY_TITLE_FN`, `TRANS_DATE`, `TRANS_DATE_FN`, `DEEMED_EXECUTION_DATE`, `DEEMED_EXECUTION_DATE_FN`, `TRANS_FORM_TYPE`, `TRANS_CODE`, `EQUITY_SWAP_INVOLVED`, `EQUITY_SWAP_TRANS_CD_FN`, `TRANS_TIMELINESS`, `TRANS_TIMELINESS_FN`, `TRANS_SHARES`, `TRANS_SHARES_FN`, `TRANS_PRICEPERSHARE`, `TRANS_PRICEPERSHARE_FN`, `TRANS_ACQUIRED_DISP_CD`, `TRANS_ACQUIRED_DISP_CD_FN`, `SHRS_OWND_FOLWNG_TRANS`, `SHRS_OWND_FOLWNG_TRANS_FN`, `VALU_OWND_FOLWNG_TRANS`, `VALU_OWND_FOLWNG_TRANS_FN`, `DIRECT_INDIRECT_OWNERSHIP`, `DIRECT_INDIRECT_OWNERSHIP_FN`, `NATURE_OF_OWNERSHIP`, `NATURE_OF_OWNERSHIP_FN`
- `DERIV_TRANS`: `ACCESSION_NUMBER`, `DERIV_TRANS_SK`, `SECURITY_TITLE`, `SECURITY_TITLE_FN`, `CONV_EXERCISE_PRICE`, `CONV_EXERCISE_PRICE_FN`, `TRANS_DATE`, `TRANS_DATE_FN`, `DEEMED_EXECUTION_DATE`, `DEEMED_EXECUTION_DATE_FN`, `TRANS_FORM_TYPE`, `TRANS_CODE`, `EQUITY_SWAP_INVOLVED`, `EQUITY_SWAP_TRANS_CD_FN`, `TRANS_TIMELINESS`, `TRANS_TIMELINESS_FN`, `TRANS_SHARES`, `TRANS_SHARES_FN`, `TRANS_TOTAL_VALUE`, `TRANS_TOTAL_VALUE_FN`, `TRANS_PRICEPERSHARE`, `TRANS_PRICEPERSHARE_FN`, `TRANS_ACQUIRED_DISP_CD`, `TRANS_ACQUIRED_DISP_CD_FN`, `EXCERCISE_DATE`, `EXCERCISE_DATE_FN`, `EXPIRATION_DATE`, `EXPIRATION_DATE_FN`, `UNDLYNG_SEC_TITLE`, `UNDLYNG_SEC_TITLE_FN`, `UNDLYNG_SEC_SHARES`, `UNDLYNG_SEC_SHARES_FN`, `UNDLYNG_SEC_VALUE`, `UNDLYNG_SEC_VALUE_FN`, `SHRS_OWND_FOLWNG_TRANS`, `SHRS_OWND_FOLWNG_TRANS_FN`, `VALU_OWND_FOLWNG_TRANS`, `VALU_OWND_FOLWNG_TRANS_FN`, `DIRECT_INDIRECT_OWNERSHIP`, `DIRECT_INDIRECT_OWNERSHIP_FN`, `NATURE_OF_OWNERSHIP`, `NATURE_OF_OWNERSHIP_FN`
- `FOOTNOTES`: `ACCESSION_NUMBER`, `FOOTNOTE_ID`, `FOOTNOTE_TXT`

## 2. Conteos agregados

Definiciones: *compras P* = filas de `NONDERIV_TRANS` con `TRANS_CODE='P'` dentro de submissions `4` o `4/A` (las `P` de `DERIV_TRANS` se reportan aparte y nunca se suman). *Owners* = `RPTOWNERCIK` distintos por `ACCESSION_NUMBER`. Rol del comprador = unión de flags de **todos** los reporting owners del filing (categorías mutuamente excluyentes).

| Métrica | 2019q2 | 2024q2 |
|---|---|---|
| Rango FILING_DATE | ('2019-04-01', '2019-06-28') | ('2024-04-01', '2024-06-28') |
| Submissions totales (3/4/5 y enmiendas) | 53007 | 52802 |
| Filings Form 4 | 47698 | 48887 |
| Filings Form 4/A | 985 | 760 |
| Filas P no-derivadas (4 + 4/A) | 11985 | 5560 |
|   · de ellas en Form 4 | 11810 | 5415 |
|   · de ellas en Form 4/A | 175 | 145 |
| Filas P no-derivadas (todas las formas) | 12034 | 5578 |
| Filas P derivadas (DERIV_TRANS, todas las formas) | 232 | 269 |
| Filings 4/4A con ≥1 P no-derivada | 5087 | 3358 |
| Filings 4/4A con >1 reportingOwner | 1312 | 1274 |
| % filings 4/4A con >1 reportingOwner | 2.69 | 2.57 |
| Filings 4/4A con ≥3 reportingOwners | 890 | 774 |
| Filings 4/4A con P y >1 owner | 523 | 389 |
| Filas P con ≥1 footnote de transacción/precio | 7242 | 1851 |

### 2.1 Rol del comprador en compras P (Form 4 + 4/A)

**2019q2**

| Rol | Filas P | % filas | Filings | % filings |
|---|---|---|---|---|
| Officer/Director only | 5294 | 44.17 | 3146 | 61.84 |
| Other only | 3561 | 29.71 | 759 | 14.92 |
| 10% Owner + Officer/Director | 1656 | 13.82 | 530 | 10.42 |
| 10% Owner only | 1474 | 12.3 | 652 | 12.82 |

**2024q2**

| Rol | Filas P | % filas | Filings | % filings |
|---|---|---|---|---|
| Officer/Director only | 3690 | 66.37 | 2405 | 71.62 |
| 10% Owner only | 1019 | 18.33 | 505 | 15.04 |
| 10% Owner + Officer/Director | 702 | 12.63 | 355 | 10.57 |
| Other only | 149 | 2.68 | 93 | 2.77 |

### 2.2 Footnotes de transacción/precio en compras P con palabras clave

| Palabra clave | 2019q2 filas P | 2019q2 filings | 2024q2 filas P | 2024q2 filings |
|---|---|---|---|---|
| weighted average | 4318 | 1550 | 1045 | 705 |
| private | 46 | 33 | 56 | 43 |
| placement | 7 | 7 | 34 | 25 |
| 10b5-1 | 4881 | 1023 | 91 | 58 |

### 2.3 Concentración: top 5 emisores por filas P (Form 4 + 4/A)

**2019q2**

| ISSUERCIK | Emisor | Filas P | % de filas P | Filings |
|---|---|---|---|---|
| 0001173514 | HYSTER-YALE MATERIALS HANDLING, INC. | 3949 | 32.95 | 740 |
| 0001528172 | ENDONOVO THERAPEUTICS, INC. | 302 | 2.52 | 20 |
| 0000944809 | Opko Health, Inc. | 217 | 1.81 | 42 |
| 0001740547 | Urovant Sciences Ltd. | 208 | 1.74 | 66 |
| 0001356090 | INTREXON CORP | 195 | 1.63 | 12 |

**2024q2**

| ISSUERCIK | Emisor | Filas P | % de filas P | Filings |
|---|---|---|---|---|
| 0000919567 | RENN Fund, Inc. | 331 | 5.95 | 65 |
| 0000356037 | CSP INC /MA/ | 111 | 2.0 | 9 |
| 0001811074 | Texas Pacific Land Corp | 111 | 2.0 | 51 |
| 0001318484 | Citi Trends Inc | 74 | 1.33 | 18 |
| 0001552800 | TILE SHOP HOLDINGS, INC. | 55 | 0.99 | 16 |


### 2.4 Distribución de tipos de documento y códigos de transacción

- **2019q2** DOCUMENT_TYPE: [('4', 47698), ('3', 4016), ('4/A', 985), ('5', 155), ('3/A', 151), ('5/A', 2)]
- **2019q2** NONDERIV TRANS_CODE: [('S', 17840), ('A', 17655), ('P', 12034), ('M', 10073), ('F', 8363), ('J', 2375), ('G', 1344), ('C', 1332), ('D', 1217), ('X', 111), ('U', 73), ('I', 70), ('L', 68), ('W', 20), ('Z', 10), ('O', 2)]
- **2024q2** DOCUMENT_TYPE: [('4', 48887), ('3', 3013), ('4/A', 760), ('3/A', 78), ('5', 58), ('5/A', 6)]
- **2024q2** NONDERIV TRANS_CODE: [('S', 20103), ('A', 19074), ('M', 10071), ('F', 9205), ('P', 5578), ('J', 1757), ('D', 1364), ('G', 1284), ('C', 680), ('L', 79), ('I', 76), ('X', 65), ('U', 51), ('W', 21), ('O', 4)]
- **2024q2** `AFF10B5ONE` (todas las submissions): [('0', 35436), ('false', 10025), ('1', 3227), (None, 3091), ('true', 1023)]
- **2024q2** `AFF10B5ONE` (filings 4/4A con P): [('0', 2537), ('false', 690), ('1', 110), ('true', 21)]

## 3. Anomalías y eventos de calidad (sin filtrar)

| Trimestre | Severidad | Check | Conteo | Detalle |
|---|---|---|---|---|
| 2019q2 | warning | relationship_null | 1 | REPORTINGOWNER rows with NULL RPTOWNER_RELATIONSHIP |
| 2019q2 | warning | relationship_non_canonical | 761 | RPTOWNER_RELATIONSHIP not a comma list of the 4 flags (e.g. 'DirectorOther'); values: [('DirectorOther', 282), ('TenPercentOwnerOther', 196), ('Director,TenPercentOwnerOther', 153), ('OfficerOther', 63), ('Director,OfficerOther', 41), ('Director,Officer,TenPercentOwnerOther', 26)] |
| 2019q2 | warning | officer_without_title | 21 | Officer flag set but RPTOWNER_TITLE NULL |
| 2019q2 | info | duplicate_owner_in_accession | 0 | same RPTOWNERCIK repeated within one ACCESSION_NUMBER |
| 2019q2 | info | submission_without_owner | 0 | SUBMISSION rows with no REPORTINGOWNER row |
| 2019q2 | info | owner_without_submission | 0 | REPORTINGOWNER rows whose ACCESSION_NUMBER is absent from SUBMISSION |
| 2019q2 | info | nonderiv_without_submission | 0 | NONDERIV_TRANS rows whose ACCESSION_NUMBER is absent from SUBMISSION |
| 2019q2 | info | filing_date_unparseable | 0 | FILING_DATE not parseable as DD-MON-YYYY |
| 2019q2 | info | trans_date_unparseable | 0 | NONDERIV TRANS_DATE not parseable as DD-MON-YYYY |
| 2019q2 | warning | p_trans_date_after_filing | 3 | P rows with TRANS_DATE later than FILING_DATE (incoherent) |
| 2019q2 | warning | p_trans_date_gt_2y_before_filing | 46 | P rows with TRANS_DATE more than 2 years before FILING_DATE |
| 2019q2 | warning | p_price_null | 40 | P rows with NULL TRANS_PRICEPERSHARE |
| 2019q2 | info | p_price_null_with_footnote | 40 | P rows with NULL price but a price footnote (price may be in the footnote) |
| 2019q2 | warning | p_price_zero | 155 | P rows with TRANS_PRICEPERSHARE = 0 |
| 2019q2 | info | p_price_non_numeric | 0 | P rows with non-numeric TRANS_PRICEPERSHARE |
| 2019q2 | warning | p_shares_null_or_zero | 87 | P rows with NULL / zero / non-numeric TRANS_SHARES |
| 2019q2 | warning | p_not_acquisition | 26 | P rows whose TRANS_ACQUIRED_DISP_CD is not 'A' |
| 2019q2 | warning | p_shares_after_null | 16 | P rows with NULL SHRS_OWND_FOLWNG_TRANS (blocks shares_bought/shares_after) |
| 2019q2 | warning | p_shares_after_lt_bought | 6 | P rows with shares owned after < shares bought |
| 2019q2 | info | p_in_non_form4 | 49 | P rows inside Forms 3/5 (excluded from Form 4 aggregates) |
| 2019q2 | info | p_trans_form_type_mismatch | 37 | P rows in Form 4/4A whose TRANS_FORM_TYPE is not '4' |
| 2019q2 | info | p_dangling_footnote_ref | 0 | footnote ids referenced by P rows that are missing in FOOTNOTES |
| 2019q2 | info | footnote_html_entities | 9 | FOOTNOTE_TXT rows containing escaped HTML/XML entities (e.g. &quot;) |
| 2019q2 | info | footnote_empty | 0 | FOOTNOTES rows with empty text |
| 2024q2 | warning | relationship_null | 16 | REPORTINGOWNER rows with NULL RPTOWNER_RELATIONSHIP |
| 2024q2 | info | relationship_non_canonical | 0 | RPTOWNER_RELATIONSHIP not a comma list of the 4 flags (e.g. 'DirectorOther') |
| 2024q2 | warning | officer_without_title | 3 | Officer flag set but RPTOWNER_TITLE NULL |
| 2024q2 | info | duplicate_owner_in_accession | 0 | same RPTOWNERCIK repeated within one ACCESSION_NUMBER |
| 2024q2 | info | submission_without_owner | 0 | SUBMISSION rows with no REPORTINGOWNER row |
| 2024q2 | info | owner_without_submission | 0 | REPORTINGOWNER rows whose ACCESSION_NUMBER is absent from SUBMISSION |
| 2024q2 | info | nonderiv_without_submission | 0 | NONDERIV_TRANS rows whose ACCESSION_NUMBER is absent from SUBMISSION |
| 2024q2 | info | filing_date_unparseable | 0 | FILING_DATE not parseable as DD-MON-YYYY |
| 2024q2 | info | trans_date_unparseable | 0 | NONDERIV TRANS_DATE not parseable as DD-MON-YYYY |
| 2024q2 | warning | p_trans_date_after_filing | 2 | P rows with TRANS_DATE later than FILING_DATE (incoherent) |
| 2024q2 | warning | p_trans_date_gt_2y_before_filing | 51 | P rows with TRANS_DATE more than 2 years before FILING_DATE |
| 2024q2 | warning | p_price_null | 47 | P rows with NULL TRANS_PRICEPERSHARE |
| 2024q2 | info | p_price_null_with_footnote | 47 | P rows with NULL price but a price footnote (price may be in the footnote) |
| 2024q2 | warning | p_price_zero | 46 | P rows with TRANS_PRICEPERSHARE = 0 |
| 2024q2 | info | p_price_non_numeric | 0 | P rows with non-numeric TRANS_PRICEPERSHARE |
| 2024q2 | warning | p_shares_null_or_zero | 25 | P rows with NULL / zero / non-numeric TRANS_SHARES |
| 2024q2 | warning | p_not_acquisition | 17 | P rows whose TRANS_ACQUIRED_DISP_CD is not 'A' |
| 2024q2 | warning | p_shares_after_null | 6 | P rows with NULL SHRS_OWND_FOLWNG_TRANS (blocks shares_bought/shares_after) |
| 2024q2 | warning | p_shares_after_lt_bought | 3 | P rows with shares owned after < shares bought |
| 2024q2 | info | p_in_non_form4 | 18 | P rows inside Forms 3/5 (excluded from Form 4 aggregates) |
| 2024q2 | info | p_trans_form_type_mismatch | 28 | P rows in Form 4/4A whose TRANS_FORM_TYPE is not '4' |
| 2024q2 | info | p_dangling_footnote_ref | 0 | footnote ids referenced by P rows that are missing in FOOTNOTES |
| 2024q2 | info | footnote_html_entities | 91 | FOOTNOTE_TXT rows containing escaped HTML/XML entities (e.g. &quot;) |
| 2024q2 | info | footnote_empty | 0 | FOOTNOTES rows with empty text |
| 2024q2 | info | aff10b5one_null | 0 | Form 4/4A with NULL AFF10B5ONE in a post-2023-04-01 quarter |
| 2024q2 | warning | aff10b5one_mixed_encoding | 4 | distinct non-null AFF10B5ONE encodings (expected 2 for a boolean) |

Eventos a nivel filing (muestra descargada):

Ninguno.

## 4. Muestra determinística descargada

Selección: por caso, `ORDER BY md5(ACCESSION_NUMBER)` sin repetir accessions. Archivos completos `.txt` (SGML + XML) en `data/raw/filings/<issuer_cik>/`. `ACCEPTANCE-DATETIME` se interpreta como hora del Este (reloj de EDGAR) y se convierte con `zoneinfo('America/New_York')` → UTC.

| Accession | Q | Tipo (SGML) | FILED AS OF | ACCEPTANCE (ET) | ACCEPTANCE (UTC) | Owners XML | Filas P (XML) | Caso borde |
|---|---|---|---|---|---|---|---|---|
| 0000097216-19-000127 | 2019q2 | 4 | 20190513 | 2019-05-13 17:28:34 EDT | 2019-05-13 21:28:34 | 1 (DERA 1, SGML 1) | 1 | a) P single Officer CEO/CFO |
| 0001209191-19-036114 | 2019q2 | 4 | 20190611 | 2019-06-11 16:55:18 EDT | 2019-06-11 20:55:18 | 1 (DERA 1, SGML 1) | 1 | a) P single Officer CEO/CFO |
| 0000919574-19-002762 | 2019q2 | 4 | 20190405 | 2019-04-05 18:04:13 EDT | 2019-04-05 22:04:13 | 3 (DERA 3, SGML 3) | 5 | b) joint filing >=3 owners + P |
| 0001144204-19-031054 | 2019q2 | 4 | 20190614 | 2019-06-14 18:10:59 EDT | 2019-06-14 22:10:59 | 3 (DERA 3, SGML 3) | 3 | b) joint filing >=3 owners + P |
| 0001104659-19-019002 | 2019q2 | 4/A | 20190401 | 2019-04-01 17:02:34 EDT | 2019-04-01 21:02:34 | 1 (DERA 1, SGML 1) | 1 | c) Form 4/A with P |
| 0001645873-19-000051 | 2019q2 | 4/A | 20190530 | 2019-05-30 16:09:18 EDT | 2019-05-30 20:09:18 | 1 (DERA 1, SGML 1) | 1 | c) Form 4/A with P |
| 0001127602-19-015227 | 2019q2 | 4 | 20190411 | 2019-04-11 13:17:57 EDT | 2019-04-11 17:17:57 | 1 (DERA 1, SGML 1) | 7 | d) P footnote 'weighted average' |
| 0001640334-19-000758 | 2019q2 | 4 | 20190506 | 2019-05-06 19:55:00 EDT | 2019-05-06 23:55:00 | 1 (DERA 1, SGML 1) | 1 | d) P footnote 'private placement' |
| 0001127602-19-022696 | 2019q2 | 4 | 20190625 | 2019-06-25 11:16:00 EDT | 2019-06-25 15:16:00 | 1 (DERA 1, SGML 1) | 2 | d) P footnote '10b5-1' |
| 0001213900-19-011548 | 2019q2 | 4 | 20190626 | 2019-06-26 17:28:34 EDT | 2019-06-26 21:28:34 | 1 (DERA 1, SGML 1) | 1 | f) P by 10% Owner only |
| 0001179110-19-004928 | 2019q2 | 4 | 20190412 | 2019-04-12 16:34:57 EDT | 2019-04-12 20:34:57 | 1 (DERA 1, SGML 1) | 3 | f) P by 10% Owner only |
| 0001318101-24-000004 | 2024q2 | 4 | 20240607 | 2024-06-07 10:01:31 EDT | 2024-06-07 14:01:31 | 1 (DERA 1, SGML 1) | 1 | a) P single Officer CEO/CFO |
| 0001638397-24-000006 | 2024q2 | 4 | 20240416 | 2024-04-16 16:22:45 EDT | 2024-04-16 20:22:45 | 1 (DERA 1, SGML 1) | 1 | a) P single Officer CEO/CFO |
| 0000950170-24-070639 | 2024q2 | 4 | 20240607 | 2024-06-07 16:13:47 EDT | 2024-06-07 20:13:47 | 7 (DERA 7, SGML 7) | 2 | b) joint filing >=3 owners + P |
| 0001140361-24-029623 | 2024q2 | 4 | 20240610 | 2024-06-10 21:00:36 EDT | 2024-06-11 01:00:36 | 4 (DERA 4, SGML 4) | 2 | b) joint filing >=3 owners + P |
| 0001415889-24-015531 | 2024q2 | 4/A | 20240605 | 2024-06-05 14:35:53 EDT | 2024-06-05 18:35:53 | 1 (DERA 1, SGML 1) | 2 | c) Form 4/A with P |
| 0001005229-24-000198 | 2024q2 | 4/A | 20240605 | 2024-06-05 14:52:01 EDT | 2024-06-05 18:52:01 | 1 (DERA 1, SGML 1) | 4 | c) Form 4/A with P |
| 0001857853-24-000052 | 2024q2 | 4 | 20240523 | 2024-05-23 21:57:40 EDT | 2024-05-24 01:57:40 | 1 (DERA 1, SGML 1) | 2 | d) P footnote 'weighted average' |
| 0001079973-24-000893 | 2024q2 | 4 | 20240617 | 2024-06-17 15:13:41 EDT | 2024-06-17 19:13:41 | 1 (DERA 1, SGML 1) | 2 | d) P footnote 'private placement' |
| 0001628280-24-030380 | 2024q2 | 4 | 20240627 | 2024-06-27 18:17:45 EDT | 2024-06-27 22:17:45 | 1 (DERA 1, SGML 1) | 2 | d) P footnote '10b5-1' |
| 0001839544-24-000028 | 2024q2 | 4 | 20240617 | 2024-06-17 14:37:12 EDT | 2024-06-17 18:37:12 | 1 (DERA 1, SGML 1) | 1 | f) P by 10% Owner only |
| 0001437749-24-015533 | 2024q2 | 4 | 20240509 | 2024-05-09 11:19:57 EDT | 2024-05-09 15:19:57 | 1 (DERA 1, SGML 1) | 1 | f) P by 10% Owner only |
| 0000950170-24-058645 | 2024q2 | 4 | 20240513 | 2024-05-13 16:07:41 EDT | 2024-05-13 20:07:41 | 2 (DERA 2, SGML 2) | 1 | e) 10b5-1 flag on (raw 'true') — has P |
| 0001437749-24-011739 | 2024q2 | 4 | 20240411 | 2024-04-11 12:34:46 EDT | 2024-04-11 16:34:46 | 2 (DERA 2, SGML 2) | 6 | e) 10b5-1 flag on (raw '1') — has P |
| 0000950170-24-056034 | 2024q2 | 4 | 20240508 | 2024-05-08 18:43:20 EDT | 2024-05-08 22:43:20 | 2 (DERA 2, SGML 2) | 3 | e) 10b5-1 flag off (raw 'false') — has P |
| 0001062993-24-011359 | 2024q2 | 4 | 20240528 | 2024-05-28 17:07:32 EDT | 2024-05-28 21:07:32 | 1 (DERA 1, SGML 1) | 3 | e) 10b5-1 flag off (raw '0') — has P |

## 5. Reloj de observabilidad (τ = 0) sobre la muestra

| Medida | Filings | % |
|---|---|---|
| Con ACCEPTANCE-DATETIME | 26 | 100.0 |
| Aceptados ≥ 16:00 ET (post-cierre) | 17 | 65.38 |
| Aceptados < 09:30 ET (pre-apertura) | 0 | 0.0 |
| Aceptados ≥ 22:00 ET | 0 | 0.0 |
| FILED AS OF DATE ≠ fecha ET de aceptación | 0 | 0.0 |

- 2019q2: 9/11 post-cierre (81.82%).

- 2024q2: 8/15 post-cierre (53.33%).

## 6. `<aff10b5One>` en el XML: 2024Q2 vs 2019Q2

| Q | Accession | Caso | Tag | Valor XML crudo | DERA AFF10B5ONE |
|---|---|---|---|---|---|
| 2019q2 | 0000097216-19-000127 | a) P single Officer CEO/CFO | AUSENTE | None | None |
| 2019q2 | 0001209191-19-036114 | a) P single Officer CEO/CFO | AUSENTE | None | None |
| 2019q2 | 0000919574-19-002762 | b) joint filing >=3 owners + P | AUSENTE | None | None |
| 2019q2 | 0001144204-19-031054 | b) joint filing >=3 owners + P | AUSENTE | None | None |
| 2019q2 | 0001104659-19-019002 | c) Form 4/A with P | AUSENTE | None | None |
| 2019q2 | 0001645873-19-000051 | c) Form 4/A with P | AUSENTE | None | None |
| 2019q2 | 0001127602-19-015227 | d) P footnote 'weighted average' | AUSENTE | None | None |
| 2019q2 | 0001640334-19-000758 | d) P footnote 'private placement' | AUSENTE | None | None |
| 2019q2 | 0001127602-19-022696 | d) P footnote '10b5-1' | AUSENTE | None | None |
| 2019q2 | 0001213900-19-011548 | f) P by 10% Owner only | AUSENTE | None | None |
| 2019q2 | 0001179110-19-004928 | f) P by 10% Owner only | AUSENTE | None | None |
| 2024q2 | 0001318101-24-000004 | a) P single Officer CEO/CFO | presente | '0' | '0' |
| 2024q2 | 0001638397-24-000006 | a) P single Officer CEO/CFO | presente | '0' | '0' |
| 2024q2 | 0000950170-24-070639 | b) joint filing >=3 owners + P | presente | 'false' | 'false' |
| 2024q2 | 0001140361-24-029623 | b) joint filing >=3 owners + P | presente | 'false' | 'false' |
| 2024q2 | 0001415889-24-015531 | c) Form 4/A with P | presente | '0' | '0' |
| 2024q2 | 0001005229-24-000198 | c) Form 4/A with P | presente | '0' | '0' |
| 2024q2 | 0001857853-24-000052 | d) P footnote 'weighted average' | presente | '0' | '0' |
| 2024q2 | 0001079973-24-000893 | d) P footnote 'private placement' | presente | '0' | '0' |
| 2024q2 | 0001628280-24-030380 | d) P footnote '10b5-1' | presente | '1' | '1' |
| 2024q2 | 0001839544-24-000028 | f) P by 10% Owner only | presente | '0' | '0' |
| 2024q2 | 0001437749-24-015533 | f) P by 10% Owner only | presente | '0' | '0' |
| 2024q2 | 0000950170-24-058645 | e) 10b5-1 flag on (raw 'true') | presente | 'true' | 'true' |
| 2024q2 | 0001437749-24-011739 | e) 10b5-1 flag on (raw '1') | presente | '1' | '1' |
| 2024q2 | 0000950170-24-056034 | e) 10b5-1 flag off (raw 'false') | presente | 'false' | 'false' |
| 2024q2 | 0001062993-24-011359 | e) 10b5-1 flag off (raw '0') | presente | '0' | '0' |

- 2019q2: tag presente en 0/11 XML.

- 2024q2: tag presente en 15/15 XML.

Extracto crudo (0000950170-24-058645):

```xml

            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>

    <aff10b5One>true</aff10b5One>

    <nonDerivativeTable>
        <nonDerivativeTransaction>
            <securityTitle>
                <value>Common
```

## 7. Estructura de `<reportingOwner>` en un joint filing (extracto crudo)

Accession `0000950170-24-070639` (2024q2), 7 bloques `<reportingOwner>` en el XML; DERA relationships: `TenPercentOwner | TenPercentOwner | TenPercentOwner | TenPercentOwner | TenPercentOwner | TenPercentOwner | TenPercentOwner`. URL: https://www.sec.gov/Archives/edgar/data/1849894/000095017024070639/0000950170-24-070639.txt

```xml
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001105497</rptOwnerCik>
            <rptOwnerName>MSD CAPITAL L P</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001961108</rptOwnerCik>
            <rptOwnerName>MSD Portfolio L.P. - MSD Personal Income</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001134557</rptOwnerCik>
            <rptOwnerName>MSD PORTFOLIO L P INVESTMENT</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001914199</rptOwnerCik>
            <rptOwnerName>Noble Environmental Investments, LLC</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0000908724</rptOwnerCik>
            <rptOwnerName>DELL MICHAEL S</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE DELL WAY</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>ROUND ROCK</rptOwnerCity>
            <rptOwnerState>TX</rptOwnerState>
            <rptOwnerZipCode>78682</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001846894</rptOwnerCik>
            <rptOwnerName>LEMKAU GREGG</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
<reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001761864</rptOwnerCik>
            <rptOwnerName>Lisker Marc R</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>ONE VANDERBILT AVENUE, 26TH FLOOR</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>NEW YORK</rptOwnerCity>
            <rptOwnerState>NY</rptOwnerState>
            <rptOwnerZipCode>10017</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>false</isDirector>
            <isOfficer>false</isOfficer>
            <isTenPercentOwner>true</isTenPercentOwner>
            <isOther>false</isOther>
        </reportingOwnerRelationship>
    </reportingOwner>
```

Mismo filing, encabezado SGML (crudo):

```
<SEC-DOCUMENT>0000950170-24-070639.txt : 20240607
<SEC-HEADER>0000950170-24-070639.hdr.sgml : 20240607
<ACCEPTANCE-DATETIME>20240607161347
ACCESSION NUMBER:		0000950170-24-070639
CONFORMED SUBMISSION TYPE:	4
PUBLIC DOCUMENT COUNT:		1
CONFORMED PERIOD OF REPORT:	20240605
FILED AS OF DATE:		20240607
DATE AS OF CHANGE:		20240607

REPORTING-OWNER:	

	OWNER DATA:	
		COMPANY CONFORMED NAME:			DELL MICHAEL S
		CENTRAL INDEX KEY:			0000908724
		ORGANIZATION NAME:           	

	FILING VALUES:
		FORM TYPE:		4
		SEC ACT:		1934 Act
		SEC FILE NUMBER:	814-01481
		FILM NUMBER:		241029539

	MAIL ADDRESS:	
		STREET 1:		C/O DELL INC.
		STREET 2:		ONE DELL WAY
		CITY:			ROUND ROCK
		STATE:			TX
		ZIP:			78682-2244

REPORTING-OWNER:	

	OWNER DATA:	
		COMPANY CONFORMED NAME:			MSD CAPITAL L P
		CENTRAL INDEX KEY:			0001105497
		ORGANIZATION NAME:           	
		STATE OF INCORPORATION:			DE
		FISCAL YEAR END:			1231

	FILING VALUES:
		FORM TYPE:		4
		SEC ACT:		1934 Act
		SEC FILE NUMBER:	814-01481
		FILM NUMBER:		241029543

	BUSINESS ADDRESS:	
		STREET 1:		1 VANDERBILT AVENUE
		STREET 2:		26TH FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017-5407
		BUSINESS PHONE:		212-303-1650

	MAIL ADDRESS:	
		STREET 1:		1 VANDERBILT AVENUE
		STREET 2:		26TH FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017-5407

REPORTING-OWNER:	

	OWNER DATA:	
		COMPANY CONFORMED NAME:			MSD PORTFOLIO L P INVESTMENT
		CENTRAL INDEX KEY:			0001134557
		ORGANIZATION NAME:           	
		STATE OF INCORPORATION:			DE
		FISCAL YEAR END:			1231

	FILING VALUES:
		FORM TYPE:		4
		SEC ACT:		1934 Act
		SEC FILE NUMBER:	814-01481
		FILM NUMBER:		241029541

	BUSINESS ADDRESS:	
		STREET 1:		780 THIRD AVENUE 43RD FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017
		BUSINESS PHONE:		2123031668

	MAIL ADDRESS:	
		STREET 1:		780 THIRD AVENUE 43RD FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017

REPORTING-OWNER:	

	OWNER DATA:	
		COMPANY CONFORMED NAME:			MSD Portfolio L.P. - MSD Personal Income
		CENTRAL INDEX KEY:			0001961108
		ORGANIZATION NAME:           	
		STATE OF INCORPORATION:			DE
		FISCAL YEAR END:			1231

	FILING VALUES:
		FORM TYPE:		4
		SEC ACT:		1934 Act
		SEC FILE NUMBER:	814-01481
		FILM NUMBER:		241029542

	BUSINESS ADDRESS:	
		STREET 1:		C/O MSD CAPITAL, L.P.
		STREET 2:		ONE VANDERBILT AVE., 26TH FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017
		BUSINESS PHONE:		212-303-1650

	MAIL ADDRESS:	
		STREET 1:		C/O MSD CAPITAL, L.P.
		STREET 2:		ONE VANDERBILT AVE., 26TH FLOOR
		CITY:			NEW YORK
		STATE:			NY
		ZIP:			10017

REPORTING-OWNER:	

[... TRUNCADO por el reporte: 96 líneas más en el archivo ...]
```

## 8. Extracto crudo de un Form 4/A

Accession `0001104659-19-019002` (2019q2). URL: https://www.sec.gov/Archives/edgar/data/1261249/000110465919019002/0001104659-19-019002.txt

Encabezado SGML:

```
<SEC-DOCUMENT>0001104659-19-019002.txt : 20190401
<SEC-HEADER>0001104659-19-019002.hdr.sgml : 20190401
<ACCEPTANCE-DATETIME>20190401170234
ACCESSION NUMBER:		0001104659-19-019002
CONFORMED SUBMISSION TYPE:	4/A
PUBLIC DOCUMENT COUNT:		1
CONFORMED PERIOD OF REPORT:	20190325
FILED AS OF DATE:		20190401
DATE AS OF CHANGE:		20190401

REPORTING-OWNER:	

	OWNER DATA:	
		COMPANY CONFORMED NAME:			ALTOMARI ALFRED
		CENTRAL INDEX KEY:			0001285644

	FILING VALUES:
		FORM TYPE:		4/A
		SEC ACT:		1934 Act
		SEC FILE NUMBER:	001-36464
		FILM NUMBER:		19721584

	MAIL ADDRESS:	
		STREET 1:		C/O AGILE THERAPEUTICS, INC.
		STREET 2:		101 POOR FARM ROAD
		CITY:			PRINCETON
		STATE:			NJ
		ZIP:			08540

ISSUER:		

	COMPANY DATA:	
		COMPANY CONFORMED NAME:			AGILE THERAPEUTICS INC
		CENTRAL INDEX KEY:			0001261249
		STANDARD INDUSTRIAL CLASSIFICATION:	PHARMACEUTICAL PREPARATIONS [2834]
		IRS NUMBER:				000000000
		STATE OF INCORPORATION:			DE
		FISCAL YEAR END:			1231

	BUSINESS ADDRESS:	
		STREET 1:		101 POOR FARM ROAD
		CITY:			PRINCETON
		STATE:			NJ
		ZIP:			08540-1715
		BUSINESS PHONE:		609-683-1880

	MAIL ADDRESS:	
		STREET 1:		101 POOR FARM ROAD
		CITY:			PRINCETON
		STATE:			NJ
		ZIP:			08540-1715
```

XML embebido:

```xml
<?xml version="1.0"?>
<ownershipDocument>

    <schemaVersion>X0306</schemaVersion>

    <documentType>4/A</documentType>

    <periodOfReport>2019-03-25</periodOfReport>

    <dateOfOriginalSubmission>2019-03-26</dateOfOriginalSubmission>

    <notSubjectToSection16>0</notSubjectToSection16>

    <issuer>
        <issuerCik>0001261249</issuerCik>
        <issuerName>AGILE THERAPEUTICS INC</issuerName>
        <issuerTradingSymbol>AGRX</issuerTradingSymbol>
    </issuer>

    <reportingOwner>
        <reportingOwnerId>
            <rptOwnerCik>0001285644</rptOwnerCik>
            <rptOwnerName>ALTOMARI ALFRED</rptOwnerName>
        </reportingOwnerId>
        <reportingOwnerAddress>
            <rptOwnerStreet1>101 POOR FARM ROAD</rptOwnerStreet1>
            <rptOwnerStreet2></rptOwnerStreet2>
            <rptOwnerCity>PRINCETON</rptOwnerCity>
            <rptOwnerState>NJ</rptOwnerState>
            <rptOwnerZipCode>08540</rptOwnerZipCode>
            <rptOwnerStateDescription></rptOwnerStateDescription>
        </reportingOwnerAddress>
        <reportingOwnerRelationship>
            <isDirector>1</isDirector>
            <isOfficer>1</isOfficer>
            <isTenPercentOwner>0</isTenPercentOwner>
            <isOther>0</isOther>
            <officerTitle>Chief Executive Officer</officerTitle>
        </reportingOwnerRelationship>
    </reportingOwner>

    <nonDerivativeTable>
        <nonDerivativeTransaction>
            <securityTitle>
                <value>Common Stock</value>
            </securityTitle>
            <transactionDate>
                <value>2019-03-25</value>
            </transactionDate>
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
                    <value>25000</value>
                </transactionShares>
                <transactionPricePerShare>
                    <value>1.54</value>
                    <footnoteId id="F1"/>
                </transactionPricePerShare>
                <transactionAcquiredDisposedCode>
                    <value>A</value>
                </transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts>
                <sharesOwnedFollowingTransaction>
                    <value>238568</value>
                </sharesOwnedFollowingTransaction>
            </postTransactionAmounts>
            <ownershipNature>
                <directOrIndirectOwnership>
                    <value>D</value>
                </directOrIndirectOwnership>
            </ownershipNature>
        </nonDerivativeTransaction>
    </nonDerivativeTable>

    <footnotes>
        <footnote id="F1">The price reported in Column 4 is a weighted average price. These shares were acquired in multiple transactions at prices ranging from $1.51 to $1.55, inclusive. The reporting person undertakes to provide to Agile Therapeutics, Inc., any security holder of Agile Therapeutics, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares sold at each separate price within the ranges set forth in this footnote.</footnote>
    </footnotes>

    <remarks>*This Amended Form 4 is being filed solely to correct the ''Date of Earliest Transaction Required to be Reported'', which was initially reported as 01/29/2019; the correct date is 03/25/2019, when the transaction occurred.</remarks>

    <ownerSignature>
        <signatureName>/s/ Scott M. Coiante, Attorney-in-Fact</signatureName>
        <signatureDate>2019-04-01</signatureDate>
    </ownerSignature>
</ownershipDocument>
```

## 9. Texto literal de 5 footnotes reales de compras P

Tomados del XML de la muestra (footnotes referenciados desde un `<nonDerivativeTransaction>` con `transactionCode` = P), priorizando los filings del caso d); texto completo vía `itertext()`, sin edición.

**1. `0001127602-19-015227` — footnote `F1` (referenciado desde `<transactionShares>`)**

```
Shares purchased pursuant to 10b5-1 plan
```

**2. `0001640334-19-000758` — footnote `F1` (referenciado desde `<transactionShares>`)**

```
Includes 11,100 shares of the Issuer's common stock acquired by the Reporting Person in connection with a private placement effected as of May 2, 2019.
```

**3. `0001127602-19-022696` — footnote `F1` (referenciado desde `<transactionShares>`)**

```
Shares purchased pursuant to 10b5-1 plan.
```

**4. `0001857853-24-000052` — footnote `F1` (referenciado desde `<transactionPricePerShare>`)**

```
The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $2.14 to $2.25. The reporting person undertakes to provide the Issuer, any security holder of the Issuer, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth in this footnote.
```

**5. `0001079973-24-000893` — footnote `F1` (referenciado desde `<securityTitle>`)**

```
Shares purchased in private placement of the Company.
```

