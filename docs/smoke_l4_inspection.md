# Inspección offline de posibles fugas en Nivel 4 (smoke)

Generado por `python -m insider_intel.lakehouse.inspect_l4` el 2026-12-01 01:40:42 Hora estándar de Argentina. Trimestres: 2019q2. Fuente: Parquet en `data\processed\lakehouse`. Sin precios ni retornos.

> Corrida `2019q2`: limit=250, selección=lexicographic (pre-md5 fix), 250 filings. **Muestra parcial: no representativa del trimestre.**

## A. Clusters L4 con ≥ 3 unidades económicas

Episodios encontrados: **12** (misma definición que `audit_pilot`: ventana greedy de 7 días calendario por emisor, unidades = componentes de owners unidos por accession).

| # | issuer_cik | issuer_name | Desde | Hasta | Filings | Compradores ingenuos | Unidades económicas |
|---|---|---|---|---|---|---|---|
| 1 | 0000019612 | CHEMICAL FINANCIAL CORP | 2019-06-13 | 2019-06-13 | 4 | 4 | 4 |
| 2 | 0000025475 | CRAWFORD & CO | 2019-05-30 | 2019-06-05 | 4 | 3 | 3 |
| 3 | 0000028823 | DIEBOLD NIXDORF, Inc | 2019-05-02 | 2019-05-02 | 4 | 4 | 4 |
| 4 | 0000049728 | IEC ELECTRONICS CORP | 2019-05-10 | 2019-05-15 | 3 | 3 | 3 |
| 5 | 0000108985 | YORK WATER CO | 2019-04-15 | 2019-04-16 | 16 | 16 | 16 |
| 6 | 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-04-01 | 2019-04-01 | 7 | 7 | 7 |
| 7 | 0000715579 | ACNB CORP | 2019-06-14 | 2019-06-14 | 3 | 3 | 3 |
| 8 | 0000794367 | Macy's, Inc. | 2019-05-17 | 2019-05-23 | 3 | 3 | 3 |
| 9 | 0000842517 | ISABELLA BANK Corp | 2019-04-26 | 2019-05-01 | 9 | 7 | 7 |
| 10 | 0000874501 | AMBAC FINANCIAL GROUP INC | 2019-05-13 | 2019-05-17 | 4 | 3 | 3 |
| 11 | 0000874501 | AMBAC FINANCIAL GROUP INC | 2019-05-30 | 2019-05-31 | 5 | 4 | 4 |
| 12 | 0000883945 | USA TRUCK INC | 2019-05-01 | 2019-05-02 | 7 | 7 | 7 |

### A.1 CHEMICAL FINANCIAL CORP (`0000019612`) — 2019-06-13 a 2019-06-13 — 4 unidades económicas, 4 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000019612-19-000127 | 1 | KLAESER DENNIS L | officer_director | Executive V.P., C.F.O. | 2019-06-13 | 10018 | 39.15 | D |  | — |
| 0000019612-19-000128 | 1 | Provost David T | officer_director | CEO & President | 2019-06-13 | 10100 | 39.187 | D |  | T1 |
| 0000019612-19-000129 | 1 | TORGOW GARY | officer_director |  | 2019-06-13 | 10100 | 39.187 | D |  | T1 |
| 0000019612-19-000130 | 1 | SHAFER THOMAS C | officer_director | Officer of Principal Bus. Unit | 2019-06-13 | 6380 | 39.124 | D |  | T2 |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 2 vez/veces: `0000019612-19-000128:F1`, `0000019612-19-000129:F1`):

  > The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $39.00 to $39.37, inclusive. The reporting person undertakes to provide to Chemical Financial Corporation, any security holder of Chemical Financial Corporation, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the ranges set forth in this footnote.

- **T2** (`transaction_footnote`, usado 1 vez/veces: `0000019612-19-000130:F1`):

  > The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $38.97 to $39.20, inclusive. The reporting person undertakes to provide to Chemical Financial Corporation, any security holder of Chemical Financial Corporation, or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the ranges set forth in this footnote.

### A.2 CRAWFORD & CO (`0000025475`) — 2019-05-30 a 2019-06-05 — 3 unidades económicas, 9 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000025475-19-000077 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-30 | 1000 | 8.5855 | D |  | T1 |
| 0000025475-19-000077 | 2 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-31 | 1000 | 8.56 | D |  | — |
| 0000025475-19-000077 | 3 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-31 | 500 | 8.40 | D |  | — |
| 0000025475-19-000077 | 4 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-03 | 1000 | 8.30 | D |  | — |
| 0000025475-19-000079 | 1 | CRAWFORD JESSE C | ten_percent_and_insider |  | 2019-06-03 | 5000 | 8.4337 | D |  | T2 |
| 0000025475-19-000079 | 2 | CRAWFORD JESSE C | ten_percent_and_insider |  | 2019-06-03 | 5000 | 8.3738 | D |  | T3 |
| 0000025475-19-000081 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-04 | 562 | 8.65 | D |  | — |
| 0000025475-19-000083 | 1 | Verma Rohit | officer_director | EVP-Chief Operating Officer | 2019-06-04 | 978 | 8.65 | D |  | — |
| 0000025475-19-000081 | 2 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-05 | 1000 | 8.9424 | D |  | — |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000077:F1`):

  > $8.5855 is the weighted average price for a range of purchases between $8.57 and $8.59.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchases at each separate price.

- **T2** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000079:F1`):

  > $8.4337 is the weighted average price for a range of purchases between $8.3978 and $8.4382.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T3** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000079:F2`):

  > $8.3738 is the weighted average price for a range of purchases between $8.3451 and $8.375.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

### A.3 DIEBOLD NIXDORF, Inc (`0000028823`) — 2019-05-02 a 2019-05-02 — 4 unidades económicas, 6 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000028823-19-000127 | 1 | Anton Arthur F | officer_director |  | 2019-05-02 | 25000 | 9.0093 | D |  | P1 |
| 0000028823-19-000128 | 1 | Heyden Olaf Robert | officer_director | SVP, Services | 2019-05-02 | 7350 | 9.12 | D |  | T1, P1 |
| 0000028823-19-000128 | 2 | Heyden Olaf Robert | officer_director | SVP, Services | 2019-05-02 | 4900 | 9.15 | D |  | T2, P1 |
| 0000028823-19-000128 | 3 | Heyden Olaf Robert | officer_director | SVP, Services | 2019-05-02 | 7750 | 9.18 | D |  | T3, P1 |
| 0000028823-19-000129 | 1 | COSTELLO ELLEN | officer_director |  | 2019-05-02 | 3000 | 9.05 | D |  | P1 |
| 0000028823-19-000131 | 1 | RUTHERFORD JEFFREY L | officer_director | SVP and CFO | 2019-05-02 | 10000 | 9.119 | D |  | P1 |

Textos literales (nuevos para este emisor):

- **P1** (`post_holding_footnote`, usado 4 vez/veces: `0000028823-19-000127:F1`, `0000028823-19-000128:F2`, `0000028823-19-000129:F1`, `0000028823-19-000131:F1`):

  > Number includes restricted stock units.

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000028823-19-000128:F1`):

  > Original purchase price was EUR 8.164.  USD amount based on the currency exchange rate for purchase date.

