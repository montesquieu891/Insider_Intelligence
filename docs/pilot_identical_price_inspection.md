# Inspección offline de clusters L5 con `all_buyers_identical_price = True`

Generado por `python -m insider_intel.lakehouse.inspect_identical_price` el 2026-12-01 11:23:08 Hora estándar de Argentina. Trimestres: 2019q1, 2019q2, 2019q3, 2019q4, 2022q1, 2022q2, 2022q3, 2022q4. Fuente: Parquet en `data\processed\lakehouse`. **Sin datos de mercado ni retornos**: el precio mostrado es el `transactionPricePerShare` declarado en cada Form 4.

Definición (idéntica a `audit_pilot`): filas Nivel 5, episodios greedy de 7 días calendario por emisor, ≥ 3 unidades económicas, y todas las filas del episodio con el mismo precio exacto (`Decimal` normalizado). Clusters encontrados: **229**.

Grupo 1 = episodio de mayor volumen del emisor; Grupo 2 = episodio con más unidades económicas del emisor (empate: el más temprano). Si un emisor pedido no tiene clusters de precio idéntico, se reemplaza por el siguiente más grande por volumen (G1) o más recurrente (G2), marcado como *reemplazo automático*. Los textos se muestran literales y deduplicados por episodio (`T` = footnote de transacción, `P` = footnote de tenencia posterior, `R` = `<remarks>` del filing).

## 0. Panorama de los clusters de precio idéntico

| Cobertura de texto (sobre todos los clusters de precio idéntico) | N |
|---|---|
| Clusters con alguna footnote de transacción | 86 |
| Clusters con alguna footnote de tenencia posterior | 50 |
| Clusters con `<remarks>` | 53 |
| Clusters **sin ningún texto** (ni footnotes ni remarks) | 86 |

| Volumen total del cluster | Clusters |
|---|---|
| < $50.000 | 83 |
| $50.000 a $1M | 79 |
| $1M a $10M | 45 |
| ≥ $10M | 22 |

Emisores distintos: **146**; emisores con ≥ 3 episodios de precio idéntico (recurrentes): **11**, que suman **78** episodios.

## Índice de casos

| # | Grupo | issuer_cik | Emisor | Inicio | Fin | Unidades | Volumen total | Selección |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | 0001639825 | PELOTON INTERACTIVE, INC. | 2019-09-26 | 2019-09-30 | 3 | $52,499,976 | PELOTON INTERACTIVE |
| 2 | 1 | 0001561550 | Datadog, Inc. | 2019-09-23 | 2019-09-23 | 5 | $2,295,000 | Datadog |
| 3 | 1 | 0001731831 | Eidos Therapeutics, Inc. | 2019-05-24 | 2019-05-24 | 3 | $85,868,336 | Eidos Therapeutics |
| 4 | 1 | 0001745797 | Brigham Minerals, Inc. | 2019-04-23 | 2019-04-23 | 3 | $3,369,978 | Brigham Minerals |
| 5 | 1 | 0001760717 | SciPlay Corp | 2019-05-07 | 2019-05-07 | 6 | $1,472,000 | SciPlay |
| 6 | 1 | 0001426332 | NGM BIOPHARMACEUTICALS INC | 2019-04-08 | 2019-04-08 | 3 | $60,432,000 | NGM BIOPHARMACEUTICALS |
| 7 | 1 | 0001575434 | Vericity, Inc. | 2019-08-07 | 2019-08-07 | 8 | $16,604,880 | Vericity |
| 8 | 1 | 0001738177 | Cambium Networks Corp | 2019-06-28 | 2019-06-28 | 3 | $54,000,000 | reemplazo |
| 9 | 1 | 0001714798 | Prevail Therapeutics Inc. | 2019-06-24 | 2019-06-24 | 3 | $44,999,952 | reemplazo |
| 10 | 1 | 0001133416 | GALECTIN THERAPEUTICS INC | 2019-05-31 | 2019-05-31 | 6 | $40,262,653 | reemplazo |
| 11 | 2 | 0000723646 | FRANKLIN FINANCIAL SERVICES CORP /PA/ | 2019-01-02 | 2019-01-02 | 5 | $10,226 | FRANKLIN FINANCIAL SERVICES |
| 12 | 2 | 0000714395 | GERMAN AMERICAN BANCORP, INC. | 2019-11-15 | 2019-11-15 | 9 | $68,532 | GERMAN AMERICAN BANCORP |
| 13 | 2 | 0000708955 | FIRST FINANCIAL BANCORP /OH/ | 2019-01-10 | 2019-01-10 | 8 | $64,503 | FIRST FINANCIAL BANCORP |
| 14 | 2 | 0000810958 | CITIZENS & NORTHERN CORP | 2022-01-12 | 2022-01-12 | 5 | $30,175 | CITIZENS & NORTHERN |
| 15 | 2 | 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-01-04 | 2019-01-04 | 7 | $44,363 | DNB FINANCIAL |
| 16 | 2 | 0001747777 | Owl Rock Technology Finance Corp. | 2019-11-22 | 2019-11-22 | 4 | $8,436,370 | Owl Rock Technology Finance |
| 17 | 2 | 0001702510 | TCG BDC II, Inc. | 2019-02-15 | 2019-02-15 | 3 | $13,545 | TCG BDC II |
| 18 | 2 | 0001007273 | BANK OF SOUTH CAROLINA CORP | 2019-04-17 | 2019-04-17 | 4 | $756,800 | reemplazo |
| 19 | 2 | 0001502292 | Conifer Holdings, Inc. | 2019-11-06 | 2019-11-06 | 7 | $2,728,516 | reemplazo |
| 20 | 2 | 0000868082 | EVERFLOW EASTERN PARTNERS LP | 2022-01-31 | 2022-01-31 | 4 | $2,992 | reemplazo |

