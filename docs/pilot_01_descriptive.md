# Piloto — Auditoría descriptiva del embudo de compras P y clusters

Generado por `python -m insider_intel.lakehouse.audit_pilot` el 2026-12-01 11:23:01 Hora estándar de Argentina sobre `data\processed\lakehouse`. Trimestres: 2019q1, 2019q2, 2019q3, 2019q4, 2022q1, 2022q2, 2022q3, 2022q4. **Cero datos de precios o retornos**: sólo conteos estructurales sobre las tablas Parquet (fuente de verdad: `.txt` SGML+XML).

## 0. Corridas de ingesta

| Trimestre | Limit | Filings con P en índice DERA | Seleccionados | Outcomes | Network | Cache hits | Duración (s) | Eventos (severidad) |
|---|---|---|---|---|---|---|---|---|
| 2019q1 | — | 4,403 | 4,403 | {"ok": 4403} | 0 | 4,403 | 14.00 | {"info": 80, "warning": 427} |
| 2019q2 | — | 5,087 | 5,087 | {"ok": 5087} | 0 | 5,087 | 15.41 | {"warning": 426, "info": 122} |
| 2019q3 | — | 4,603 | 4,603 | {"ok": 4603} | 0 | 4,603 | 13.02 | {"info": 119, "warning": 383} |
| 2019q4 | — | 3,550 | 3,550 | {"ok": 3550} | 0 | 3,550 | 9.21 | {"info": 171, "warning": 201} |
| 2022q1 | — | 4,104 | 4,104 | {"ok": 4104} | 0 | 4,104 | 12.02 | {"info": 103, "warning": 248} |
| 2022q2 | — | 5,222 | 5,222 | {"ok": 5222} | 0 | 5,222 | 13.91 | {"info": 167, "warning": 279} |
| 2022q3 | — | 3,900 | 3,900 | {"ok": 3900} | 0 | 3,900 | 9.81 | {"warning": 179, "info": 182} |
| 2022q4 | — | 4,100 | 4,100 | {"ok": 4100} | 0 | 4,100 | 9.32 | {"info": 150, "warning": 144} |

## 1. Embudo de atrición de compras P

| Nivel | Filas P | % de L0 | Atrición vs nivel previo | Filings | Emisores |
|---|---|---|---|---|---|
| Nivel 0 — filas P no-derivadas crudas | 73,405 | 100.0% | — | 34,969 | 4,343 |
| Nivel 1 — higiene básica | 71,769 | 97.8% | 2.2% | 34,188 | 4,261 |
| Nivel 2 — sin BDC / fondos | 66,383 | 90.4% | 7.5% | 30,878 | 3,813 |
| Nivel 3 — sólo roles corporativos | 45,282 | 61.7% | 31.8% | 24,845 | 3,595 |
| Nivel 4 — compras discrecionales limpias | 36,105 | 49.2% | 20.3% | 21,416 | 3,490 |
| Nivel 5 — discrecionales de acciones enteras | 34,642 | 47.2% | 4.1% | 20,211 | 3,458 |

Motivos (no excluyentes) dentro de cada paso:

| Paso | Motivo | Filas P |
|---|---|---|
| L0→L1 | is_acquisition ≠ True | 150 |
| L0→L1 | precio nulo / ≤ 0 | 882 |
| L0→L1 | acciones nulas / ≤ 0 | 329 |
| L0→L1 | filing > 365 días tarde (o fecha faltante) | 606 |
| L0→L1 | filing_lag_days < 0 (transaction_date posterior al filing) | 6 |
| L1→L2 | BDC / investment company (811-/814-) | 5,386 |
| L2→L3 | filing_role_bucket = other_only | 10,944 |
| L2→L3 | filing_role_bucket = ten_percent_only | 10,157 |
| L3→L4 | tx_fn_mentions_10b5_1 | 5,132 |
| L3→L4 | filing_aff_10b5_one = true | 0 |
| L3→L4 | fn_mentions_automated_plan | 2,210 |
| L3→L4 | fn_mentions_no_discretion | 1,431 |
| L3→L4 | fn_mentions_private_placement_or_offering | 581 |
| L3→L4 | fn_mentions_units_or_nav | 77 |
| L4→L5 | is_fractional_shares = True | 1,463 |

Diagnóstico de alcance de footnotes: 0 filas P de Nivel 4 (0 filings) tienen una mención a 10b5-1 **sólo** en footnotes de tenencia posterior (`post_holding_footnote_texts`), que por regla no alimentan `tx_fn_mentions_10b5_1`. Son candidatos a falso negativo del filtro 10b5-1.

## 2. Clusters (ventana w = 7 días calendario sobre `transaction_date`)

| Escenario | Filas P | Filings | Episodios | Clusters ≥2 | Emisores ≥2 | Clusters ≥3 | Emisores ≥3 |
|---|---|---|---|---|---|---|---|
| Ingenuo (owner_cik distintos, sin deduplicar joint filings) — L0 | 73,405 | 34,969 | 18,254 | 6,674 | 2,299 | 3,659 | 1,420 |
| Económico (componentes de owners) — L0 | 73,405 | 34,969 | 18,254 | 4,835 | 2,004 | 2,238 | 1,111 |
| Económico — L3 | 45,282 | 24,845 | 13,675 | 3,966 | 1,696 | 1,758 | 932 |
| Económico — L4 | 36,105 | 21,416 | 12,342 | 3,421 | 1,600 | 1,443 | 856 |
| Económico — L5 | 34,642 | 20,211 | 11,951 | 3,181 | 1,580 | 1,301 | 838 |

