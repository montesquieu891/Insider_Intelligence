# Fase 3 (T3) — Auditoría final de precios y validación anti *ticker reuse* (universo completo)

**Ejecución:** 2026-12-01, 100 % offline (socket guard activo: **0 intentos de red**, 0 requests a SEC o Yahoo).

**Lo que NO se hizo:** no se calcularon retornos, alfas, event studies ni CTPR, y no se usaron eventos del holdout 2023–2026.

**Insumos:**
- `data/raw/prices/` (backfill `--scope all_l5`)
- `data/processed/market/issuer_security_master.parquet`
- Lakehouse in-sample `2019q1–2019q4` y `2022q1–2022q4`
- Reglas vigentes: protocolo `docs/03_preregistered_protocol.md` + **Enmienda 03a** (commit `87e058b`, SHA-256 `8da8dce6…`)

**Verificación de 03a (ya aplicada; no se duplicó trabajo):**
- **`edgar_master.py`:**
  - `last_n54a_date` y `last_n54c_date` separados, `bdc_election_withdrawn`. El N-54C no extiende el régimen activo (`FUND_BDC_ACTIVE_FORMS`).
  - `annual_report_forms` y `last_10k_before_2019`.
  - `MAJOR_US_EXCHANGE_NAMES = ("NYSE", "Nasdaq", "NYSE American", "Cboe BZX", "ARCA")`: excluye TXSE, OTC y la etiqueta genérica CBOE.
- **`validate_prices.py`:** guard post-deslistado (+30 días), cobertura mínima 0,50, `is_common_equity_title` y `off_market_price_flag` (±15 %).
- **Protocolo:** la sección `## Enmienda 03a (Pre-T4, sin observar retornos)` está presente. `CLAUDE.md` conserva el hash original (`826ece4e…`, `t2-prereg-baseline`) y el de 03a.
- **Tests:** `test_n54c_closes_bdc_regime…`, `test_annual_report_forms…`, `test_major_exchange_set_is_fixed`, `test_is_common_equity_title`, `test_post_delisting_activity…`, `test_reuse_guard_end_to_end`, `test_low_coverage…`, `test_non_common_rows…` (todos en `tests/test_market_t3b.py`).
- `edgar_master.py` no cambió desde el último `--reparse-cached`, así que no hizo falta re-parsear.

---

## 1. Estado del backfill `all_l5`

| Métrica | Valor |
|---|---|
| Emisores del universo L5 | 3.458 |
| Archivos `_status/*.json` | 3.458 (**0 faltantes**, 0 sobrantes) |
| `ok` | **2.381** (con su Parquet en `data/raw/prices/`) |
| `empty` | **1.077** (28 sin ningún ticker candidato) |
| `error` | **0**: el único error transitorio (Entrada Therapeutics, `TRDA`, `curl (16)` HTTP/2) se resolvió con `--retry-errors` y hoy es `ok` |
| Filas diarias en caché | **2.746.503** (2018-06-01 → 2023-06-30) |
| Emisores con historial de splits no vacío (`splits_all`) | 1.406 |

**No hace falta ningún `--retry-errors` adicional.**

## 2. `validation_status` por universo

**Columna "cluster primario"** = emisores con al menos 1 episodio que cumple todos estos filtros previos a cualquier precio:
- filas L5 con `is_common_equity_title = True` y `0 ≤ filing_lag_days ≤ 15`;
- episodios greedy de 7 días con ≥ 3 unidades económicas;
- Materialidad A: ≥ 3 unidades con ≥ US$ 10.000 cada una;
- sin `all_buyers_identical_price`.

Resultado: **744 episodios en 567 emisores**. Sin el filtro de acción común salen 750 episodios, que son exactamente los de la §8.3 del protocolo. El filtro de 03a.1 saca 6 episodios.

Es la aproximación pre-T4: todavía no aplica la construcción *point-in-time*, la deduplicación cross-filing/4-A, el refractario ni el universo §3.