## 1. Grupo 1 — alto volumen (posibles IPOs / colocaciones)

### 1. PELOTON INTERACTIVE, INC. (`0001639825`) — 2019-09-26 a 2019-09-30

_pedido: *PELOTON INTERACTIVE*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 8 | $52,499,976 | 29 | 001-39058 | 4: 8 | 1 |

**Owners (12):** Draft Howard C. (officer_director); Boone Karen (officer_director); TCV IX Cycle, L.P. (ten_percent_only; May be part of 13(d) group); TCV IX Cycle (A), L.P. (other_only; May be part of 13(d) group); TCV IX Cycle (B), L.P. (other_only; May be part of 13(d) group); TCV IX Cycle GP, LLC (ten_percent_only; May be part of 13(d) group); TCV IX Cycle (MF), L.P. (other_only; May be part of 13(d) group); TCV IX (A), L.P. (other_only; May be part of 13(d) group); TCV IX, L.P. (ten_percent_only; May be part of 13(d) group); Technology Crossover Management IX, L.P. (ten_percent_only; May be part of 13(d) group); Technology Crossover Management IX, Ltd. (ten_percent_only; May be part of 13(d) group); HOAG JAY C (officer_director)

**`transaction_footnote_texts` únicos (6):**

- **T1** (1 de 3 filings):

  > These securities are held of record by Howard Draft and Louis R Malikow, Trustees  of the Howard Craig Draft Living Trust u/a/d 2/22/1991.

- **T2** (1 de 3 filings):

  > These shares are held of record by Goldman Sachs, Custodian of the reporting person's IRA.

- **T3** (1 de 3 filings):

  > These shares are directly held by TCV IX Cycle, L.P. ("Cycle IX").  Jay C. Hoag is a Class A Member of Technology Crossover Management IX, Ltd. ("Management IX") and a limited partner of Technology Crossover Management IX, L.P. ("TCM IX"). Management IX is the sole general partner of TCM IX, which in turn is the sole general partner of TCV IX, L.P., which in turn is the sole member of TCV IX Cycle GP, LLC ("TCV IX Cycle GP"), which in turn is the sole general partner of Cycle IX. Mr. Hoag, Management IX, TCM IX, TCV IX, L.P. and TCV IX Cycle GP may be deemed to beneficially own the shares held by Cycle IX but each disclaims beneficial ownership of such shares except to the extent of their pecuniary interest therein.

- **T4** (1 de 3 filings):

  > These shares are directly held by TCV IX Cycle (A), L.P. ("Cycle A IX"). Mr. Hoag is a Class A Member of Management IX and a limited partner of TCM IX. Management IX is the sole general partner of TCM IX, which in turn is the sole general partner of TCV IX, L.P., which in turn is the sole member of TCV IX Cycle GP, which in turn is the sole general partner of Cycle A IX. Mr. Hoag, Management IX, TCM IX, TCV IX, L.P. and TCV IX Cycle GP may be deemed to beneficially own the shares held by Cycle A IX but each disclaims beneficial ownership of such shares except to the extent of their pecuniary interest therein.

- **T5** (1 de 3 filings):

  > These shares are directly held by TCV IX Cycle (B), L.P. ("Cycle B IX"). Mr. Hoag is a Class A Member of Management IX and a limited partner of TCM IX. Management IX is the sole general partner of TCM IX, which in turn is the sole general partner of TCV IX, L.P., which in turn is the sole member of TCV IX Cycle GP, which in turn is the sole general partner of Cycle B IX. Mr. Hoag, Management IX, TCM IX, TCV IX, L.P. and TCV IX Cycle GP may be deemed to beneficially own the shares held by Cycle B IX but each disclaims beneficial ownership of such shares except to the extent of their pecuniary interest therein.