- **T2** (`transaction_footnote`, usado 1 vez/veces: `0000028823-19-000128:F3`):

  > Original purchase price was EUR 8.192.  USD amount based on the currency exchange rate for purchase date.

- **T3** (`transaction_footnote`, usado 1 vez/veces: `0000028823-19-000128:F4`):

  > Original purchase price was EUR 8.212.  USD amount based on the currency exchange rate for purchase date.

### A.4 IEC ELECTRONICS CORP (`0000049728`) — 2019-05-10 a 2019-05-15 — 3 unidades económicas, 3 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000049728-19-000065 | 1 | Barbato Thomas L | officer_director | CFO | 2019-05-10 | 7500 | 6.36 | D |  | T1 |
| 0000049728-19-000068 | 1 | HADEED CHARLES P | officer_director |  | 2019-05-15 | 459 | 6 | D |  | — |
| 0000049728-19-000069 | 1 | Nowak Jeremy R | officer_director |  | 2019-05-15 | 12500 | 6.49 | D |  | — |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000049728-19-000065:F1`):

  > The price reported in Column 4 is a weighted average price. These shares were purchased in multiple transactions at prices ranging from $6.32 to $6.36, inclusive. The reporting person undertakes to provide to IEC Electronics Corp., any security holder of IEC Electronics Corp., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range reported above.

### A.5 YORK WATER CO (`0000108985`) — 2019-04-15 a 2019-04-16 — 16 unidades económicas, 27 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000108985-19-000034 | 1 | McGlaughlin Erin C | officer_director |  | 2019-04-15 | 4.519 | 33.9114 | D |  | — |
| 0000108985-19-000035 | 1 | Cawley James H | officer_director |  | 2019-04-15 | 1.053 | 33.9114 | D |  | — |
| 0000108985-19-000036 | 1 | DOTZEL CYNTHIA | officer_director |  | 2019-04-15 | 30.689 | 33.9114 | D |  | — |
| 0000108985-19-000037 | 1 | GANG MICHAEL W | officer_director |  | 2019-04-15 | 54.407 | 33.9114 | D |  | — |
| 0000108985-19-000038 | 1 | KAIN GEORGE HAY III ESQ | officer_director |  | 2019-04-15 | 0.005 | 33.9114 | D |  | — |
| 0000108985-19-000039 | 1 | Keller Jody L | officer_director |  | 2019-04-15 | 11.676 | 33.9114 | D |  | — |
| 0000108985-19-000040 | 1 | NEWCOMER ROBERT P | officer_director |  | 2019-04-15 | 28.736 | 33.9114 | D |  | — |
| 0000108985-19-000041 | 1 | Rasmussen Steven R | officer_director |  | 2019-04-15 | 9.544 | 33.9114 | D |  | — |
| 0000108985-19-000042 | 1 | Waters Ernest J | officer_director |  | 2019-04-15 | 4.633 | 33.9114 | D |  | — |
| 0000108985-19-000043 | 1 | Hardman Mark J | officer_director | VP- Technology | 2019-04-15 | 1.065 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 1 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-15 | 271.162 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 2 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-15 | 63.066 | 33.9114 | I | by Spouse | — |
| 0000108985-19-000045 | 1 | BRACEY VERNON L | officer_director | VP- Customer Service | 2019-04-15 | 2.86 | 33.9114 | D |  | — |
| 0000108985-19-000046 | 1 | Colon Natalee | officer_director | VP- Human Resources | 2019-04-15 | 2.224 | 33.9114 | D |  | — |
| 0000108985-19-000047 | 1 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 65.796 | 33.9114 | D |  | — |
| 0000108985-19-000047 | 2 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 1.305 | 33.9114 | I | by child- Thomas | — |
| 0000108985-19-000047 | 3 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 0.655 | 33.9114 | I | by child- Lauren | — |
| 0000108985-19-000047 | 4 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 1.423 | 33.9114 | I | by child- Brian | — |
| 0000108985-19-000047 | 5 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 0.444 | 33.9114 | I | by child- Kevin | — |
| 0000108985-19-000048 | 1 | Poff Matthew E | officer_director | Chief Financial Officer | 2019-04-15 | 2.493 | 33.9114 | D |  | — |
| 0000108985-19-000049 | 1 | Snyder Mark S | officer_director | VP- Engineering | 2019-04-15 | 8.95 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 3 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-16 | 173.772 | 32.3238 | D |  | — |
| 0000108985-19-000045 | 2 | BRACEY VERNON L | officer_director | VP- Customer Service | 2019-04-16 | 16.09 | 32.3238 | D |  | — |
| 0000108985-19-000046 | 2 | Colon Natalee | officer_director | VP- Human Resources | 2019-04-16 | 15.688 | 32.3238 | D |  | — |
| 0000108985-19-000047 | 6 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-16 | 140.787 | 32.3238 | D |  | — |
| 0000108985-19-000048 | 2 | Poff Matthew E | officer_director | Chief Financial Officer | 2019-04-16 | 4.022 | 32.3238 | D |  | — |
| 0000108985-19-000049 | 2 | Snyder Mark S | officer_director | VP- Engineering | 2019-04-16 | 24.135 | 32.3238 | D |  | — |

Textos literales (nuevos para este emisor):

_(sin textos nuevos para este emisor)_

### A.6 DNB FINANCIAL CORP /PA/ (`0000713671`) — 2019-04-01 a 2019-04-01 — 7 unidades económicas, 7 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000713671-19-000030 | 1 | Barsz Peter Richard | officer_director |  | 2019-04-01 | 196 | 38.36 | D |  | — |
| 0000713671-19-000031 | 1 | Biery James R. | officer_director |  | 2019-04-01 | 151 | 38.36 | D |  | — |
| 0000713671-19-000032 | 1 | Fillippo Thomas A | officer_director |  | 2019-04-01 | 200 | 38.36 | D |  | — |
| 0000713671-19-000033 | 1 | GRIESSER GERARD F | officer_director |  | 2019-04-01 | 196 | 38.36 | D |  | — |
| 0000713671-19-000034 | 1 | Joyner Mildred C | officer_director |  | 2019-04-01 | 242 | 38.36 | D |  | — |
| 0000713671-19-000035 | 1 | MURRAY CHARLES A | officer_director |  | 2019-04-01 | 249 | 38.36 | D |  | — |
| 0000713671-19-000036 | 1 | Malloy James A | officer_director | CLO | 2019-04-01 | 73 | 38.36 | D |  | — |

Textos literales (nuevos para este emisor):

_(sin textos nuevos para este emisor)_

### A.7 ACNB CORP (`0000715579`) — 2019-06-14 a 2019-06-14 — 3 unidades económicas, 3 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000715579-19-000046 | 1 | ELSNER FRANK III | officer_director | Chairman of the Board | 2019-06-14 | 6.8549 | 36.47 | D |  | T1, P1 |
| 0000715579-19-000047 | 1 | HELT JAMES | officer_director | President & CEO | 2019-06-14 | 68.5495 | 36.47 | D |  | T1, P2 |
| 0000715579-19-000049 | 1 | GLASS LYNDA L | officer_director | EVP, Secretary & CGO | 2019-06-14 | 27.4198 | 36.47 | D |  | T1, P3 |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 3 vez/veces: `0000715579-19-000046:F1`, `0000715579-19-000047:F1`, `0000715579-19-000049:F1`):

  > The date of execution was determined in accordance with SEC Rule 16a-3(g)(2) and (g)(4).

- **P1** (`post_holding_footnote`, usado 1 vez/veces: `0000715579-19-000046:F2`):

  > The amount of securities beneficially owned includes 11.301069 shares of common stock purchased for the same Transaction Date of June 14, 2019, through the automatic reinvestment of dividends under the ACNB Corporation Dividend Reinvestment and Stock Purchase Plan, which are exempt from the reporting requirements of Section 16 of the Securities Exchange Act of 1934.

- **P2** (`post_holding_footnote`, usado 1 vez/veces: `0000715579-19-000047:F2`):

  > The amount of securities beneficially owned includes 3.638333 shares of common stock purchased for the same Transaction Date of June 14, 2019, through the automatic reinvestment of dividends under the ACNB Corporation Dividend Reinvestment and Stock Purchase Plan, which are exempt from the reporting requirements of Section 16 of the Securities Exchange Act of 1934.

- **P3** (`post_holding_footnote`, usado 1 vez/veces: `0000715579-19-000049:F2`):

  > The amount of securities beneficially owned includes 29.691527 shares of common stock purchased for the same Transaction Date of June 14, 2019, through the automatic reinvestment of dividends under the ACNB Corporation Dividend Reinvestment and Stock Purchase Plan, which are exempt from the reporting requirements of Section 16 of the Securities Exchange Act of 1934.

### A.8 Macy's, Inc. (`0000794367`) — 2019-05-17 a 2019-05-23 — 3 unidades económicas, 5 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000794367-19-000064 | 1 | Gennette Jeffrey | officer_director | Chairman and CEO | 2019-05-17 | 3472 | 21.96 | D |  | R1 |
| 0000794367-19-000064 | 2 | Gennette Jeffrey | officer_director | Chairman and CEO | 2019-05-17 | 1528 | 21.95 | D |  | R1 |
| 0000794367-19-000067 | 1 | BLAKE FRANCIS S | officer_director |  | 2019-05-22 | 2200 | 21.625 | D |  | — |
| 0000794367-19-000067 | 2 | BLAKE FRANCIS S | officer_director |  | 2019-05-22 | 7800 | 21.6268 | D |  | — |
| 0000794367-19-000068 | 1 | Lawton III Harry A | officer_director | President | 2019-05-23 | 5000 | 21.37 | D |  | R1 |

Textos literales (nuevos para este emisor):

- **R1** (`remarks`, usado 2 vez/veces: `0000794367-19-000064`, `0000794367-19-000068`):

  > Exhibit List:
  > 
  > Exhibit 24 - Power of Attorney

### A.9 ISABELLA BANK Corp (`0000842517`) — 2019-04-26 a 2019-05-01 — 7 unidades económicas, 11 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000842517-19-000084 | 1 | Barnes Jeffrey J | officer_director |  | 2019-04-26 | 79.8913 | 23 | D |  | — |
| 0000842517-19-000085 | 1 | Varner Gregory V | officer_director |  | 2019-04-26 | 269.0217 | 23 | D |  | — |
| 0000842517-19-000086 | 1 | Bourland Jill | officer_director |  | 2019-04-26 | 94.0217 | 23 | D |  | — |
| 0000842517-19-000087 | 1 | Opperman Sarah R | officer_director |  | 2019-04-26 | 101.6304 | 23 | D |  | — |
| 0000842517-19-000088 | 1 | Evans Jae A | officer_director | President & CEO | 2019-04-26 | 152 | 23 | D |  | — |
| 0000842517-19-000092 | 1 | Bourland Jill | officer_director |  | 2019-04-26 | 94.0217 | 23 | D |  | — |
| 0000842517-19-000093 | 1 | Varner Gregory V | officer_director |  | 2019-04-26 | 269.0217 | 23 | D |  | — |
| 0000842517-19-000092 | 2 | Bourland Jill | officer_director |  | 2019-04-30 | 11.7713 | 22.30 | D |  | — |
| 0000842517-19-000093 | 2 | Varner Gregory V | officer_director |  | 2019-04-30 | 75.6726 | 22.30 | D |  | — |
| 0000842517-19-000090 | 1 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-05-01 | 14.1576 | 21.19 | D |  | — |
| 0000842517-19-000091 | 1 | Schwind Jerome E | officer_director | President | 2019-05-01 | 18.8768 | 21.19 | D |  | — |

Textos literales (nuevos para este emisor):

_(sin textos nuevos para este emisor)_

### A.10 AMBAC FINANCIAL GROUP INC (`0000874501`) — 2019-05-13 a 2019-05-17 — 3 unidades económicas, 9 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000874501-19-000070 | 1 | Trick David | officer_director | Exec VP, CFO & Treasurer | 2019-05-13 | 3000 | 16.68 | D |  | — |
| 0000874501-19-000072 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.75 | D |  | — |
| 0000874501-19-000072 | 2 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.93 | D |  | — |
| 0000874501-19-000072 | 3 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.72 | D |  | — |
| 0000874501-19-000072 | 4 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 1500 | 16.86 | D |  | — |
| 0000874501-19-000074 | 1 | Ksenak Stephen Michael | officer_director | Sr. MD & General Counsel | 2019-05-14 | 2267 | 17.28 | D |  | — |
| 0000874501-19-000074 | 2 | Ksenak Stephen Michael | officer_director | Sr. MD & General Counsel | 2019-05-14 | 733 | 17.27 | D |  | — |
| 0000874501-19-000088 | 3 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-17 | 1500 | 16.46 | D |  | — |
| 0000874501-19-000088 | 4 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-17 | 2000 | 16.50 | D |  | — |

Textos literales (nuevos para este emisor):

_(sin textos nuevos para este emisor)_

### A.11 AMBAC FINANCIAL GROUP INC (`0000874501`) — 2019-05-30 a 2019-05-31 — 4 unidades económicas, 9 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000874501-19-000094 | 1 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 995 | 15.25 | D |  | — |
| 0000874501-19-000094 | 2 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 5 | 15.24 | D |  | — |
| 0000874501-19-000094 | 3 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 1000 | 15.10 | D |  | — |
| 0000874501-19-000095 | 1 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 995 | 15.25 | D |  | — |
| 0000874501-19-000095 | 2 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 5 | 15.24 | D |  | — |
| 0000874501-19-000095 | 3 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 1000 | 15.18 | D |  | T1 |
| 0000874501-19-000098 | 1 | Trick David | officer_director | Exec VP, CFO & Treasurer | 2019-05-31 | 2000 | 15.16 | D |  | — |
| 0000874501-19-000100 | 1 | Smith R Sharon | officer_director | Senior Managing Director | 2019-05-31 | 1330 | 15.02 | D |  | — |
| 0000874501-19-000102 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-31 | 2000 | 14.99 | D |  | — |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000874501-19-000095:F1`):

  > This Form 4A is being filed to correct an error in the purchase price listed in the original Form 4.