| `validation_status` | Universo L5 | Cluster L5 ≥ 3 | **Cluster primario** |
|---|---|---|---|
| `verified_match` | 2.170 (62,8 %) | 524 (62,5 %) | **379 (66,8 %)** |
| `split_or_minor_mismatch` | 54 (1,6 %) | 20 (2,4 %) | 3 (0,5 %) |
| `ticker_reuse_suspected` | 131 (3,8 %) | 30 (3,6 %) | 16 (2,8 %) |
| `missing_dates_partial` | 26 (0,8 %) | 7 (0,8 %) | 3 (0,5 %) |
| `no_price_data_delisted` | 965 (27,9 %) | 243 (29,0 %) | 160 (28,2 %) |
| `no_price_data_other` | 112 (3,2 %) | 14 (1,7 %) | 6 (1,1 %) |
| **Total emisores** | **3.458** | **838** | **567** |

## 3. Sesgo de supervivencia real sobre los clusters primarios

| Grupo | Episodios (744) | Emisores (567) |
|---|---|---|
| `verified_match` | **497 (66,8 %)** | **379 (66,8 %)** |
| Sin precio utilizable: `no_price_data_delisted` + `no_price_data_other` + `ticker_reuse_suspected` + `missing_dates_partial` | **244 (32,8 %)** = 199 + 13 + 27 + 5 | **185 (32,6 %)** = 160 + 6 + 16 + 3 |
| `split_or_minor_mismatch` | 3 (0,4 %) | 3 (0,5 %) |

**Admisión según 03a.3:**
- Son admisibles los episodios de emisores `verified_match`, más los de `missing_dates_partial` o `split_or_minor_mismatch` cuyas filas comunes emparejan **todas** con el mercado dentro del rango nominal ±10 %.
- Resultado: **500 episodios en 382 emisores (67,2 %)**. A los 497 verificados se suman 3 admitidos a nivel evento: Gossamer Bio y Phathom (`split_or_minor_mismatch`) y el episodio de 2022 de Expand Energy (`missing_dates_partial`).
- **Uno de cada tres clusters primarios no tiene precio ejecutable con la Opción A (USD 0).** El grueso (199 episodios, 26,7 %) son emisores deslistados que Yahoo no conserva. Esos episodios sólo pueden entrar al reporte de atrición y a las cotas de Shumway del §6.2 del protocolo.
- Si el sesgo de supervivencia resulta material para H1, la decisión P0 (fuentes de USD 0) debería revisarse antes de T4.

## 4. Impacto de la Enmienda 03a

| Regla | Efecto |
|---|---|
| 03a.1 `is_common_equity_title = False` | **442** de 34.642 filas L5 del lakehouse (1,3 %). De ellas, **244** pertenecen a emisores con precios descargados (48 emisores) y quedan fuera de las estadísticas de validación. En el embudo primario: 32.626 de 33.050 filas L5 con lag 0–15 son comunes; **−6 episodios primarios** (750 → 744) |
| 03a.2 `off_market_price_flag = True` | **1.237** de 25.056 compras comunes emparejadas (4,9 %), en 216 emisores. Dentro de los clusters primarios verificados: **15 filas en 11 episodios**. En T4 hay que recalcular unidades y materialidad sin esas filas |
| 03a.3 `post_delisting_activity_flag = True` | **61** emisores en todo el universo (12 con cluster ≥ 3, **7 con cluster primario**). **29 de los 61 son falsos positivos**: los precios coinciden porque la empresa siguió cotizando en OTC o se reorganizó con otro CIK (ver `docs/t3b_prices_smoke.md` §6.1). Entre los primarios hay 1 (LMP Automotive). La corrección (Enmienda 03b) está pendiente de decisión |
| 03a.3 cobertura ≥ 0,50 | 26 emisores en `missing_dates_partial` en el universo (3 con cluster primario: California Resources, Expand Energy, Gulfport). Las tres son reestructuraciones con acción nueva |

## 5. Lista de revisión manual: emisores con cluster primario en estados no verificados (22)

Columnas:
- **Ejemplo:** primera compra emparejada del episodio, como precio Form 4 vs. nominal reconstruido (bajo–alto / cierre).
- **Factor:** `cum_split_after`.
- **Adm.:** admisible según 03a.3.

### 5.1 `ticker_reuse_suspected` (16)