- **T6** (1 de 3 filings):

  > These shares are directly held by TCV Cycle IX (MF), L.P. ("Cycle MF IX").   Mr. Hoag is a Class A Member of Management IX and a limited partner of TCM IX. Management IX is the sole general partner of TCM IX, which in turn is the sole general partner of TCV IX, L.P., which in turn is the sole member of TCV IX Cycle GP, which in turn is the sole general partner of Cycle MF IX.  Mr. Hoag is also a limited partner of TCV Member Fund, L.P., which is the sole limited partner of Cycle MF IX. Mr. Hoag, Management IX, TCM IX, TCV IX, L.P. and TCV IX Cycle GP may be deemed to beneficially own the shares held by Cycle MF IX but each disclaims beneficial ownership of such shares except to the extent of their pecuniary interest therein.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (1):**

- **R1** (1 de 3 filings):

  > This Form 4 is filed by more than one Reporting Person and is a joint filing with the Form 4 filed by TCV X Cycle, L.P., TCV X Cycle (A), L.P., TCV X Cycle (B), L.P., TCV X Cycle (MF), L.P., TCV X (A), L.P., TCV X Cycle GP, LLC, TCV X, L.P., Technology Crossover Management X, L.P. and Technology Crossover Management X, Ltd. on October 2, 2019.

### 2. Datadog, Inc. (`0001561550`) — 2019-09-23

_pedido: *Datadog*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 5 | 5 | 5 | $2,295,000 | 27 | 001-39051 | 4: 5 | 1 |

**Owners (5):** OBSTLER DAVID M (officer_director; Chief Financial Officer); Ittycheria Dev (officer_director); De Madre Armelle (officer_director; Chief People Officer); Agarwal Amit (officer_director; Chief Product Officer); Fougere Dan (officer_director; Chief Revenue Officer)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 3. Eidos Therapeutics, Inc. (`0001731831`) — 2019-05-24

_pedido: *Eidos Therapeutics*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 3 | $85,868,336 | 25.93 | 001-38533 | 4: 3 | 2 |

**Owners (3):** AGUIAR ERIC (ten_percent_and_insider); Kumar Neil (ten_percent_and_insider; Chief Executive Officer); Satvat Ali J. (ten_percent_and_insider)

**`transaction_footnote_texts` únicos (2):**

- **T1** (2 de 3 filings):

  > The shares are owned by BridgeBio Pharma LLC. The Reporting Person is a member of the board of managers of BridgeBio Pharma LLC and may be deemed to beneficially own the shares held by BridgeBio Pharma LLC. The Reporting Person disclaims beneficial ownership of the shares for Section 16 purposes or for any other purpose, except to the extent of his pecuniary interest therein.

- **T2** (1 de 3 filings):

  > The shares are owned by BridgeBio Pharma LLC. The Reporting Person is the chief executive officer and a member of the board of managers of BridgeBio Pharma LLC and may be deemed to beneficially own the shares held by BridgeBio Pharma LLC. The Reporting Person disclaims beneficial ownership of the shares for Section 16 purposes or for any other purpose, except to the extent of his pecuniary interest therein.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 4. Brigham Minerals, Inc. (`0001745797`) — 2019-04-23

_pedido: *Brigham Minerals*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 4 | $3,369,978 | 18 | 001-38870 | 4: 4 | 1 |

**Owners (3):** CARTER HAROLD D (officer_director); BRIGHAM BEN M (officer_director; Executive Chairman); Roosa Robert M. (officer_director; Chief Executive Officer)

**`transaction_footnote_texts` únicos (4):**

- **T1** (1 de 3 filings):

  > These securities are held by HDBC Investments Ltd. ("HDBC"). The Reporting Person is the sole managing member of HDBC's general partner.

- **T2** (1 de 3 filings):

  > These securities are held by Anne and Bud Oil and Gas Vested, LLC, of which Mr. Brigham is the manager.

- **T3** (1 de 3 filings):

  > These securities are held by Brigham Children's Family Limited Partnership,  for which Mr. Brigham and his wife serve as the managers of the general partner.

- **T4** (1 de 3 filings):

  > These securities are held by RSR Resources & Minerals Vested, LLC, of which Mr. Roosa is the manager.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 5. SciPlay Corp (`0001760717`) — 2019-05-07

_pedido: *SciPlay*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 6 | 6 | 6 | $1,472,000 | 16 | 001-38889 | 4: 6 | 1 |

**Owners (6):** Pinson M. Mendel (officer_director); TOWNSEND FRANCES F (officer_director); Penske Jay (officer_director); COTTLE BARRY L (officer_director; Executive Chairman); Wilson Joshua J. (officer_director; CEO); Cody Michael D. (officer_director; CFO)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (2):**

- **R1** (5 de 6 filings):

  > Exhibit 24- Power of Attorney.

- **R2** (1 de 6 filings):

  > Exhibit 24-Power of Attorney.

### 6. NGM BIOPHARMACEUTICALS INC (`0001426332`) — 2019-04-08

_pedido: *NGM BIOPHARMACEUTICALS*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 4 | $60,432,000 | 16 | 001-38853 | 4: 4 | 2 |

**Owners (3):** Hooper Suzanne Sawochka (officer_director); GOEDDEL DAVID V (ten_percent_and_insider); Svennilson Peter (ten_percent_and_insider)