### A.12 USA TRUCK INC (`0000883945`) — 2019-05-01 a 2019-05-02 — 7 unidades económicas, 7 filas L4

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000883945-19-000059 | 1 | Reed James D | officer_director | President and CEO | 2019-05-01 | 2500 | 13.6596 | D |  | — |
| 0000883945-19-000061 | 1 | Bates Jason R. | officer_director | EVP, Chief Financial Officer | 2019-05-01 | 13500 | 13.7529 | D |  | T1 |
| 0000883945-19-000063 | 1 | Creager Robert E. | officer_director |  | 2019-05-01 | 3600 | 13.869 | D |  | T2 |
| 0000883945-19-000065 | 1 | Greene Alexander David | officer_director |  | 2019-05-01 | 7325 | 13.6971 | D |  | T3 |
| 0000883945-19-000069 | 1 | King Zachary B | officer_director | VP, Corporate Controller, PAO | 2019-05-01 | 500 | 13.6473 | D |  | T4 |
| 0000883945-19-000071 | 1 | Guin Timothy W | officer_director | EVP & Chief Commercial Officer | 2019-05-01 | 1000 | 13.5435 | D |  | T5 |
| 0000883945-19-000073 | 1 | GLASER THOMAS M | officer_director |  | 2019-05-02 | 2900 | 13.8488 | D |  | T6 |