**Efecto de excluir acciones fraccionarias (L4 → L5):** filas 36,105 → 34,642 (-1,463), filings 21,416 → 20,211 (-1,205), clusters ≥2 3,421 → 3,181 (-240), clusters ≥3 1,443 → 1,301 (-142).

### 2.1 Diagnósticos de clusters L5 (para el pre-registro)

Valores = `shares * price_per_share` tal como figuran en cada Form 4 (precio de la propia transacción declarada; **no** se usa ningún dato de mercado). Comprador = unidad económica (componente de owners).

| Clusters L5 | N | all_buyers_identical_price | % | Con algún Form 4/A | % |
|---|---|---|---|---|---|
| ≥2 unidades | 3,181 | 441 | 13.9% | 153 | 4.8% |
| ≥3 unidades | 1,301 | 229 | 17.6% | 68 | 5.2% |

Episodios L5 de cualquier tamaño (11,951) que contienen algún Form 4/A: **376**. Es el alcance de la futura resolución bitemporal de enmiendas (hoy el original y la enmienda cuentan ambos).

| Distribución | N | p10 | p25 | Mediana | p75 | p90 |
|---|---|---|---|---|---|---|
| Volumen total del cluster (≥2) | 3,181 | $16,155 | $43,335 | $151,263 | $505,835 | $1,823,880 |
| Volumen por comprador (≥2) | 8,969 | $3,500 | $11,161 | $40,813 | $129,984 | $500,727 |
| Volumen total del cluster (≥3) | 1,301 | $22,154 | $73,767 | $225,200 | $724,718 | $2,440,000 |
| Volumen por comprador (≥3) | 5,209 | $2,999 | $10,328 | $38,681 | $115,200 | $484,013 |

#### Sensibilidad de clusters L5 a filtros candidatos (sin precios de mercado)

Celdas = `clusters (emisores únicos)`. Paso 2 filtra **filas** L5 por `filing_lag_days` y vuelve a construir los episodios (ventana de 7 días, ≥ 3 unidades económicas). Materialidad A = al menos 3 unidades económicas cuyo volumen propio dentro del episodio (Σ `shares * price_per_share` declarado) es ≥ $10.000; B = volumen total del cluster ≥ $50.000. C-level = `officer_title` crudo de algún reporting owner del episodio con CEO, CFO, COO, Chief o President (*Vice President*/VP no cuenta). Filtros **candidatos**: ninguno está pre-registrado todavía.

| Paso (acumulativo) | lag ≤ 15 · mat. A | lag ≤ 15 · mat. B | lag ≤ 30 · mat. A | lag ≤ 30 · mat. B |
|---|---|---|---|---|
| 1. Base: clusters L5 con ≥ 3 unidades económicas | 1,301 (838) | 1,301 (838) | 1,301 (838) | 1,301 (838) |
| 2. + Frescura: sólo filas con `filing_lag_days` ≤ umbral (re-clusterizado) | 1,277 (822) | 1,277 (822) | 1,287 (830) | 1,287 (830) |
| 3. + Materialidad (A: ≥ 3 unidades con ≥ $10.000 c/u; B: volumen ≥ $50.000) | 879 (666) | 1,027 (745) | 887 (672) | 1,037 (754) |
| 4. + Excluye `all_buyers_identical_price = True` | 750 (571) | 892 (650) | 755 (574) | 896 (653) |
| 5a. de (4): con ≥ 1 C-level (CEO/CFO/COO/Chief/President) | 589 (465) | 699 (532) | 593 (468) | 703 (535) |
| 5b. de (4): sin C-level, con algún otro officer | 44 (44) | 51 (50) | 43 (43) | 50 (49) |
| 5c. de (4): sólo directores (sin officers) | 117 (102) | 142 (121) | 119 (102) | 143 (121) |
| 5d. de (4): otros (sin director ni officer) | 0 (0) | 0 (0) | 0 (0) | 0 (0) |


Clusters L5 ≥3 con precio idéntico entre todos los compradores:

| Emisor | Nombre | Inicio | Fin | Unidades | Volumen total |
|---|---|---|---|---|---|
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-01-04 | 2019-01-04 | 7 | $44,363 |
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-04-01 | 2019-04-01 | 7 | $50,137 |
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-07-01 | 2019-07-01 | 6 | $43,650 |
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-10-02 | 2019-10-02 | 6 | $41,379 |
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-11-04 | 2019-11-04 | 6 | $16,292 |
| 0001521951 | FIRST BUSINESS FINANCIAL SERVICES, INC. | 2019-04-30 | 2019-04-30 | 3 | $21,790 |
| 0001745797 | Brigham Minerals, Inc. | 2019-04-23 | 2019-04-23 | 3 | $3,369,978 |
| 0001563880 | Trevi Therapeutics, Inc. | 2019-05-09 | 2019-05-09 | 6 | $8,860,000 |
| 0001731831 | Eidos Therapeutics, Inc. | 2019-05-24 | 2019-05-24 | 3 | $85,868,336 |
| 0001731831 | Eidos Therapeutics, Inc. | 2019-07-03 | 2019-07-03 | 3 | $79,148,388 |
| 0001626199 | ALPINE IMMUNE SCIENCES, INC. | 2019-01-18 | 2019-01-18 | 3 | $5,999,992 |
| 0001427925 | ACELRX PHARMACEUTICALS INC | 2019-02-28 | 2019-02-28 | 5 | $57,911 |
| 0001013606 | ENDOLOGIX INC /DE/ | 2019-04-03 | 2019-04-03 | 4 | $469,984 |
| 0001072627 | KINGSWAY FINANCIAL SERVICES INC | 2019-01-15 | 2019-01-15 | 3 | $4,588 |
| 0001072627 | KINGSWAY FINANCIAL SERVICES INC | 2019-01-31 | 2019-01-31 | 3 | $4,585 |
| 0001760717 | SciPlay Corp | 2019-05-07 | 2019-05-07 | 6 | $1,472,000 |
| 0001761612 | BICYCLE THERAPEUTICS plc | 2019-05-27 | 2019-05-28 | 4 | $23,200,016 |
| 0001633070 | Axcella Health Inc. | 2022-03-16 | 2022-03-16 | 4 | $170,000 |
| 0001661059 | NextCure, Inc. | 2019-05-13 | 2019-05-13 | 4 | $13,125,000 |
| 0001127371 | CENTRAL VALLEY COMMUNITY BANCORP | 2022-06-01 | 2022-06-01 | 3 | $13,003 |
| 0001127371 | CENTRAL VALLEY COMMUNITY BANCORP | 2022-09-01 | 2022-09-01 | 4 | $11,967 |
| 0001527383 | BankGuam Holding Co | 2019-02-08 | 2019-02-08 | 4 | $2,950 |
| 0001527383 | BankGuam Holding Co | 2019-04-30 | 2019-04-30 | 4 | $8,340 |
| 0000708955 | FIRST FINANCIAL BANCORP /OH/ | 2019-01-10 | 2019-01-10 | 8 | $64,503 |
| 0000708955 | FIRST FINANCIAL BANCORP /OH/ | 2019-04-10 | 2019-04-10 | 6 | $53,040 |
| 0000708955 | FIRST FINANCIAL BANCORP /OH/ | 2019-07-01 | 2019-07-01 | 5 | $36,863 |
| 0000708955 | FIRST FINANCIAL BANCORP /OH/ | 2019-10-01 | 2019-10-01 | 5 | $36,810 |
| 0000882796 | BIOCRYST PHARMACEUTICALS INC | 2019-11-18 | 2019-11-18 | 9 | $282,750 |
| 0001527469 | Athene Holding Ltd | 2019-06-10 | 2019-06-10 | 3 | $3,250,000 |
| 0000108985 | YORK WATER CO | 2022-04-05 | 2022-04-05 | 3 | $94,587 |
| 0001205922 | VACCINEX, INC. | 2022-01-27 | 2022-01-27 | 3 | $6,099,997 |
| 0001453687 | SELECTA BIOSCIENCES INC | 2019-01-25 | 2019-01-25 | 3 | $7,974,998 |
| 0001676479 | CapStar Financial Holdings, Inc. | 2019-09-09 | 2019-09-09 | 9 | $3,399,985 |
| 0001349929 | CANCER GENETICS, INC | 2019-01-14 | 2019-01-14 | 3 | $270,000 |
| 0001349929 | CANCER GENETICS, INC | 2019-01-31 | 2019-01-31 | 4 | $317,150 |
| 0001509745 | LEAP THERAPEUTICS, INC. | 2019-02-05 | 2019-02-05 | 3 | $2,999,997 |
| 0001629019 | Merchants Bancorp | 2019-03-22 | 2019-03-22 | 7 | $2,872,500 |
| 0001629019 | Merchants Bancorp | 2022-09-22 | 2022-09-23 | 7 | $1,602,500 |
| 0001747777 | Owl Rock Technology Finance Corp. | 2019-03-28 | 2019-03-28 | 3 | $15,199,220 |
| 0001747777 | Owl Rock Technology Finance Corp. | 2019-11-22 | 2019-11-22 | 4 | $8,436,370 |
| 0001325670 | Southern National Bancorp of Virginia Inc | 2022-03-08 | 2022-03-08 | 8 | $650,309 |
| 0000093676 | STARRETT L S CO | 2019-12-06 | 2019-12-06 | 3 | $13,595 |
| 0001743881 | BridgeBio Pharma, Inc. | 2019-07-01 | 2019-07-01 | 3 | $1,300,500 |
| 0001575434 | Vericity, Inc. | 2019-08-07 | 2019-08-07 | 8 | $16,604,880 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2019-04-08 | 2019-04-08 | 3 | $60,432,000 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2019-05-20 | 2019-05-20 | 3 | $2,025,000 |
| 0001133416 | GALECTIN THERAPEUTICS INC | 2019-05-31 | 2019-05-31 | 6 | $40,262,653 |
| 0001592058 | Party City Holdco Inc. | 2019-11-11 | 2019-11-11 | 3 | $784,717 |
| 0001502292 | Conifer Holdings, Inc. | 2019-06-28 | 2019-06-28 | 3 | $2,500,398 |
| 0001502292 | Conifer Holdings, Inc. | 2019-11-06 | 2019-11-06 | 7 | $2,728,516 |
| 0001502292 | Conifer Holdings, Inc. | 2019-12-30 | 2019-12-30 | 3 | $94,692 |
| 0001502292 | Conifer Holdings, Inc. | 2022-08-10 | 2022-08-10 | 5 | $5,000,000 |
| 0001767837 | Richmond Mutual Bancorporation, Inc. | 2019-07-01 | 2019-07-01 | 16 | $2,680,890 |
| 0001380846 | TriState Capital Holdings, Inc. | 2019-05-21 | 2019-05-21 | 3 | $650,000 |
| 0000903419 | ALERUS FINANCIAL CORP | 2019-09-17 | 2019-09-17 | 10 | $900,438 |
| 0001171825 | CIT GROUP INC | 2019-11-13 | 2019-11-13 | 7 | $1,535,000 |
| 0001562528 | Benefit Street Partners Realty Trust, Inc. | 2019-06-28 | 2019-06-28 | 4 | $399,971 |
| 0001748252 | DD3 Acquisition Corp. | 2019-07-02 | 2019-07-02 | 7 | $20,373 |
| 0001679363 | Morphic Holding, Inc. | 2019-07-01 | 2019-07-01 | 5 | $11,474,985 |
| 0001428336 | HEALTHEQUITY, INC. | 2019-07-12 | 2019-07-12 | 4 | $2,440,000 |
| 0000714256 | Sanara MedTech Inc. | 2019-10-15 | 2019-10-15 | 3 | $10,000,006 |
| 0001720725 | Oyster Point Pharma, Inc. | 2019-11-04 | 2019-11-04 | 6 | $21,604,800 |
| 0001451809 | SITIME Corp | 2019-11-25 | 2019-11-25 | 3 | $779,987 |
| 0001698530 | EXICURE, INC. | 2019-08-02 | 2019-08-02 | 3 | $2,550,000 |
| 0000892482 | Qumu Corp | 2019-11-07 | 2019-11-07 | 7 | $410,000 |
| 0001717556 | EDISON NATION, INC. | 2018-07-03 | 2018-07-03 | 3 | $16,750 |
| 0001781983 | Aprea Therapeutics, Inc. | 2019-10-07 | 2019-10-07 | 7 | $4,388,505 |
| 0000087802 | SCIENTIFIC INDUSTRIES INC | 2022-03-02 | 2022-03-02 | 3 | $112,090 |
| 0001561921 | TELA Bio, Inc. | 2019-11-08 | 2019-11-08 | 3 | $4,239,144 |
| 0000731653 | UNITED BANCORP INC /OH/ | 2019-10-31 | 2019-10-31 | 4 | $53,351 |
| 0000731653 | UNITED BANCORP INC /OH/ | 2022-08-26 | 2022-08-26 | 4 | $28,069 |
| 0000818033 | HERON THERAPEUTICS, INC. /DE/ | 2019-10-03 | 2019-10-04 | 3 | $5,169,990 |
| 0000751365 | VIRCO MFG CORPORATION | 2022-04-27 | 2022-04-27 | 3 | $22,407 |
| 0001673772 | RAPT Therapeutics, Inc. | 2019-11-04 | 2019-11-04 | 4 | $7,915,200 |
| 0001595097 | Corbus Pharmaceuticals Holdings, Inc. | 2022-03-09 | 2022-03-10 | 3 | $12,432 |
| 0001262104 | MEI Pharma, Inc. | 2019-12-19 | 2019-12-19 | 4 | $166,000 |
| 0000711669 | COLONY BANKCORP INC | 2022-02-08 | 2022-02-08 | 8 | $536,250 |
| 0000750686 | CAMDEN NATIONAL CORP | 2022-03-18 | 2022-03-18 | 5 | $57,893 |
| 0000750686 | CAMDEN NATIONAL CORP | 2022-06-17 | 2022-06-17 | 5 | $58,630 |
| 0001724979 | Rain Therapeutics Inc. | 2022-11-04 | 2022-11-08 | 3 | $15,889,379 |
| 0001889668 | Owl Rock Technology Finance Corp. II | 2022-06-28 | 2022-06-28 | 3 | $8,766,632 |
| 0001889668 | Owl Rock Technology Finance Corp. II | 2022-09-23 | 2022-09-23 | 3 | $6,480,361 |
| 0001693011 | Inozyme Pharma, Inc. | 2022-04-19 | 2022-04-19 | 5 | $8,346,596 |
| 0000826675 | DYNEX CAPITAL INC | 2019-01-31 | 2019-01-31 | 5 | $206,099 |
| 0001427570 | OBALON THERAPEUTICS INC | 2019-08-06 | 2019-08-06 | 8 | $225,000 |
| 0001908984 | ENDI Corp. | 2022-08-18 | 2022-08-18 | 5 | $1,820,091 |
| 0001374690 | Larimar Therapeutics, Inc. | 2022-09-16 | 2022-09-16 | 4 | $36,199,989 |
| 0001736243 | Acurx Pharmaceuticals, Inc. | 2022-07-27 | 2022-07-27 | 3 | $225,002 |
| 0001739426 | RVL Pharmaceuticals plc | 2022-08-08 | 2022-08-08 | 4 | $26,350,000 |
| 0001868734 | CinCor Pharma, Inc. | 2022-01-11 | 2022-01-11 | 5 | $5,479,200 |
| 0001228454 | BCB BANCORP INC | 2019-02-25 | 2019-02-25 | 9 | $3,618,124 |
| 0000736772 | CNB FINANCIAL CORP/PA | 2022-09-21 | 2022-09-21 | 20 | $367,164 |
| 0001357671 | Jerrick Media Holdings, Inc. | 2022-03-01 | 2022-03-01 | 4 | $377,500 |
| 0001357671 | Jerrick Media Holdings, Inc. | 2022-03-09 | 2022-03-09 | 4 | $38,280 |
| 0001658551 | Amylyx Pharmaceuticals, Inc. | 2022-01-06 | 2022-01-06 | 4 | $829,958 |
| 0001290149 | Sierra Oncology, Inc. | 2022-01-31 | 2022-02-02 | 3 | $30,375,000 |
| 0001439725 | BIODESIX INC | 2021-12-30 | 2021-12-30 | 3 | $21,342,923 |
| 0001439725 | BIODESIX INC | 2022-04-07 | 2022-04-07 | 3 | $7,499,998 |
| 0001439725 | BIODESIX INC | 2022-11-21 | 2022-11-21 | 6 | $15,469,994 |
| 0001707925 | LINDE PLC | 2019-05-15 | 2019-05-15 | 3 | $872,753 |
| 0001424404 | Wolverine Technologies Corp. | 2022-03-14 | 2022-03-14 | 3 | $176,000 |
| 0001505512 | Regulus Therapeutics Inc. | 2019-05-07 | 2019-05-07 | 4 | $568,170 |
| 0000899460 | MANNKIND CORP | 2018-11-14 | 2018-11-14 | 4 | $99,247 |
| 0000899460 | MANNKIND CORP | 2022-02-28 | 2022-02-28 | 6 | $683,397 |
| 0001738177 | Cambium Networks Corp | 2019-06-28 | 2019-06-28 | 3 | $54,000,000 |
| 0001010134 | ICTS INTERNATIONAL N V | 2019-05-31 | 2019-05-31 | 7 | $960,000 |
| 0001708493 | Harpoon Therapeutics, Inc. | 2019-02-12 | 2019-02-12 | 3 | $15,499,988 |
| 0001728117 | Gossamer Bio, Inc. | 2019-02-12 | 2019-02-12 | 3 | $236,000 |
| 0001728117 | Gossamer Bio, Inc. | 2022-07-15 | 2022-07-15 | 4 | $1,199,982 |
| 0001551693 | Sientra, Inc. | 2019-06-07 | 2019-06-07 | 3 | $269,997 |
| 0001714798 | Prevail Therapeutics Inc. | 2019-06-24 | 2019-06-24 | 3 | $44,999,952 |
| 0001534154 | Ipsidy Inc. | 2019-06-19 | 2019-06-20 | 3 | $125,000 |
| 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-04-17 | 2019-04-17 | 4 | $756,800 |
| 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-05-13 | 2019-05-13 | 4 | $617,400 |
| 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-06-20 | 2019-06-20 | 4 | $108,259 |
| 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-07-26 | 2019-07-26 | 4 | $196,460 |
| 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-08-08 | 2019-08-08 | 4 | $197,600 |
| 0001063537 | RiceBran Technologies | 2019-12-19 | 2019-12-19 | 5 | $270,000 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-01-02 | 2019-01-02 | 5 | $10,226 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-01-30 | 2019-01-30 | 4 | $1,244 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-03-06 | 2019-03-06 | 4 | $1,238 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-04-03 | 2019-04-03 | 4 | $1,255 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-05-01 | 2019-05-01 | 4 | $1,251 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-05-29 | 2019-05-29 | 4 | $1,277 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-07-03 | 2019-07-03 | 4 | $1,255 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-07-31 | 2019-07-31 | 4 | $1,272 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-08-28 | 2019-08-28 | 3 | $4,251 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-10-02 | 2019-10-02 | 4 | $1,253 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-10-30 | 2019-10-30 | 4 | $1,256 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-12-04 | 2019-12-04 | 4 | $1,245 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-02-02 | 2022-02-02 | 4 | $1,232 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-03-30 | 2022-03-30 | 4 | $1,242 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-05-04 | 2022-05-04 | 4 | $1,244 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-06-29 | 2022-06-29 | 3 | $1,110 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-08-03 | 2022-08-03 | 3 | $1,114 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-08-31 | 2022-08-31 | 3 | $1,120 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-10-05 | 2022-10-05 | 3 | $1,134 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-11-02 | 2022-11-02 | 3 | $1,120 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-11-30 | 2022-11-30 | 3 | $1,117 |
| 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2022-12-14 | 2022-12-14 | 4 | $153,942 |
| 0001308027 | Vystar Corp | 2019-03-07 | 2019-03-07 | 3 | $69,000 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-02-20 | 2019-02-21 | 6 | $26,531 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-04-15 | 2019-04-15 | 6 | $14,007 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-05-15 | 2019-05-15 | 6 | $11,881 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-06-17 | 2019-06-17 | 6 | $4,929 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-07-15 | 2019-07-15 | 8 | $145,039 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-08-15 | 2019-08-15 | 7 | $81,162 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-10-15 | 2019-10-15 | 6 | $12,795 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-11-15 | 2019-11-15 | 9 | $68,532 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-12-16 | 2019-12-16 | 8 | $9,332 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-01-18 | 2022-01-18 | 7 | $11,087 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-02-15 | 2022-02-15 | 7 | $18,105 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-03-15 | 2022-03-15 | 5 | $7,748 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-04-18 | 2022-04-18 | 7 | $19,605 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-05-16 | 2022-05-16 | 7 | $14,624 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-06-15 | 2022-06-15 | 5 | $5,996 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-07-15 | 2022-07-15 | 9 | $164,935 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-08-15 | 2022-08-15 | 8 | $86,558 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-10-15 | 2022-10-15 | 7 | $8,916 |
| 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2022-11-15 | 2022-11-15 | 7 | $15,544 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2019-01-04 | 2019-01-04 | 3 | $18,739 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2019-04-08 | 2019-04-08 | 3 | $19,176 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2019-10-04 | 2019-10-04 | 3 | $18,360 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2022-01-12 | 2022-01-12 | 5 | $30,175 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2022-04-08 | 2022-04-08 | 5 | $30,784 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2022-07-08 | 2022-07-08 | 5 | $30,014 |
| 0000810958 | CITIZENS & NORTHERN CORP | 2022-10-07 | 2022-10-07 | 5 | $31,275 |
| 0000870826 | EVINE Live Inc. | 2019-05-02 | 2019-05-02 | 3 | $4,475,000 |
| 0000870826 | EVINE Live Inc. | 2022-05-11 | 2022-05-11 | 4 | $1,950,000 |
| 0001396633 | SUMMER ENERGY HOLDINGS INC | 2019-06-28 | 2019-06-28 | 5 | $91,053 |
| 0001140215 | REED'S, INC. | 2019-05-30 | 2019-05-30 | 3 | $99,200 |
| 0001514281 | AG Mortgage Investment Trust, Inc. | 2019-02-11 | 2019-02-11 | 3 | $1,108,250 |
| 0001561550 | Datadog, Inc. | 2019-09-23 | 2019-09-23 | 5 | $2,295,000 |
| 0001858848 | Tenaya Therapeutics, Inc. | 2022-11-17 | 2022-11-21 | 3 | $32,079,307 |
| 0000087050 | Neonode Inc. | 2018-12-28 | 2018-12-28 | 4 | $1,930,474 |
| 0001621832 | Aqua Metals, Inc. | 2019-01-17 | 2019-01-17 | 5 | $76,000 |
| 0001343304 | AVEDRO INC | 2019-02-19 | 2019-02-19 | 5 | $2,440,998 |
| 0000004447 | HESS CORP | 2019-03-06 | 2019-03-06 | 10 | $250,791 |
| 0000931584 | UNIVERSAL STAINLESS & ALLOY PRODUCTS INC | 2019-02-11 | 2019-02-11 | 5 | $100,470 |
| 0001408146 | SCANDIUM INTERNATIONAL MINING CORP. | 2019-03-22 | 2019-03-22 | 7 | $81,007 |
| 0001390162 | Howard Bancorp Inc | 2019-01-08 | 2019-01-08 | 7 | $11,416 |
| 0000855683 | MILESTONE SCIENTIFIC INC. | 2019-02-06 | 2019-02-08 | 4 | $384,750 |
| 0001515139 | ICOX INNOVATIONS INC. | 2022-01-28 | 2022-01-28 | 3 | $50,000 |
| 0000867665 | ABRAXAS PETROLEUM CORP | 2019-02-08 | 2019-02-08 | 7 | $67,267 |
| 0000027093 | U.S. GOLD CORP. | 2022-02-16 | 2022-02-16 | 6 | $49,543 |
| 0001114927 | FIRST NORTHERN COMMUNITY BANCORP | 2019-02-19 | 2019-02-19 | 5 | $14,467 |
| 0001600132 | Bellerophon Therapeutics, Inc. | 2019-01-25 | 2019-01-25 | 3 | $1,215,000 |
| 0001401257 | FORUM ENERGY TECHNOLOGIES, INC. | 2019-11-25 | 2019-11-25 | 4 | $2,000,001 |
| 0001641631 | Beyond Air, Inc. | 2019-06-03 | 2019-06-03 | 6 | $550,020 |
| 0001766368 | Mayville Engineering Company, Inc. | 2019-05-13 | 2019-05-13 | 6 | $691,050 |
| 0001378950 | U.S. Auto Parts Network, Inc. | 2019-06-14 | 2019-06-14 | 3 | $163,791 |
| 0001085913 | FARMERS & MERCHANTS BANCORP | 2022-03-23 | 2022-03-23 | 11 | $505,835 |
| 0000884650 | INFINITE GROUP INC | 2019-11-25 | 2019-11-29 | 3 | $4,550 |
| 0000885275 | WILSON BANK HOLDING CO | 2019-05-24 | 2019-05-24 | 3 | $26,752 |
| 0000885275 | WILSON BANK HOLDING CO | 2022-03-23 | 2022-03-24 | 4 | $3,478 |
| 0000885275 | WILSON BANK HOLDING CO | 2022-08-15 | 2022-08-15 | 3 | $2,098 |
| 0001639825 | PELOTON INTERACTIVE, INC. | 2019-09-26 | 2019-09-30 | 3 | $52,499,976 |
| 0000922612 | SCHMITT INDUSTRIES INC | 2019-12-17 | 2019-12-17 | 3 | $467,363 |
| 0001447362 | CASTLE BIOSCIENCES INC | 2019-07-29 | 2019-07-29 | 3 | $6,405,920 |
| 0001029142 | DYNAVAX TECHNOLOGIES CORP | 2019-08-12 | 2019-08-12 | 3 | $150,000 |
| 0001711754 | Inmune Bio, Inc. | 2019-06-03 | 2019-06-03 | 3 | $180,000 |
| 0000868082 | EVERFLOW EASTERN PARTNERS LP | 2022-01-31 | 2022-01-31 | 4 | $2,992 |
| 0000868082 | EVERFLOW EASTERN PARTNERS LP | 2022-08-31 | 2022-08-31 | 4 | $5,294 |
| 0000868082 | EVERFLOW EASTERN PARTNERS LP | 2022-11-30 | 2022-11-30 | 4 | $2,164 |
| 0001701756 | Muscle Maker, Inc. | 2019-04-26 | 2019-04-26 | 3 | $215,250 |
| 0000355811 | GENTEX CORP | 2019-09-27 | 2019-09-27 | 4 | $7,809 |
| 0001867949 | Chicago Atlantic Real Estate Finance, Inc. | 2022-12-12 | 2022-12-12 | 4 | $474,975 |
| 0001533030 | Cryomass Technologies, Inc. | 2022-01-12 | 2022-01-12 | 3 | $198,593 |
| 0001682639 | EYENOVIA, INC. | 2019-07-11 | 2019-07-11 | 3 | $799,998 |
| 0001546853 | Skkynet Cloud Systems, Inc. | 2022-07-07 | 2022-07-07 | 5 | $1,568 |
| 0001417926 | INVO Bioscience, Inc. | 2022-06-01 | 2022-06-01 | 8 | $168,441 |
| 0001505732 | Bankwell Financial Group, Inc. | 2022-02-16 | 2022-02-16 | 6 | $23,838 |
| 0001505732 | Bankwell Financial Group, Inc. | 2022-07-19 | 2022-07-19 | 4 | $20,550 |
| 0001702510 | TCG BDC II, Inc. | 2019-02-15 | 2019-02-15 | 3 | $13,545 |
| 0001702510 | TCG BDC II, Inc. | 2019-03-14 | 2019-03-14 | 3 | $15,458 |
| 0001702510 | TCG BDC II, Inc. | 2019-04-26 | 2019-04-26 | 3 | $9,681 |
| 0001424864 | Rise Gold Corp. | 2022-01-28 | 2022-01-28 | 3 | $550,000 |
| 0001824888 | Natural Order Acquisition Corp. | 2021-09-21 | 2021-09-24 | 3 | $158 |
| 0001822791 | Clene Inc. | 2022-11-02 | 2022-11-02 | 5 | $5,850,000 |
| 0001190370 | INNOVATIVE DESIGNS INC | 2022-02-01 | 2022-02-02 | 3 | $93,750 |
| 0001437402 | ARDELYX, INC. | 2022-08-31 | 2022-08-31 | 6 | $11,138 |
| 0001828588 | Hanover Bancorp, Inc. /NY | 2022-05-11 | 2022-05-11 | 15 | $1,291,500 |
| 0001527352 | Nexalin Technology, Inc. | 2022-09-15 | 2022-09-16 | 5 | $294,650 |
| 0001676725 | IDEAYA Biosciences, Inc. | 2019-05-28 | 2019-05-28 | 3 | $9,000,000 |
| 0001823365 | Generations Bancorp NY, Inc. | 2022-05-23 | 2022-05-23 | 5 | $41,596 |
| 0001694665 | Evelo Biosciences, Inc. | 2022-05-27 | 2022-05-27 | 3 | $574,998 |
| 0001377149 | CareView Communications Inc | 2022-11-14 | 2022-11-14 | 5 | $250,000 |
| 0001798270 | Assure Holdings Corp. | 2021-11-29 | 2021-11-29 | 3 | $55,710 |
| 0001172178 | LIBERTY STAR URANIUM & METALS CORP. | 2022-10-03 | 2022-10-03 | 4 | $56,100 |