| Emisor (CIK) | Ticker | Episodios primarios | Ejemplo Form 4 vs. nominal | Factor | Razón | Lectura |
|---|---|---|---|---|---|---|
| Barnes Group (`0000009984`) | B | 2022-11-01→11-07 (4u, US$ 2,8 M) | 2022-11-01: 35,81 vs. 15,10–15,50 / 15,14 | 1 | error mediano 151,6 %, 0 % en rango | reuse real: Barnes fue adquirida y el símbolo `B` pasó a otra compañía |
| Biohaven Pharmaceutical (`0001689813`) | BHVN | 2019-06-26→06-27 (4u, US$ 0,8 M) | sin fecha emparejada (serie de Yahoo desde 2022-09-23) | — | post-deslistado (terminal 2022-10-04) | reuse real: el spin-off Biohaven Ltd. (otro CIK) tomó `BHVN` |
| Brightline Interactive (`0001854445`) | BTLN | 2022-03-02→03-08 (5u, US$ 95 k) | 2022-03-07: 5,16 vs. 0,64–0,75 / 0,645 | 0,125 | error 699 % (= 8×) | **dato de Yahoo inconsistente**: el error es exactamente el reverse split 1:8 → la serie no parece ajustada por ese split. Revisar |
| Castellum (`0001877939`) | CTM | 2022-11-25→12-01 y 12-02→12-06 | 2022-11-28: **10.499** vs. 0,64–0,75 | 1 | error 551.481 % | **error del Form 4** (precio cargado ~10⁴× el de mercado). El "volumen" de US$ 2.400 M es espurio: descartar el cluster por dato del filing, no por reuse |
| Cornerstone Building Brands (`0000883902`) | CNR | 2019-05-30→06-04; 2019-08-08→08-12 | 2019-05-31: 4,45 vs. 25,60–26,30 / 26,22 | 1 | error 81,0 % | reuse real: el emisor salió de bolsa en 2022 y `CNR` es hoy de otra compañía |
| Dime Community Bancshares (`0001005409`) | DCOM | 2019-10-29→10-31 (4u) | 18,85 vs. 32,21–32,63 / 32,54 | 1 | post-deslistado (2021-01-29) + error 41,3 % | reuse real: el adquirente legal (Bridge Bancorp) tomó `DCOM` |
| DOC DR Holdco / Physicians Realty (`0001574540`) | DOC | 2019-11-08→11-11 (3u) | 18,19 vs. 33,41–33,87 / 33,41 | 1 | error 46,3 % | reuse real: la fusión de 2024 llevó `DOC` a Healthpeak |
| Horizon Global (`0001637655`) | HZN | 6 episodios 2019–2022 | 2019-08-22: 3,99 vs. 77,29–78,17 / 77,76 | 1 | post-deslistado (2023-02-08) + error 95,0 % | reuse real: la serie de `HZN` en Yahoo pertenece a otra compañía |
| LMP Automotive (`0001731727`) | LMPX | 2019-12-05→12-11 (4u, US$ 11,3 M) | 2019-12-05: 5,12 vs. 4,90–5,43 / 5,36 | 1 | **sólo** post-deslistado (2022-08-22); error 5,8 %, 100 % en rango | **falso positivo** de 03a.3: siguió cotizando en OTC tras el deslistado. Se corregiría con 03b |
| Matinas BioPharma (`0001582554`) | MTNB | 2019-05-16 (3u) | 0,9646 vs. 0,061–0,065 / 0,062 | 0,00133 | error 1.422 % | **dato de Yahoo inconsistente**: el factor de splits (1:750) no es coherente con la serie. Revisar |
| New Fortress Energy (`0001749723`) | NFE | 2019-03-28→04-01 (US$ 13,8 M); 2019-05-17→05-23 | 2019-03-29: 11,29 vs. 0,19–0,24 / 0,234 | 0,02 | error 4.870 % | **dato de Yahoo inconsistente**: un reverse split 1:50 que la serie no refleja. Revisar |
| RPT Realty (`0000842183`) | RPT | 2019-03-12 (3u) | 11,81 vs. 13,57–13,71 / 13,59 | 1/6 | post-deslistado (2024-01-02; split de 2025 de otra compañía) | reuse real (precios parecidos por azar) |
| Star Operating Companies (`0000707388`) | STRR | 2019-03-15 (6u); 2019-05-15→05-20 (3u) | 2019-03-15: 0,76 vs. 1,53–1,55 / 1,53 | 0,1 | error 96,9 % (≈ 2×) | OTC ilíquido y split 1:10: revisar el factor de splits |
| Tenneco (`0001024725`) | TEN | 2019-08-07→08-09 (3u) | 9,26 vs. 2,73–2,89 / 2,88 | 0,2 | post-deslistado (2022-11-17) + error 227,8 % | reuse real: Tenneco fue adquirida en 2022 y `TEN` es hoy de otra compañía |
| WW International (`0000105319`) | WTW | 2022-11-10 (3u) | 4,23 vs. 228,77–232,49 / 232,12 | 1 | error 98,2 % | reuse real: el ticker del Form 4 (`WTW`, el anterior a 2018) hoy es Willis Towers Watson |
| Watford Holdings (`0001601669`) | WTRE | 3 episodios 2019 | 2019-05-08: 24,98 vs. 31,04–31,17 / 31,04 | 1 | post-deslistado (2021-07-01) + error 19,8 % | reuse probable: hay cotizaciones posteriores a la absorción |