Textos literales (nuevos para este emisor):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000061:F1`):

  > The price reported in Column 4 is a weighted average price.  These shares were purchased in multiple transactions at prices ranging from $13.50 to $13.9250, inclusive.  The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth above.

- **T2** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000063:F1`):

  > The price reported in Column 4 is a weighted average price.  These shares were purchased in multiple transactions at prices ranging from $13.7425 to $13.90, inclusive.  The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth above.

- **T3** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000065:F1`):

  > The price reported in Column 4 is a weighted average price.  These shares were purchased in multiple transactions at prices ranging from $13.625 to $13.75, inclusive.  The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth above.

- **T4** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000069:F1`):

  > The price reported in Column 4 is a weighted average price. The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth above.

- **T5** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000071:F1`):

  > The price reported in Column 4 is a weighted average price.  The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the number of shares purchased at each separate price within the range set forth above.

- **T6** (`transaction_footnote`, usado 1 vez/veces: `0000883945-19-000073:F1`):

  > The price reported in Column 4 is a weighted average price. The reporting person undertakes to provide to USA Truck, Inc., any security holder of USA Truck, Inc., or the staff of the Securities and Exchange Commission, upon request, full information regarding the prices and numbers of shares purchased.

## B. Emisores de alta frecuencia en el Top 10 de L4

Indicadores descriptivos automáticos (sin interpretación) + textos literales. Las filas muestran `shares`/`price_per_share` exactos tal como fueron presentados.

### YORK WATER CO (`0000108985`) — todas las filas

| Indicador | Valor |
|---|---|
| Filas L4 | 33 |
| Filings | 22 |
| Owners distintos | 16 |
| Fechas de transacción distintas | 5 |
| Filas por filing | 1.50 |
| shares mín / mediana / máx | 0.005 / 15.688 / 271.162 |
| Filas con shares < 100 | 30 |
| Filas con shares fraccionarias | 33 |
| Filas indirectas (I) | 5 |
| nature_of_ownership distintas | 5 |
| Precio mín / máx | 32.3238 / 34.9325 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 28 |
| I | by child- Kevin | 1 |
| I | by child- Lauren | 1 |
| I | by child- Thomas | 1 |
| I | by child- Brian | 1 |
| I | by Spouse | 1 |

Filas (33 de 33):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000108985-19-000034 | 1 | McGlaughlin Erin C | officer_director |  | 2019-04-15 | 4.519 | 33.9114 | D |  | — |
| 0000108985-19-000035 | 1 | Cawley James H | officer_director |  | 2019-04-15 | 1.053 | 33.9114 | D |  | — |
| 0000108985-19-000036 | 1 | DOTZEL CYNTHIA | officer_director |  | 2019-04-15 | 30.689 | 33.9114 | D |  | — |
| 0000108985-19-000037 | 1 | GANG MICHAEL W | officer_director |  | 2019-04-15 | 54.407 | 33.9114 | D |  | — |
| 0000108985-19-000038 | 1 | KAIN GEORGE HAY III ESQ | officer_director |  | 2019-04-15 | 0.005 | 33.9114 | D |  | — |
| 0000108985-19-000039 | 1 | Keller Jody L | officer_director |  | 2019-04-15 | 11.676 | 33.9114 | D |  | — |
| 0000108985-19-000040 | 1 | NEWCOMER ROBERT P | officer_director |  | 2019-04-15 | 28.736 | 33.9114 | D |  | — |
| 0000108985-19-000041 | 1 | Rasmussen Steven R | officer_director |  | 2019-04-15 | 9.544 | 33.9114 | D |  | — |
| 0000108985-19-000042 | 1 | Waters Ernest J | officer_director |  | 2019-04-15 | 4.633 | 33.9114 | D |  | — |
| 0000108985-19-000043 | 1 | Hardman Mark J | officer_director | VP- Technology | 2019-04-15 | 1.065 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 1 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-15 | 271.162 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 2 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-15 | 63.066 | 33.9114 | I | by Spouse | — |
| 0000108985-19-000045 | 1 | BRACEY VERNON L | officer_director | VP- Customer Service | 2019-04-15 | 2.86 | 33.9114 | D |  | — |
| 0000108985-19-000046 | 1 | Colon Natalee | officer_director | VP- Human Resources | 2019-04-15 | 2.224 | 33.9114 | D |  | — |
| 0000108985-19-000047 | 1 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 65.796 | 33.9114 | D |  | — |
| 0000108985-19-000047 | 2 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 1.305 | 33.9114 | I | by child- Thomas | — |
| 0000108985-19-000047 | 3 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 0.655 | 33.9114 | I | by child- Lauren | — |
| 0000108985-19-000047 | 4 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 1.423 | 33.9114 | I | by child- Brian | — |
| 0000108985-19-000047 | 5 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-15 | 0.444 | 33.9114 | I | by child- Kevin | — |
| 0000108985-19-000048 | 1 | Poff Matthew E | officer_director | Chief Financial Officer | 2019-04-15 | 2.493 | 33.9114 | D |  | — |
| 0000108985-19-000049 | 1 | Snyder Mark S | officer_director | VP- Engineering | 2019-04-15 | 8.95 | 33.9114 | D |  | — |
| 0000108985-19-000044 | 3 | HINES JEFFREY R | officer_director | CEO & President | 2019-04-16 | 173.772 | 32.3238 | D |  | — |
| 0000108985-19-000045 | 2 | BRACEY VERNON L | officer_director | VP- Customer Service | 2019-04-16 | 16.09 | 32.3238 | D |  | — |
| 0000108985-19-000046 | 2 | Colon Natalee | officer_director | VP- Human Resources | 2019-04-16 | 15.688 | 32.3238 | D |  | — |
| 0000108985-19-000047 | 6 | Hand Joseph Thomas | officer_director | Chief Operating Officer | 2019-04-16 | 140.787 | 32.3238 | D |  | — |
| 0000108985-19-000048 | 2 | Poff Matthew E | officer_director | Chief Financial Officer | 2019-04-16 | 4.022 | 32.3238 | D |  | — |
| 0000108985-19-000049 | 2 | Snyder Mark S | officer_director | VP- Engineering | 2019-04-16 | 24.135 | 32.3238 | D |  | — |
| 0000108985-19-000050 | 1 | Rasmussen Steven R | officer_director |  | 2019-04-22 | 18.018 | 33.2999 | D |  | — |
| 0000108985-19-000051 | 1 | McGlaughlin Erin C | officer_director |  | 2019-04-22 | 30.03 | 33.2999 | D |  | — |
| 0000108985-19-000073 | 1 | Rasmussen Steven R | officer_director |  | 2019-05-20 | 17.176 | 34.9325 | D |  | — |
| 0000108985-19-000074 | 1 | McGlaughlin Erin C | officer_director |  | 2019-05-20 | 28.627 | 34.9325 | D |  | — |
| 0000108985-19-000075 | 1 | Rasmussen Steven R | officer_director |  | 2019-06-20 | 17.269 | 34.744 | D |  | — |
| 0000108985-19-000076 | 1 | McGlaughlin Erin C | officer_director |  | 2019-06-20 | 28.782 | 34.744 | D |  | — |

Textos literales del emisor (todas sus filas L4):

_(sin textos nuevos para este emisor)_

### ISABELLA BANK Corp (`0000842517`) — todas las filas

| Indicador | Valor |
|---|---|
| Filas L4 | 18 |
| Filings | 13 |
| Owners distintos | 7 |
| Fechas de transacción distintas | 9 |
| Filas por filing | 1.38 |
| shares mín / mediana / máx | 11.7713 / 24.1824 / 269.022 |
| Filas con shares < 100 | 14 |
| Filas con shares fraccionarias | 17 |
| Filas indirectas (I) | 0 |
| nature_of_ownership distintas | 0 |
| Precio mín / máx | 21.19 / 23 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 18 |

Filas (18 de 18):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000842517-19-000074 | 1 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-01-02 | 13.9991 | 21.43 | D |  | — |
| 0000842517-19-000074 | 2 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-02-01 | 13.73 | 21.85 | D |  | — |
| 0000842517-19-000074 | 3 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-03-01 | 13.1579 | 22.80 | D |  | — |
| 0000842517-19-000079 | 2 | Schwind Jerome E | officer_director | President | 2019-03-29 | 17.7305 | 22.56 | D |  | — |
| 0000842517-19-000074 | 4 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-04-01 | 13.2979 | 22.56 | D |  | P1 |
| 0000842517-19-000084 | 1 | Barnes Jeffrey J | officer_director |  | 2019-04-26 | 79.8913 | 23 | D |  | — |
| 0000842517-19-000085 | 1 | Varner Gregory V | officer_director |  | 2019-04-26 | 269.0217 | 23 | D |  | — |
| 0000842517-19-000086 | 1 | Bourland Jill | officer_director |  | 2019-04-26 | 94.0217 | 23 | D |  | — |
| 0000842517-19-000087 | 1 | Opperman Sarah R | officer_director |  | 2019-04-26 | 101.6304 | 23 | D |  | — |
| 0000842517-19-000088 | 1 | Evans Jae A | officer_director | President & CEO | 2019-04-26 | 152 | 23 | D |  | — |
| 0000842517-19-000092 | 1 | Bourland Jill | officer_director |  | 2019-04-26 | 94.0217 | 23 | D |  | — |
| 0000842517-19-000093 | 1 | Varner Gregory V | officer_director |  | 2019-04-26 | 269.0217 | 23 | D |  | — |
| 0000842517-19-000092 | 2 | Bourland Jill | officer_director |  | 2019-04-30 | 11.7713 | 22.30 | D |  | — |
| 0000842517-19-000093 | 2 | Varner Gregory V | officer_director |  | 2019-04-30 | 75.6726 | 22.30 | D |  | — |
| 0000842517-19-000090 | 1 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-05-01 | 14.1576 | 21.19 | D |  | — |
| 0000842517-19-000091 | 1 | Schwind Jerome E | officer_director | President | 2019-05-01 | 18.8768 | 21.19 | D |  | — |
| 0000842517-19-000109 | 2 | Schwind Jerome E | officer_director | President | 2019-06-03 | 27.637 | 21.71 | D |  | — |
| 0000842517-19-000111 | 1 | WHEELER PEGGY | officer_director | Chief Operations Officer | 2019-06-03 | 20.7278 | 21.71 | D |  | — |

Textos literales del emisor (todas sus filas L4):

- **P1** (`post_holding_footnote`, usado 1 vez/veces: `0000842517-19-000074:F1`):

  > Includes shares acquired through quarterly dividend reinvestment.

### AMBAC FINANCIAL GROUP INC (`0000874501`) — todas las filas

| Indicador | Valor |
|---|---|
| Filas L4 | 21 |
| Filings | 12 |
| Owners distintos | 6 |
| Fechas de transacción distintas | 8 |
| Filas por filing | 1.75 |
| shares mín / mediana / máx | 5 / 1500 / 4000 |
| Filas con shares < 100 | 2 |
| Filas con shares fraccionarias | 0 |
| Filas indirectas (I) | 0 |
| nature_of_ownership distintas | 0 |
| Precio mín / máx | 14.84 / 17.28 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 21 |

Filas (21 de 21):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000874501-19-000070 | 1 | Trick David | officer_director | Exec VP, CFO & Treasurer | 2019-05-13 | 3000 | 16.68 | D |  | — |
| 0000874501-19-000072 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.75 | D |  | — |
| 0000874501-19-000072 | 2 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.93 | D |  | — |
| 0000874501-19-000072 | 3 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 4000 | 16.72 | D |  | — |
| 0000874501-19-000072 | 4 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-13 | 1500 | 16.86 | D |  | — |
| 0000874501-19-000074 | 1 | Ksenak Stephen Michael | officer_director | Sr. MD & General Counsel | 2019-05-14 | 2267 | 17.28 | D |  | — |
| 0000874501-19-000074 | 2 | Ksenak Stephen Michael | officer_director | Sr. MD & General Counsel | 2019-05-14 | 733 | 17.27 | D |  | — |
| 0000874501-19-000088 | 3 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-17 | 1500 | 16.46 | D |  | — |
| 0000874501-19-000088 | 4 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-17 | 2000 | 16.50 | D |  | — |
| 0000874501-19-000090 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-23 | 2000 | 15.95 | D |  | — |
| 0000874501-19-000092 | 1 | Stein Jeffrey Scott | officer_director |  | 2019-05-29 | 3000 | 15.42 | D |  | — |
| 0000874501-19-000094 | 1 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 995 | 15.25 | D |  | — |
| 0000874501-19-000094 | 2 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 5 | 15.24 | D |  | — |
| 0000874501-19-000094 | 3 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 1000 | 15.10 | D |  | — |
| 0000874501-19-000095 | 1 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 995 | 15.25 | D |  | — |
| 0000874501-19-000095 | 2 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 5 | 15.24 | D |  | — |
| 0000874501-19-000095 | 3 | Eisman Robert Bryan | officer_director | Sr. MD & CAO | 2019-05-30 | 1000 | 15.18 | D |  | T1 |
| 0000874501-19-000098 | 1 | Trick David | officer_director | Exec VP, CFO & Treasurer | 2019-05-31 | 2000 | 15.16 | D |  | — |
| 0000874501-19-000100 | 1 | Smith R Sharon | officer_director | Senior Managing Director | 2019-05-31 | 1330 | 15.02 | D |  | — |
| 0000874501-19-000102 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-05-31 | 2000 | 14.99 | D |  | — |
| 0000874501-19-000106 | 1 | LeBlanc Claude | officer_director | Chief Executive Officer | 2019-06-06 | 1000 | 14.84 | D |  | — |

Textos literales del emisor (todas sus filas L4):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000874501-19-000095:F1`):

  > This Form 4A is being filed to correct an error in the purchase price listed in the original Form 4.