**`transaction_footnote_texts` únicos (5):**

- **T1** (1 de 3 filings):

  > Includes 937,500 shares held directly by Ponoi Capital, LP ("Ponoi LP") and 937,500 shares held directly by Ponoi Capital II, LP ("Ponoi II LP"). The securities directly held by Ponoi LP are indirectly held by Ponoi Management, LLC ("Ponoi LLC"), the general partner of Ponoi LP. The securities directly held by Ponoi II LP are indirectly held by Ponoi II Management, LLC ("Ponoi II LLC"), the general partner of Ponoi II LP. The managing partners of Ponoi LLC and Ponoi II LLC are David Goeddel, Peter Svennilson and Tim Kutzkey. The managing partners of Ponoi LLC  and Ponoi II LLC may be deemed to have voting and investment power with respect to such shares. Each individual managing partner disclaims beneficial ownership of these shares, except to the extent of his pecuniary interest in such shares.

- **T2** (1 de 3 filings):

  > Includes 100,000 shares beneficially owned by The Column Group GP, LP ("TCG GP"), 275,957 shares beneficially owned by The Column Group II, LP ("TCG II LP"), and 100,000 shares beneficially owned by The Column Group Management, LP ("TCGM LP"). The Reporting Person disclaims beneficial ownership of the securities except to the extent of his pecuniary interest therein. The securities directly held by  TCG II LP  are indirectly held by The Column Group II GP, LP ("TCG II GP") the general partner of TCG II LP. TCG II GP shares voting and dispositive power with respect to these shares. The individual managing partners of TCG GP, TCG II GP and TCGM LP are Peter Svennilson and David Goeddel, who may be deemed to have shared voting, investment and dispositive power with respect to these shares. Each individual managing partner disclaims beneficial ownership of these shares, except to the extent of their pecuniary interest in such shares.

- **T3** (1 de 3 filings):

  > Includes 11,103,333 shares beneficially owned by The Column Group, LP ("TCG LP"), 1,989,801 shares beneficially owned by TCG II LP and 190,000 shares held in trust for which David V. Goeddel and Alena Z. Goeddel serve as co-trustees. The securities directly held by  TCG LP are indirectly held by TCG GP, the general partner of TCG LP. TCG GP shares voting and dispositive power with respect to these shares. The individual managing partners of TCG GP are Peter Svennilson and David Goeddel, who may be deemed to have shared voting, investment and dispositive power with respect to these shares. The Reporting Person disclaims beneficial ownership of the securities except to the extent of his pecuniary interest therein.

- **T4** (1 de 3 filings):

  > Includes  937,500 shares held directly by Ponoi Capital, LP ("Ponoi LP") and 937,500 shares held directly by Ponoi Capital II, LP ("Ponoi II LP"). The securities directly held by Ponoi LP are indirectly held by Ponoi Management, LLC ("Ponoi LLC"), the general partner of Ponoi LP. The securities directly held by Ponoi II LP are indirectly held by Ponoi II Management, LLC ("Ponoi II LLC"), the general partner of Ponoi II LP. The managing partners of Ponoi LLC and Ponoi II LLC are David Goeddel, Peter Svennilson and Tim Kutzkey. The managing partners of Ponoi LLC  and Ponoi II LLC may be deemed to have voting and investment power with respect to such shares. Each individual managing partner disclaims beneficial ownership of these shares, except to the extent of his pecuniary interest in such shares.

- **T5** (1 de 3 filings):

  > Includes 100,000 shares beneficially owned by The Column Group GP, LP ("TCG GP"), 275,957 shares beneficially owned by The Column Group II, LP ("TCG II LP"), and 100,000 shares beneficially owned by The Column Group Management, LP ("TCGM LP"). The Reporting Person disclaims beneficial ownership of the securities except to the extent of his pecuniary interest therein. The securities directly held by TCG II LP are indirectly held by The Column Group II GP, LP ("TCG II GP") the general partner of TCG II LP. TCG II GP shares voting and dispositive power with respect to these shares. The individual managing partners of TCG GP, TCG II GP and TCGM LP are Peter Svennilson and David Goeddel, who may be deemed to have shared voting, investment and dispositive power with respect to these shares. Each individual managing partner disclaims beneficial ownership of these shares, except to the extent of their pecuniary interest in such shares.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 7. Vericity, Inc. (`0001575434`) — 2019-08-07

_pedido: *Vericity*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 8 | 8 | 8 | $16,604,880 | 10 | 001-38945 | 4: 7, 4/A: 1 | 1 |

**Owners (8):** Schacht James W (officer_director); Kim Chris S (officer_director; See Remarks); Campbell Christopher (officer_director; Executive Vice President); Hohmann James E (officer_director; CEO and President); Harkensee James C (officer_director; Executive Vice President); Buchanan John E (officer_director; See Remarks); Hemmings Richard A (officer_director); Zimmerman Laura R (officer_director; See Remarks)

**`transaction_footnote_texts` únicos (1):**

