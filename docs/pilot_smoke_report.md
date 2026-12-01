# Piloto — Auditoría descriptiva del embudo de compras P y clusters

Generado por `python -m insider_intel.lakehouse.audit_pilot` el 2026-12-01 01:52:59 Hora estándar de Argentina sobre `data\processed\lakehouse`. Trimestres: 2019q2. **Cero datos de precios o retornos**: sólo conteos estructurales sobre las tablas Parquet (fuente de verdad: `.txt` SGML+XML).

## 0. Corridas de ingesta

| Trimestre | Limit | Filings con P en índice DERA | Seleccionados | Outcomes | Network | Cache hits | Duración (s) | Eventos (severidad) |
|---|---|---|---|---|---|---|---|---|
| 2019q2 | 250 | 5,087 | 250 | {"ok": 250} | 0 | 250 | 0.40 | {"warning": 13, "info": 1} |

> **Muestra parcial (`--limit`)**: se procesaron sólo los primeros N `ACCESSION_NUMBER` en orden lexicográfico, lo que sobre-representa a algunos filer agents. Las cifras de este reporte NO son representativas del trimestre.


## 1. Embudo de atrición de compras P

| Nivel | Filas P | % de L0 | Atrición vs nivel previo | Filings | Emisores |
|---|---|---|---|---|---|
| Nivel 0 — filas P no-derivadas crudas | 421 | 100.0% | — | 250 | 79 |
| Nivel 1 — higiene básica | 413 | 98.1% | 1.9% | 248 | 77 |
| Nivel 2 — sin BDC / fondos | 405 | 96.2% | 1.9% | 240 | 72 |
| Nivel 3 — sólo roles corporativos | 400 | 95.0% | 1.2% | 235 | 69 |
| Nivel 4 — compras discrecionales limpias | 351 | 83.4% | 12.2% | 204 | 65 |
| Nivel 5 — discrecionales de acciones enteras | 290 | 68.9% | 17.4% | 159 | 61 |

Motivos (no excluyentes) dentro de cada paso:

| Paso | Motivo | Filas P |
|---|---|---|
| L0→L1 | is_acquisition ≠ True | 0 |
| L0→L1 | precio nulo / ≤ 0 | 0 |
| L0→L1 | acciones nulas / ≤ 0 | 0 |
| L0→L1 | filing > 365 días tarde (o fecha faltante) | 8 |
| L1→L2 | BDC / investment company (811-/814-) | 8 |
| L2→L3 | filing_role_bucket = ten_percent_only | 3 |
| L2→L3 | filing_role_bucket = other_only | 2 |
| L3→L4 | tx_fn_mentions_10b5_1 | 37 |
| L3→L4 | filing_aff_10b5_one = true | 0 |
| L3→L4 | fn_mentions_automated_plan | 12 |
| L3→L4 | fn_mentions_no_discretion | 0 |
| L3→L4 | fn_mentions_private_placement_or_offering | 0 |
| L3→L4 | fn_mentions_units_or_nav | 0 |
| L4→L5 | is_fractional_shares = True | 61 |

Diagnóstico de alcance de footnotes: 0 filas P de Nivel 4 (0 filings) tienen una mención a 10b5-1 **sólo** en footnotes de tenencia posterior (`post_holding_footnote_texts`), que por regla no alimentan `tx_fn_mentions_10b5_1`. Son candidatos a falso negativo del filtro 10b5-1.

## 2. Clusters (ventana w = 7 días calendario sobre `transaction_date`)

| Escenario | Filas P | Filings | Episodios | Clusters ≥2 | Emisores ≥2 | Clusters ≥3 | Emisores ≥3 |
|---|---|---|---|---|---|---|---|
| Ingenuo (owner_cik distintos, sin deduplicar joint filings) — L0 | 421 | 250 | 148 | 42 | 29 | 19 | 15 |
| Económico (componentes de owners) — L0 | 421 | 250 | 148 | 38 | 26 | 15 | 12 |
| Económico — L3 | 400 | 235 | 133 | 38 | 26 | 15 | 12 |
| Económico — L4 | 351 | 204 | 115 | 34 | 24 | 11 | 10 |
| Económico — L5 | 290 | 159 | 99 | 23 | 20 | 9 | 8 |

**Efecto de excluir acciones fraccionarias (L4 → L5):** filas 351 → 290 (-61), filings 204 → 159 (-45), clusters ≥2 34 → 23 (-11), clusters ≥3 11 → 9 (-2).

### 2.1 Diagnósticos de clusters L5 (para el pre-registro)

Valores = `shares * price_per_share` tal como figuran en cada Form 4 (precio de la propia transacción declarada; **no** se usa ningún dato de mercado). Comprador = unidad económica (componente de owners).

| Clusters L5 | N | all_buyers_identical_price | % | Con algún Form 4/A | % |
|---|---|---|---|---|---|
| ≥2 unidades | 23 | 1 | 4.3% | 1 | 4.3% |
| ≥3 unidades | 9 | 1 | 11.1% | 1 | 11.1% |

Episodios L5 de cualquier tamaño (99) que contienen algún Form 4/A: **2**. Es el alcance de la futura resolución bitemporal de enmiendas (hoy el original y la enmienda cuentan ambos).

| Distribución | N | p10 | p25 | Mediana | p75 | p90 |
|---|---|---|---|---|---|---|
| Volumen total del cluster (≥2) | 23 | $30,348 | $49,658 | $131,579 | $408,527 | $884,727 |
| Volumen por comprador (≥2) | 66 | $7,519 | $14,006 | $41,197 | $99,673 | $267,096 |
| Volumen total del cluster (≥3) | 9 | $115,291 | $135,946 | $386,453 | $432,899 | $707,946 |
| Volumen por comprador (≥3) | 38 | $7,310 | $10,550 | $48,814 | $109,051 | $260,102 |