### CRAWFORD & CO (`0000025475`) — todas las filas

| Indicador | Valor |
|---|---|
| Filas L4 | 17 |
| Filings | 10 |
| Owners distintos | 3 |
| Fechas de transacción distintas | 11 |
| Filas por filing | 1.70 |
| shares mín / mediana / máx | 450 / 1000 / 5000 |
| Filas con shares < 100 | 0 |
| Filas con shares fraccionarias | 0 |
| Filas indirectas (I) | 1 |
| nature_of_ownership distintas | 1 |
| Precio mín / máx | 8.3 / 9.1997 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 16 |
| I | By GHS Defined Benefit Plan | 1 |

Filas (17 de 17):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000025475-19-000075 | 1 | Verma Rohit | officer_director | EVP-Chief Operating Officer | 2019-05-13 | 2775 | 9.00 | D |  | — |
| 0000025475-19-000077 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-30 | 1000 | 8.5855 | D |  | T1 |
| 0000025475-19-000077 | 2 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-31 | 1000 | 8.56 | D |  | — |
| 0000025475-19-000077 | 3 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-05-31 | 500 | 8.40 | D |  | — |
| 0000025475-19-000077 | 4 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-03 | 1000 | 8.30 | D |  | — |
| 0000025475-19-000079 | 1 | CRAWFORD JESSE C | ten_percent_and_insider |  | 2019-06-03 | 5000 | 8.4337 | D |  | T2 |
| 0000025475-19-000079 | 2 | CRAWFORD JESSE C | ten_percent_and_insider |  | 2019-06-03 | 5000 | 8.3738 | D |  | T3 |
| 0000025475-19-000081 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-04 | 562 | 8.65 | D |  | — |
| 0000025475-19-000083 | 1 | Verma Rohit | officer_director | EVP-Chief Operating Officer | 2019-06-04 | 978 | 8.65 | D |  | — |
| 0000025475-19-000081 | 2 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-05 | 1000 | 8.9424 | D |  | — |
| 0000025475-19-000085 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-06 | 1000 | 8.9898 | D |  | T4 |
| 0000025475-19-000087 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-07 | 1000 | 9.1997 | D |  | T5 |
| 0000025475-19-000089 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-11 | 639 | 8.80 | D |  | — |
| 0000025475-19-000089 | 2 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-11 | 450 | 8.90 | D |  | — |
| 0000025475-19-000089 | 3 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-11 | 450 | 8.8856 | I | By GHS Defined Benefit Plan | — |
| 0000025475-19-000091 | 1 | Agadi Harshavardhan V | officer_director | President & CEO | 2019-06-13 | 2299 | 8.8658 | D |  | T6 |
| 0000025475-19-000093 | 1 | CRAWFORD JESSE C | ten_percent_and_insider |  | 2019-06-14 | 5000 | 8.4464 | D |  | T7 |