Episodios L0 donde el conteo ingenuo más infla al económico:

| Emisor | Nombre | Inicio | Fin | Filings | Compradores ingenuos | Unidades económicas |
|---|---|---|---|---|---|---|
| 0001720725 | Oyster Point Pharma, Inc. | 2019-11-04 | 2019-11-04 | 11 | 39 | 11 |
| 0001792789 | DoorDash, Inc. | 2022-03-08 | 2022-03-09 | 4 | 29 | 2 |
| 0001563577 | Galera Therapeutics, Inc. | 2019-11-12 | 2019-11-12 | 6 | 30 | 6 |
| 0001750019 | TCR2 THERAPEUTICS INC. | 2019-02-19 | 2019-02-19 | 6 | 30 | 6 |
| 0001868734 | CinCor Pharma, Inc. | 2022-08-11 | 2022-08-15 | 6 | 29 | 6 |
| 0001868734 | CinCor Pharma, Inc. | 2022-01-11 | 2022-01-11 | 10 | 31 | 10 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2022-10-25 | 2022-10-27 | 8 | 21 | 2 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2022-11-03 | 2022-11-04 | 4 | 21 | 2 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2022-11-21 | 2022-11-22 | 4 | 21 | 2 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 2022-12-12 | 2022-12-12 | 4 | 21 | 2 |