- **T1** (1 de 8 filings):

  > The purpose of this amendment is to correct the description of the change in beneficial ownership from "D" (disposed of) to "A" (acquired).

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (3):**

- **R1** (1 de 8 filings):

  > Executive Vice President, Chief Financial Officer, and Treasurer

- **R2** (1 de 8 filings):

  > Executive Vice President, General Counsel, and Corporate Secretary

- **R3** (1 de 8 filings):

  > Executive Vice President and Chief Marketing Officer

### 8. Cambium Networks Corp (`0001738177`) — 2019-06-28

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 6 | $54,000,000 | 12 | 001-38952 | 4: 6 | 1 |

**Owners (9):** Amen Robert S (ten_percent_and_insider); Slusky Alexander R (ten_percent_and_insider); VECTOR CAPITAL, L.L.C. (ten_percent_and_insider); Vector Cambium Holdings (Cayman), L.P. (ten_percent_and_insider); VECTOR CAPITAL PARTNERS IV, L.P. (ten_percent_and_insider); Vector Capital, Ltd. (ten_percent_and_insider); VECTOR CAPITAL PARTNERS III, L.P. (ten_percent_and_insider); VECTOR ENTREPRENEUR FUND III L P (ten_percent_and_insider); Vector Capital IV, L.P. (ten_percent_and_insider)

**`transaction_footnote_texts` únicos (5):**

- **T1** (3 de 3 filings):

  > These shares are directly owned by Vector Capital IV, L.P. ("VC IV").

- **T2** (1 de 3 filings):

  > Vector Capital Partners IV, L.P. ("VCP IV") is the general partner of VCH and VC IV.  Vector Capital Partners III, L.P. ("VCP III") is the general partner of VEF III.  Vector Capital, Ltd. and Vector Capital, L.L.C. are the general partners of each of VCP IV and VCP III. The board of directors of Vector Capital, Ltd. has the exclusive power and authority to vote, or to direct to vote, and to dispose, or to direct the disposition of, the shares held by each of VCH, VC IV and VEF III and therefore holds indirect voting and dispositive power over the shares held by each of VCH, VC IV and VEF III and may be deemed to be the beneficial owner of such shares. The Reporting Person is on the board of directors of Vector Capital, Ltd. and is a Managing Director of Vector Capital Management, L.P., and disclaims beneficial ownership of such shares in excess of his pecuniary interest in such shares.

- **T3** (3 de 3 filings):

  > These shares are directly owned by Vector Entrepreneur Fund III, LP ("VEF III").

- **T4** (1 de 3 filings):

  > Vector Capital Partners IV, L.P. ("VCP IV") is the general partner of VCH and VC IV.  Vector Capital Partners III, L.P. ("VCP III") is the general partner of VEF III.  Vector Capital, Ltd. and Vector Capital, L.L.C. are the general partners of each of VCP IV and VCP III. The board of directors of Vector Capital, Ltd. has the exclusive power and authority to vote, or to direct to vote, and to dispose, or to direct the disposition of, the shares held by each of VCH, VC IV and VEF III and therefore holds indirect voting and dispositive power over the shares held by each of VCH, VC IV and VEF III and may be deemed to be the beneficial owner of such shares. The Reporting Person is the Chief Investment Officer of Vector Capital Management, L.P., and disclaims beneficial ownership of such shares in excess of his pecuniary interest in such shares.

- **T5** (1 de 3 filings):

  > Vector Capital Partners IV, L.P. ("VCP IV") is the general partner of VCH and VC IV.  Vector Capital Partners III, L.P. ("VCP III") is the general partner of VEF III.  Vector Capital, Ltd. and Vector Capital, L.L.C. are the general partners of each of VCP IV and VCP III. The board of directors of Vector Capital, Ltd. has the exclusive power and authority to vote, or to direct to vote, and to dispose, or to direct the disposition of, the shares held by each of VCH, VC IV and VEF III and therefore holds indirect voting and dispositive power over the shares held by each of VCH, VC IV and VEF III and may be deemed to be the beneficial owner of such shares.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (1):**

- **R1** (1 de 3 filings):

  > Each of Alexander R. Slusky, the Chief Investment Officer of Vector Capital Management, L.P., and Robert Amen, a Managing Director of Vector Capital Management, L.P., serves on the Issuer's board of directors ("Board") as a representative of Vector Capital. By virtue of their representation on the Board, for purposes of Section 16 of the Securities Exchange Act of 1934, as amended, the Reporting Persons are deemed to be directors of the Issuer by deputization.

### 9. Prevail Therapeutics Inc. (`0001714798`) — 2019-06-24

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 3 | $44,999,952 | 17 | 001-38939 | 4: 3 | 1 |

**Owners (4):** ORBIMED ADVISORS LLC (ten_percent_and_insider); OrbiMed Capital GP VI LLC (ten_percent_and_insider); GORDON CARL L (ten_percent_and_insider); Thompson Peter A. (ten_percent_and_insider)