Textos literales del emisor (todas sus filas L4):

- **T1** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000077:F1`):

  > $8.5855 is the weighted average price for a range of purchases between $8.57 and $8.59.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchases at each separate price.

- **T2** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000079:F1`):

  > $8.4337 is the weighted average price for a range of purchases between $8.3978 and $8.4382.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T3** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000079:F2`):

  > $8.3738 is the weighted average price for a range of purchases between $8.3451 and $8.375.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T4** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000085:F1`):

  > $8.9898 is the weighted average price for a range of purchases between $8.96 and $8.9899.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T5** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000087:F1`):

  > $9.1997 is the weighted average price for a range of purchases between $9.19 and $9.20.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T6** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000091:F1`):

  > $8.8658 is the weighted average price for a range of purchases between $8.83 and $8.90.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

- **T7** (`transaction_footnote`, usado 1 vez/veces: `0000025475-19-000093:F1`):

  > $8.4464 is the weighted average price for a range of purchases between $8.32 and $8.61.  The reporting person undertakes to provide upon request by the Securities and Exchange Commission staff, the issuer, or a security holder of the issuer, full information regarding the number of shares purchased at each separate price.

### PARK OHIO HOLDINGS CORP (`0000076282`) — muestra

| Indicador | Valor |
|---|---|
| Filas L4 | 44 |
| Filings | 3 |
| Owners distintos | 1 |
| Fechas de transacción distintas | 4 |
| Filas por filing | 14.67 |
| shares mín / mediana / máx | 100 / 274 / 2120 |
| Filas con shares < 100 | 0 |
| Filas con shares fraccionarias | 0 |
| Filas indirectas (I) | 0 |
| nature_of_ownership distintas | 0 |
| Precio mín / máx | 29.32 / 31.41 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 44 |