## 3. Reloj de observabilidad (τ = 0)

| Nivel | Filings | Pre-mercado < 09:30 ET | Intraday 09:30-16:00 ET | Post-cierre ≥ 16:00 ET | Sin ACCEPTANCE-DATETIME |
|---|---|---|---|---|---|
| L0 | 34,969 | 7.6% | 34.9% | 57.4% | 0 |
| L4 | 21,416 | 9.4% | 31.1% | 59.5% | 0 |

Distribución de `filing_lag_days` (días calendario: fecha ET de aceptación menos `transaction_date`) y conteos de *staleness*:

| Nivel | N | Mediana | p75 | p90 | p99 | Máx | < 0 días | > 15 días | % > 15 | > 30 días | % > 30 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L0 | 73,405 | 2.00 | 4.00 | 5.00 | 322.96 | 7,309 | 6 | 4,434 | 6.0% | 3,308 | 4.5% |
| L4 | 36,105 | 2.00 | 4.00 | 5.00 | 147.00 | 365 | 0 | 1,691 | 4.7% | 1,292 | 3.6% |

`filing_lag_weekdays` (días hábiles lunes-viernes en (transaction_date, fecha ET de aceptación]) contra el plazo de **2 días hábiles** de Section 16(a). **No descuenta todavía feriados federales de EE. UU.**: un filing posterior a un feriado puede figurar 1 día hábil más tarde de lo que legalmente es.