### 5.2 `split_or_minor_mismatch` (3)

| Emisor (CIK) | Ticker | Episodio primario | Ejemplo | Factor | Razón | Adm. |
|---|---|---|---|---|---|---|
| Gossamer Bio (`0001728117`) | GOSS | 2019-09-26→09-27 (4u) | 16,65 vs. 16,04–17,47 / 17,19 | 1/80 | emisor: error 13,5 %, 67 % en rango (compras de la IPO de feb-2019) | **sí**: todas las filas del episodio están en rango |
| Hub Group (`0000940942`) | HUBG | 2022-08-09→08-11 (3u, US$ 19,9 M) | 85,60 vs. 83,55–86,33 / 85,08 | 2 | emisor: error 30,9 %, 12 % en rango | no. Revisar: la fila del ejemplo coincide tras el split 2:1 de 2024, pero otras no (¿otra clase de acción?) |
| Phathom Pharmaceuticals (`0001783183`) | PHAT | 2022-05-12→05-16 (3u) | 7,41 vs. 6,94–8,51 / 7,99 | 1 | emisor: error 17,1 %, 50 % en rango | **sí** |

### 5.3 `missing_dates_partial` (3)

| Emisor (CIK) | Ticker | Episodios primarios | Razón | Adm. |
|---|---|---|---|---|
| California Resources (`0001609253`) | CRC | 2019-05-28→05-29 (4u); 2019-08-08→08-09 (8u) | cobertura 7 %: la serie arranca tras la reestructuración de 2020 y las compras de 2019 son de la acción anterior | no |
| Expand Energy / ex-Chesapeake (`0000895126`) | EXE | 2019-05-24→05-28 (3u); 2022-06-23→06-27 (3u) | cobertura 46 % (la acción de 2019 es previa a la quiebra de 2020). Ejemplo 2022-06-27: 85,70 vs. 82,66–86,32 / 85,20 | episodio 2019: no; **episodio 2022: sí** |
| Gulfport Energy (`0000874499`) | GPOR | 2019-08-30 (3u) | sin fechas emparejadas: la serie empieza el 2021-05-18, tras la quiebra | no |

### 5.4 Resumen de la revisión manual

| Lectura | Emisores |
|---|---|
| *Ticker reuse* real o muy probable | 10: Barnes, Biohaven, Cornerstone, DCOM, DOC, Horizon Global, RPT, Tenneco, WW, Watford |
| Dato inconsistente de Yahoo (splits) | 4: Brightline, Matinas, New Fortress, Star Operating |
| Error de carga del Form 4 | 1: Castellum |
| Falso positivo del guard 03a.3 | 1: LMP Automotive |
| Precio del episodio verificable a nivel evento | 3: Gossamer, Phathom, Expand Energy 2022 |
| Revisar clase de acción | 1: Hub Group |
| Acción reemplazada por reestructuración | 2: CRC, Gulfport (y Expand Energy 2019) |

Ningún caso de revisión cambia una regla por sí solo. Cualquier ajuste (03b: guard post-deslistado condicionado a que los precios no coincidan; tratamiento de errores de carga del Form 4) se registra como enmienda antes de T4.

---

## 6. Validación

- `pytest`: 451 passed.
- `ruff check`: limpio.
- Socket guard en auditoría, validación y conteos: 0 intentos.