Filas (3 de 44):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000076282-19-000073 | 1 | CRAWFORD EDWARD F | ten_percent_and_insider | President | 2019-06-07 | 112 | 29.32 | D |  | — |
| 0000076282-19-000075 | 3 | CRAWFORD EDWARD F | ten_percent_and_insider | President | 2019-06-10 | 900 | 30.75 | D |  | — |
| 0000076282-19-000079 | 9 | CRAWFORD EDWARD F | ten_percent_and_insider | President | 2019-06-12 | 1052 | 31.41 | D |  | — |

Textos literales del emisor (todas sus filas L4):

_(sin textos nuevos para este emisor)_

### ALLEGHANY CORP /DE (`0000775368`) — muestra

| Indicador | Valor |
|---|---|
| Filas L4 | 29 |
| Filings | 1 |
| Owners distintos | 1 |
| Fechas de transacción distintas | 1 |
| Filas por filing | 29.00 |
| shares mín / mediana / máx | 1 / 48 / 100 |
| Filas con shares < 100 | 23 |
| Filas con shares fraccionarias | 0 |
| Filas indirectas (I) | 0 |
| nature_of_ownership distintas | 0 |
| Precio mín / máx | 665.82 / 672.34 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 29 |

Filas (3 de 29):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000775368-19-000045 | 1 | Tyler Lauren M | officer_director |  | 2019-05-10 | 9 | 665.82 | D |  | — |
| 0000775368-19-000045 | 15 | Tyler Lauren M | officer_director |  | 2019-05-10 | 1 | 667.61 | D |  | — |
| 0000775368-19-000045 | 29 | Tyler Lauren M | officer_director |  | 2019-05-10 | 82 | 672.34 | D |  | — |