Clusters L5 ≥3 con precio idéntico entre todos los compradores:

| Emisor | Nombre | Inicio | Fin | Unidades | Volumen total |
|---|---|---|---|---|---|
| 0000713671 | DNB FINANCIAL CORP /PA/ | 2019-04-01 | 2019-04-01 | 7 | $50,137 |


Episodios L0 donde el conteo ingenuo más infla al económico:

| Emisor | Nombre | Inicio | Fin | Filings | Compradores ingenuos | Unidades económicas |
|---|---|---|---|---|---|---|
| 0000703604 | LAWSON PRODUCTS INC/NEW/DE/ | 2019-04-17 | 2019-04-17 | 1 | 9 | 1 |
| 0001642122 | Associated Capital Group, Inc. | 2019-06-18 | 2019-06-24 | 3 | 3 | 1 |
| 0001642122 | Associated Capital Group, Inc. | 2019-06-27 | 2019-06-27 | 1 | 3 | 1 |
| 0001662774 | Cortexyme, Inc. | 2019-05-13 | 2019-05-13 | 1 | 3 | 1 |

## 3. Reloj de observabilidad (τ = 0)

| Nivel | Filings | Pre-mercado < 09:30 ET | Intraday 09:30-16:00 ET | Post-cierre ≥ 16:00 ET | Sin ACCEPTANCE-DATETIME |
|---|---|---|---|---|---|
| L0 | 250 | 8.8% | 47.6% | 43.6% | 0 |
| L4 | 204 | 7.8% | 52.0% | 40.2% | 0 |

Distribución de `filing_lag_days` (días calendario: fecha ET de aceptación menos `transaction_date`) y conteos de *staleness*:

| Nivel | N | Mediana | p75 | p90 | p99 | Máx | < 0 días | > 15 días | % > 15 | > 30 días | % > 30 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L0 | 421 | 1.00 | 2.00 | 4.00 | 1,180.60 | 1,316 | 0 | 12 | 2.9% | 12 | 2.9% |
| L4 | 351 | 1.00 | 2.00 | 4.00 | 21.00 | 270 | 0 | 4 | 1.1% | 4 | 1.1% |

`filing_lag_weekdays` (días hábiles lunes-viernes en (transaction_date, fecha ET de aceptación]) contra el plazo de **2 días hábiles** de Section 16(a). **No descuenta todavía feriados federales de EE. UU.**: un filing posterior a un feriado puede figurar 1 día hábil más tarde de lo que legalmente es.

| Nivel | N | Mediana | p90 | Máx | ≤ 2 hábiles (en término) | % en término | > 2 hábiles (tardío) | % tardío | En término pero > 2 días calendario (fin de semana) |
|---|---|---|---|---|---|---|---|---|---|
| L0 | 421 | 1.00 | 2.00 | 940 | 387 | 91.9% | 34 | 8.1% | 70 |
| L4 | 351 | 1.00 | 2.00 | 192 | 330 | 94.0% | 21 | 6.0% | 61 |

## 4. Top 10 emisores por filas P: Nivel 0 vs Nivel 4

**Nivel 0 — filas P no-derivadas crudas** (total 421 filas)

| ISSUERCIK | Emisor | Filas P | % del nivel | Filings |
|---|---|---|---|---|
| 0000076282 | PARK OHIO HOLDINGS CORP | 44 | 10.5% | 3 |
| 0000108985 | YORK WATER CO | 33 | 7.8% | 22 |
| 0000007039 | TRECORA RESOURCES | 32 | 7.6% | 14 |
| 0000775368 | ALLEGHANY CORP /DE | 29 | 6.9% | 1 |
| 0000809248 | CARROLS RESTAURANT GROUP, INC. | 29 | 6.9% | 2 |
| 0000874501 | AMBAC FINANCIAL GROUP INC | 21 | 5.0% | 12 |
| 0000842517 | ISABELLA BANK Corp | 18 | 4.3% | 13 |
| 0000025475 | CRAWFORD & CO | 17 | 4.0% | 10 |
| 0000097216 | TEREX CORP | 11 | 2.6% | 10 |
| 0000075208 | OVERSEAS SHIPHOLDING GROUP INC | 9 | 2.1% | 5 |

**Nivel 4 — compras discrecionales limpias** (total 351 filas)

| ISSUERCIK | Emisor | Filas P | % del nivel | Filings |
|---|---|---|---|---|
| 0000076282 | PARK OHIO HOLDINGS CORP | 44 | 12.5% | 3 |
| 0000108985 | YORK WATER CO | 33 | 9.4% | 22 |
| 0000775368 | ALLEGHANY CORP /DE | 29 | 8.3% | 1 |
| 0000809248 | CARROLS RESTAURANT GROUP, INC. | 29 | 8.3% | 2 |
| 0000874501 | AMBAC FINANCIAL GROUP INC | 21 | 6.0% | 12 |
| 0000842517 | ISABELLA BANK Corp | 18 | 5.1% | 13 |
| 0000025475 | CRAWFORD & CO | 17 | 4.8% | 10 |
| 0000075208 | OVERSEAS SHIPHOLDING GROUP INC | 9 | 2.6% | 5 |
| 0000028823 | DIEBOLD NIXDORF, Inc | 8 | 2.3% | 6 |
| 0000813298 | DESTINATION XL GROUP, INC. | 8 | 2.3% | 7 |

## 5. Resumen de `quality_events`

| Fuente | Severidad | Código | Eventos | Filings |
|---|---|---|---|---|
| parser | info | transaction_form_type_mismatch | 1 | 1 |
| parser | warning | late_filing_gt_365d | 13 | 2 |