| Nivel | N | Mediana | p90 | Máx | ≤ 2 hábiles (en término) | % en término | > 2 hábiles (tardío) | % tardío | En término pero > 2 días calendario (fin de semana) |
|---|---|---|---|---|---|---|---|---|---|
| L0 | 73,405 | 1.00 | 3.00 | 5,221 | 62,809 | 85.6% | 10,596 | 14.4% | 15,108 |
| L4 | 36,105 | 1.00 | 3.00 | 261 | 31,149 | 86.3% | 4,956 | 13.7% | 7,853 |

## 4. Top 10 emisores por filas P: Nivel 0 vs Nivel 5

**Nivel 0 — filas P no-derivadas crudas** (total 73,405 filas)

| ISSUERCIK | Emisor | Filas P | % del nivel | Filings |
|---|---|---|---|---|
| 0001173514 | HYSTER-YALE MATERIALS HANDLING, INC. | 11,687 | 15.9% | 1,991 |
| 0001811074 | Texas Pacific Land Corp | 1,433 | 2.0% | 254 |
| 0001087294 | CUMBERLAND PHARMACEUTICALS INC | 1,192 | 1.6% | 58 |
| 0000014846 | BRT Apartments Corp. | 1,069 | 1.5% | 79 |
| 0000919567 | RENN Fund, Inc. | 1,014 | 1.4% | 281 |
| 0001528172 | ENDONOVO THERAPEUTICS, INC. | 841 | 1.1% | 66 |
| 0000944809 | OPKO HEALTH, INC. | 748 | 1.0% | 132 |
| 0001110648 | IMAGE PROTECT, INC. | 489 | 0.7% | 41 |
| 0000946454 | BALLANTYNE STRONG, INC. | 379 | 0.5% | 90 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 324 | 0.4% | 131 |