Textos literales del emisor (todas sus filas L4):

_(sin textos nuevos para este emisor)_

### CARROLS RESTAURANT GROUP, INC. (`0000809248`) — muestra

| Indicador | Valor |
|---|---|
| Filas L4 | 29 |
| Filings | 2 |
| Owners distintos | 2 |
| Fechas de transacción distintas | 1 |
| Filas por filing | 14.50 |
| shares mín / mediana / máx | 100 / 505 / 5258 |
| Filas con shares < 100 | 0 |
| Filas con shares fraccionarias | 0 |
| Filas indirectas (I) | 0 |
| nature_of_ownership distintas | 0 |
| Precio mín / máx | 8.44 / 8.59 |

Distribución `direct_or_indirect` por `nature_of_ownership`:

| D/I | nature_of_ownership | Filas |
|---|---|---|
| D | ∅ | 29 |

Filas (3 de 29):

| Accession | Línea | owner_name | owner_role_bucket | officer_title | transaction_date | shares | price_per_share | D/I | nature_of_ownership | Textos |
|---|---|---|---|---|---|---|---|---|---|---|
| 0000809248-19-000049 | 1 | Sloane Alexander R | ten_percent_and_insider |  | 2019-05-20 | 5258 | 8.59 | D |  | — |
| 0000809248-19-000050 | 8 | Perelman Matthew Terker | ten_percent_and_insider |  | 2019-05-20 | 200 | 8.485 | D |  | — |
| 0000809248-19-000050 | 22 | Perelman Matthew Terker | ten_percent_and_insider |  | 2019-05-20 | 400 | 8.57 | D |  | — |

Textos literales del emisor (todas sus filas L4):

_(sin textos nuevos para este emisor)_


---
Guard de red: sockets bloqueados durante toda la ejecución; intentos de conexión = **0**.