**`transaction_footnote_texts` únicos (6):**

- **T1** (1 de 3 filings):

  > These securities are held of record by OrbiMed Private Investments VI, LP ("OPI VI"). OrbiMed Capital GP VI LLC ("GP VI") is the sole general partner of OPI VI, and OrbiMed Advisors LLC ("Advisors") is the managing member of GP VI. By virtue of such relationships, GP VI and Advisors may be deemed to have voting and investment power with respect to the shares held by OPI VI and as a result may be deemed to have beneficial ownership of such shares. Advisors exercises investment and voting power through a management committee comprised of Carl L. Gordon, Sven H. Borho and Jonathan T. Silverstein.

- **T2** (1 de 3 filings):

  > This report is being jointly filed by GP VI and Advisors. Each of the Reporting Persons disclaims beneficial ownership of the securities reported herein for purposes of Rule 16a-1 (a) under the Securities Exchange At of 1934, as amended (the "Exchange Act"), except to the extent of its pecuniary interest therein, if any. This report shall not be deemed an admission that any of the Reporting Persons are a beneficial owner of such securities for the purpose of Section 16 of the Exchange Act, or for any other purpose. The Reporting Persons have designated representatives, currently Carl L. Gordon ("Gordon"), a member of Advisors, and Peter Thompson ("Thompson"), to serve on the Issuer's board of directors. This report shall not be deemed an admission that any of the Reporting Persons, Gordon or Thompson is a beneficial owner of such securities for the purpose of Section 16 of the Exchange Act, or for any other purpose.

- **T3** (1 de 3 filings):

  > These securities are held of record by OrbiMed Private Investments VI, LP ("OPI VI"). OrbiMed Capital GP VI LLC ("GP VI") is the sole general partner of OPI VI and OrbiMed Advisors LLC ("Advisors"), a registered adviser under the Investment Advisers Act of 1940, as amended, is the sole managing member of GP VI. Advisors exercises investment and voting power through a management committee comprised of Carl Gordon, Ph.D., C.F.A., Sven H. Borho and Jonathan T. Silverstein. By virtue of such relationships, GP VI, Advisors and Dr. Gordon may be deemed to have voting and investment power with respect to the securities held by OPI VI noted above and, as a result may be deemed to have beneficial ownership over such securities. The Reporting Person is a member of Advisors.

- **T4** (1 de 3 filings):

  > Each of GP VI, Advisors, Messrs. Borho and Silverstein and the Reporting Person disclaims beneficial ownership of the securities reported herein for purposes of Rule 16a-1(a) under the Securities and Exchange Act of 1934, as amended (the "Exchange Act"), except to the extent of its or his pecuniary interest therein, if any. This report shall not be deemed an admission that any such entity or person is a beneficial owner of such securities for the purpose of Section 16 of the Exchange Act, or for any other purpose.

- **T5** (1 de 3 filings):

  > These securities are held of record by OrbiMed Private Investments VI, LP ("OPI VI"). OrbiMed Capital GP VI LLC ("GP VI") is the sole general partner of OPI VI and OrbiMed Advisors LLC ("Advisors"), a registered adviser under the Investment Advisers Act of 1940, as amended, is the sole managing member of GP VI. Advisors exercises investment and voting power through a management committee comprised of Carl Gordon, Ph.D., C.F.A., Sven H. Borho and Jonathan T. Silverstein. By virtue of such relationships, GP VI, Advisors and Dr. Gordon may be deemed to have voting and investment power with respect to the securities held by OPI VI noted above and, as a result may be deemed to have beneficial ownership over such securities. The Reporting Person is an employee of Advisors.

- **T6** (1 de 3 filings):

  > Each of GP VI, Advisors, Messrs. Borho and Silverstein and Dr. Gordon and the Reporting Person disclaims beneficial ownership of the securities reported herein for purposes of Rule 16a-1(a) under the Securities and Exchange Act of 1934, as amended (the "Exchange Act"), except to the extent of its or his pecuniary interest therein, if any. This report shall not be deemed an admission that any such entity or person is a beneficial owner of such securities for the purpose of Section 16 of the Exchange Act, or for any other purpose.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 10. GALECTIN THERAPEUTICS INC (`0001133416`) — 2019-05-31

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 6 | 7 | 10 | $40,262,653 | 4.28 | 001-31791 | 4: 8, 4/A: 2 | 1 |

**Owners (6):** Uihlein Richard E (ten_percent_and_insider); LEWIS JOEL (officer_director); OMENN GILBERT S (officer_director); FREEMAN KEVIN D (officer_director); ELDRED KARY (officer_director); CALLICUTT JACK W (officer_director; Chief Financial Officer)

**`transaction_footnote_texts` únicos (2):**

- **T1** (2 de 7 filings):

  > The reporting person is president and director of Ed Uihlein Family Foundation, a not-for-profit corporation.  The reporting person has no pecuniary interest in the shares, however, he shares voting and dispositive power over the shares and, therefore, remains the beneficial owner of the shares solely for the purposes of Section 13(d) of the Securities Exchange Act of 1934.