**Nivel 5 — discrecionales de acciones enteras** (total 34,642 filas)

| ISSUERCIK | Emisor | Filas P | % del nivel | Filings |
|---|---|---|---|---|
| 0001528172 | ENDONOVO THERAPEUTICS, INC. | 835 | 2.4% | 66 |
| 0000944809 | Opko Health, Inc. | 738 | 2.1% | 129 |
| 0001110648 | IMAGE PROTECT, INC. | 448 | 1.3% | 41 |
| 0001072627 | KINGSWAY FINANCIAL SERVICES INC | 247 | 0.7% | 91 |
| 0001426332 | NGM BIOPHARMACEUTICALS INC | 239 | 0.7% | 97 |
| 0000703604 | LAWSON PRODUCTS INC/NEW/DE/ | 233 | 0.7% | 20 |
| 0001173514 | HYSTER-YALE MATERIALS HANDLING, INC. | 208 | 0.6% | 15 |
| 0001376231 | VPR Brands, LP. | 205 | 0.6% | 10 |
| 0001356090 | PRECIGEN, INC. | 196 | 0.6% | 13 |
| 0000822370 | Emmaus Life Sciences, Inc. | 194 | 0.6% | 52 |

## 5. Resumen de `quality_events`

| Fuente | Severidad | Código | Eventos | Filings |
|---|---|---|---|---|
| parser | info | transaction_form_type_mismatch | 604 | 335 |
| parser | info | date_with_suffix | 486 | 152 |
| parser | info | html_entities_unescaped | 3 | 2 |
| parser | info | accepted_after_filed_as_of_date | 1 | 1 |
| parser | warning | late_filing_gt_365d | 784 | 269 |
| parser | warning | p_price_zero | 466 | 279 |
| parser | warning | p_price_null | 416 | 357 |
| parser | warning | p_shares_null_or_non_positive | 329 | 159 |
| parser | warning | p_not_acquisition | 150 | 94 |
| parser | warning | p_shares_after_null | 93 | 48 |
| parser | warning | shares_after_lt_shares | 41 | 32 |
| parser | warning | transaction_date_after_filing | 8 | 6 |

---
Guard de red: sockets bloqueados durante toda la ejecución; intentos de conexión = **0**.