- **T2** (1 de 7 filings):

  > Reporting Person disclaims beneficial ownership of the reported securities except to the extent of his pecuniary interest therein.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

## 2. Grupo 2 — recurrentes (posibles planes de directores, bancos, REITs, BDCs)

### 11. FRANKLIN FINANCIAL SERVICES CORP /PA/ (`0000723646`) — 2019-01-02

_pedido: *FRANKLIN FINANCIAL SERVICES*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 5 | 5 | 5 | $10,226 | 30.71 | 000-12126 | 4: 5 | 22 |

**Owners (5):** Kerlin Stanley J (officer_director); Cekovich Ronald L (officer_director; svp); Hanks Patricia A (officer_director; svp); Carmack Karen K (officer_director; svp); Duffey Gregory A (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (1):**

- **P1** (1 de 5 filings):

  > Total shares includes shares held directly and indirectly.

**`remarks` únicos (1):**

- **R1** (5 de 5 filings):

  > POA on file with Corporation.

### 12. GERMAN AMERICAN BANCORP, INC. (`0000714395`) — 2019-11-15

_pedido: *GERMAN AMERICAN BANCORP*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 9 | 9 | 9 | $68,532 | 33.743 | 001-15877 | 4: 9 | 19 |

**Owners (9):** Bawel Zachary W (officer_director); KELLY JASON M (officer_director); KLEM U BUTCH (officer_director); Ramsey Chris A (officer_director); SEGER THOMAS W (officer_director); Snowden Raymond Ward (officer_director); Ryan Christina M (officer_director); Wagler Tyson J (officer_director); SHEIDLER JACK (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 13. FIRST FINANCIAL BANCORP /OH/ (`0000708955`) — 2019-01-10

_pedido: *FIRST FINANCIAL BANCORP*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 8 | 8 | 8 | $64,503 | 24.24 | 001-34762 | 4: 8 | 4 |

**Owners (8):** Ach J Wickliffe (officer_director); Berta Vince (officer_director); Booth Cynthia O (officer_director); FINNERTY CORINNE R (officer_director); kramer william j (officer_director); PURKRABEK KNUST SUSAN L (officer_director); olszewski richard e (officer_director); Rahe Maribeth S (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (2):**

- **P1** (1 de 8 filings):

  > Includes 23.9865 shares acquired via dividend reinvestment since reporting person's last filing 10/12/2018.

- **P2** (1 de 8 filings):

  > Includes 75.7261 shares acquired via dividend reinvestment since reporting person's last filing 10/24/2018.

**`remarks` únicos (0):**

_(ninguno)_

### 14. CITIZENS & NORTHERN CORP (`0000810958`) — 2022-01-12

_pedido: *CITIZENS & NORTHERN*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 5 | 5 | 5 | $30,175 | 27.3323 | 000-16084 | 4: 5 | 7 |

**Owners (5):** Schoener Timothy E (officer_director); Shattuck Katherine W (officer_director); Pellegrino Frank G (officer_director); Kilmer Bobbi J (officer_director); Loughery Robert G (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 15. DNB FINANCIAL CORP /PA/ (`0000713671`) — 2019-01-04

_pedido: *DNB FINANCIAL*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 7 | 7 | 7 | $44,363 | 27.2 | 001-34242 | 4: 7 | 5 |

**Owners (7):** Barsz Peter Richard (officer_director); Fillippo Thomas A (officer_director); Joyner Mildred C (officer_director); GRIESSER GERARD F (officer_director); THORNTON JAMES H (officer_director); Biery James R. (officer_director); MURRAY CHARLES A (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 16. Owl Rock Technology Finance Corp. (`0001747777`) — 2019-11-22

_pedido: *Owl Rock Technology Finance*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 4 | 4 | 4 | $8,436,370 | 14.8 | 000-55977 | 4: 4 | 2 |

**Owners (4):** Ostrover Douglas I (officer_director); Kirshenbaum Alan (officer_director; COO and CFO); Packer Craig (officer_director; CEO and President); DAlelio Edward H (officer_director)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (3):**

- **P1** (1 de 4 filings):

  > Reflects the shares held by Owl Rock FIC Tech BDC LLC. Mr. Ostrover disclaims beneficial ownership of these securities except to the extent of his pecuniary interest therein, and this report shall not be deemed an admission for purposes of Section 16 or for any other purpose.

- **P2** (1 de 4 filings):

  > Reflects the shares held by Owl Rock FIC Tech BDC LLC. Mr. Kirshenbaum disclaims beneficial ownership of these securities except to the extent of his pecuniary interest therein, and this report shall not be deemed an admission for purposes of Section 16 or for any other purpose.

- **P3** (1 de 4 filings):

  > Reflects the shares held by Owl Rock FIC Tech BDC LLC. Mr. Packer disclaims beneficial ownership of these securities except to the extent of his pecuniary interest therein, and this report shall not be deemed an admission for purposes of Section 16 or for any other purpose.

**`remarks` únicos (4):**

- **R1** (1 de 4 filings):

  > (2) Victor Lopez is signing on behalf of Mr. Ostrover pursuant to the power of attorney dated October 3, 2018, which was previously filed with the Securities and Exchange Commission as an exhibit to the Form 3  Mr. Ostrover filed on October 9, 2018.

- **R2** (1 de 4 filings):

  > (2) Victor Lopez is signing on behalf of Mr. Kirshenbaum pursuant to the power of attorney dated August 7, 2018, which was previously filed with the Securities and Exchange Commission as an exhibit to the Form 3  Mr. Kirshenbaum filed on October 9, 2018.

- **R3** (1 de 4 filings):

  > (2) Victor Lopez is signing on behalf of Mr. Packer pursuant to the power of attorney dated August 7, 2018, which was previously filed with the Securities and Exchange Commission as an exhibit to the Form 3  Mr. Packer filed on October 9, 2018.

- **R4** (1 de 4 filings):

  > (1) Victor Lopez is signing on behalf of Mr. D'Alelio pursuant to the power of attorney dated October 7, 2018, which was previously filed with the Securities and Exchange Commission as an exhibit to the Form 3 Mr. D'Alelio filed on October 9, 2018.

### 17. TCG BDC II, Inc. (`0001702510`) — 2019-02-15

_pedido: *TCG BDC II*_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 3 | 3 | 3 | $13,545 | 20.87 | 000-55848 | 4: 3 | 3 |

**Owners (3):** Hart Michael Anthony (officer_director; CEO); Rathi Venugopal (officer_director; Treasurer); Hennigan Thomas M (officer_director; CFO)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 18. BANK OF SOUTH CAROLINA CORP (`0001007273`) — 2019-04-17

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 4 | 4 | 4 | $756,800 | 18.92 | 000-27702 | 4: 4 | 5 |

**Owners (4):** Hassell Fleetwood S (officer_director; President); Walpole Eugene H IV (officer_director; Chief Financial Officer); SASS DOUGLAS H (officer_director; Executive Vice President); Sharry Sheryl G (officer_director; ESOP Trustee)

**`transaction_footnote_texts` únicos (0):**

_(ninguno)_

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (1):**

- **R1** (4 de 4 filings):

  > ESOP

### 19. Conifer Holdings, Inc. (`0001502292`) — 2019-11-06

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 7 | 7 | 7 | $2,728,516 | 4.5 | 001-37536 | 4: 7 | 4 |

**Owners (7):** Hakala Jeffrey Anthony (officer_director); PETCOFF JAMES G (ten_percent_and_insider; Chairman and CEO); RONEY BRIAN J (officer_director; President); SARAFA JOSEPH D (officer_director); WILLIAMS R JAMISON JR (officer_director); Petcoff Nicholas J (officer_director; EVP, Secretary); Petcoff Andrew (officer_director; SVP, Marketing)

**`transaction_footnote_texts` únicos (1):**

- **T1** (1 de 7 filings):

  > The shares are held directly by Clarkston Ventures, LLC ("CV") and indirectly by Mr. Hakala as the managing partner of CV. Mr. Hakala disclaims beneficial ownership in the shares held by CV except to the extent of his pecuniary ownership therein.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (0):**

_(ninguno)_

### 20. EVERFLOW EASTERN PARTNERS LP (`0000868082`) — 2022-01-31

_**reemplazo automático** (emisor pedido no disponible)_

| Unidades económicas | Filings | Filas L5 | Volumen total | Precio único | SEC FILE NUMBER | Tipos de documento | Episodios idénticos del emisor |
|---|---|---|---|---|---|---|---|
| 4 | 4 | 4 | $2,992 | 0.75 | 000-19279 | 4: 4 | 3 |

**Owners (4):** Rathburn Michael W (officer_director; See Remarks); Staebler Brian A (officer_director; See Remarks); KORNER THOMAS L (officer_director); SISKOVIC WILLIAM A (officer_director; See Remarks)

**`transaction_footnote_texts` únicos (1):**

- **T1** (4 de 4 filings):

  > Represents the reporting person's proportionate interest in securities owned by Wahoo Energy LLC.

**`post_holding_footnote_texts` únicos (0):**

_(ninguno)_

**`remarks` únicos (3):**

- **R1** (1 de 4 filings):

  > Vice President, Secretary-Treasurer, and Principal Financial and Accounting Officer of the Managing Member of the General Partner of Everflow Eastern Partners, L.P.

- **R2** (1 de 4 filings):

  > President and Chief Executive Officer of the Managing Member of the General Partner of Everflow Eastern Partners, L.P.

- **R3** (1 de 4 filings):

  > Vice President of the Managing Member of the General Partner of Everflow Eastern Partners, L.P.


---
Guard de red: sockets bloqueados durante toda la ejecución; intentos de conexión = **0**.
