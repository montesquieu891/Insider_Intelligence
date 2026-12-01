# T4a — Motor de eventos *point-in-time*, universo *ex-ante* y auditoría de deslistados

**Ejecución:** 2026-12-01, 100 % offline (socket guard: **0 intentos de red**; 0 requests a SEC o Yahoo).

**Lo que NO se hizo:** no se calcularon retornos futuros, retornos anormales, CARs ni CTPR, y no se usó ningún evento del holdout 2023–2026. Los precios de `data/raw/prices/` sólo se leyeron para la ventana de 60 sesiones **estrictamente anterior** a `entry_date`.

**Comando:** `python -m insider_intel.quant.events --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4` (22 s).

**Código:** `src/insider_intel/quant/` con `bitemporal.py`, `events.py`, `universe.py` y `delisting_audit.py`.

**Salidas** (en `data/processed/quant/`):
- `events_primary.parquet`
- `events_sensitivities.parquet`
- `events_individual_control.parquet`
- `events_delisting_audit.parquet`
- `events_run.json` (embudo y conteos)

---

## 1. Enmienda 03b y tag `t3-market-baseline`

| Ítem | Valor |
|---|---|
| Tag anotado | `t3-market-baseline`: objeto `3e2c639565bc87fa3b2fad99de3be444d0d8f5c0` → commit `b20da3592435cf4ef7c091d79a9843506f4ee89d` |
| Hash del protocolo con 03a + 03b | `15ed14565b6a58b475873a44a64b999c4f333612a534ccc5dcfc50949c24eb8e` (hashes anteriores conservados en `CLAUDE.md`) |
| Efecto de 03b sobre los 3.458 emisores | 25 pasan de `ticker_reuse_suspected` a `verified_match`. `ticker_reuse_suspected` baja de 131 a 106; `verified_match` sube de 2.170 a 2.195 |
| Controles | **LMPX → `verified_match`** (flag post-deslistado informativo). **Siguen bloqueados:** RPT, BHVN (Biohaven Pharmaceutical), DCOM (Dime Community), CTM (Castellum) como `ticker_reuse_suspected`; CRC y GPOR como `missing_dates_partial` |

## 2. Resolución bitemporal de Form 4/A

| Métrica | Valor |
|---|---|
| Form 4/A con compras P en el lakehouse | 778 |
| Pares `(original, 4/A)` reconciliados | **469**: 454 por `date_of_original_submission = filed_as_of_date`, 15 por filas `(transaction_date, shares)` |
| 4/A sin original en la ventana | **309**: 198 con el original fuera de los trimestres ingeridos (fines de 2018 o 2021, otros meses de 2020–2021); 111 con fecha dentro de la ventana pero sin filing original con compras P del mismo owner |
| Filas originales reemplazadas (`superseded_at`) | 839 |

Ejemplo verificado, Ambac: `0000874501-19-000094` (Form 4, 2019-05-30, tres filas a 15,25 / 15,24 / 15,10) es reemplazado por `0000874501-19-000095` (4/A del 2019-05-31, que corrige 15,10 → 15,18) recién desde la aceptación del 4/A.

## 3. Embudo de eventos `primary_cluster`

| Paso | Episodios / eventos | Δ |
|---|---|---|
| Pre-T4: episodios greedy de 7 días (L5, acción común, lag 0–15, Materialidad A, sin precio idéntico) | **744** (reproduce `docs/t3b_prices_full_audit.md`) | — |
| (a) + resolución bitemporal de 4/A (estado final, sin doble conteo original + enmienda) | 743 | −1 |
| (b) + deduplicación cross-filing de vehículo compartido (`D/I = 'I'` con igual fecha, acciones y precio) | 726 | −17 |
| (c) + exclusión de filas `off_market_price_flag` (03b.2; 1.162 filas fuera) | 697 | −29 |
| (d) **disparo *point-in-time*** (τ = aceptación que completa el umbral) + refractario de 30 sesiones | **694 eventos** (559 emisores) | −3 |
| (e) + precio admisible (03a.3 + 03b: `verified_match`, o validación a nivel evento) | **482** (386 emisores) | −212 |
| (f) + universo *ex-ante* (entidad, ≥ 60 sesiones, precio ≥ US$ 2, ADDV ≥ US$ 500 k) | **361 eventos invertibles** (298 emisores) | −121 |

**Cómo leer el embudo:**
- (a)–(c) se cuentan con la misma regla greedy estática del pre-T4, para aislar el efecto de cada paso.
- (d) es el motor *point-in-time* propiamente dicho: ventanas deslizantes ancladas en cada arribo de filing, en lugar de la partición greedy.

**Filas:** 73.405 filas P → 34.642 L5 → 34.198 de acción común → 32.695 con lag 0–15 → 31.533 tras excluir las fuera de mercado.
- Las 32.695 incluyen 69 filas de 4/A que heredan la frescura de la fila original que reemplazan.

**Detalle de (f) sobre los 482 admisibles:**

| Paso secuencial | Quedan | Δ |
|---|---|---|
| Entidad no FPI | 481 | −1 |
| No BDC/fondo/SPAC a la fecha | 478 | −3 |
| ≥ 60 sesiones previas | 451 | −27 |
| Precio ≥ US$ 2 | 398 | −53 |
| ADDV ≥ US$ 500 k | 361 | −37 |

Fallas no excluyentes: 1 FPI, 3 BDC/SPAC, 27 por historia, 57 por precio < US$ 2, 136 por precio < US$ 5 (sensibilidad) y 72 por ADDV.

**Precio admisible por estado del emisor:** 479 eventos de emisores `verified_match`, más 3 admitidos a nivel evento (2 de `split_or_minor_mismatch` y 1 de `missing_dates_partial`).

## 4. Eventos primarios invertibles (361)

| Corte | Eventos |
|---|---|
| **2019** | 152 (de 326 eventos primarios del año) |
| **2022** | 209 (de 368) |
| Con ≥ 1 C-level (CEO/CFO/COO/Chief/President) | **278** |
| Sólo directores (sin officers) | **63** |
| Officers sin C-level | 20 |
| Precio ≥ US$ 5 (sensibilidad del universo) | 304 |
| Entrada en la apertura del mismo día (aceptación < 09:00 ET) | 35 |
| Mediana del volumen declarado del cluster | US$ 385.490 |
| Mediana de ADDV 60 días | US$ 7,87 M |

**Sensibilidades pre-registradas** (misma corrida, cada una con su propio refractario):

| Escenario | Eventos | Invertibles |
|---|---|---|
| `sens_mat_b` (≥ 3 unidades, total ≥ US$ 50 k) | 807 | 390 |
| `sens_with_identical` (permite precio idéntico) | 773 | 379 |
| `sens_2plus` (≥ 2 unidades ≥ US$ 10 k) | 1.707 | 834 |

**Pool `individual_control` para H2 ($M_1$ vs. $M_2$):**
- **6.116 eventos** (3.016 emisores); **3.020 invertibles** (1.251 en 2019 y 1.769 en 2022).
- Mediana del volumen de los invertibles: US$ 106.750.
- Definición *point-in-time*: una sola unidad económica con ≥ US$ 10 k y ningún otro comprador visible en ±7 días calendario a τ.
- El filtro adicional del §5.2 (sin episodios ≥ 2 unidades en ±30 días hábiles) y el emparejamiento quedan para T4b.

## 5. Auditoría de deslistados: eventos primarios sin precio ejecutable

Son 212 eventos (174 emisores) con `price_series_admissible = False`:
- 192 `no_price_data_delisted`;
- 12 `no_price_data_other`;
- 4 `missing_dates_partial` no admitidos;
- 4 `ticker_reuse_suspected`.

Clasificación offline desde `data/raw/submissions/` en la ventana [−180, +60] días alrededor de `terminal_event_date`:

| Clase | Eventos | Emisores | Detalle |
|---|---|---|---|
| `likely_ma_or_buyout` | **135** | 110 | formularios de M&A cerca de la salida (más frecuentes: DEFM14A 100, PREM14A 61, 425 44, SC TO-T/A 21, SC 14D9/A 21) |
| `no_ma_filing_detected_potential_distress` | **77** | 64 | 73 con salida (Form 25/15) sin ningún formulario de M&A; 4 por cobertura parcial tras reestructuración (CRC, Expand Energy 2019, Gulfport) |
| `other_or_unclassified` | 0 | 0 | — |

**Por estado:** `no_price_data_delisted` → 123 M&A y 69 sin M&A; `no_price_data_other` → 8 y 4; `ticker_reuse_suspected` → 4 M&A; `missing_dates_partial` → 4 sin M&A.

**Limitación:** `submissions` sólo da el **tipo** de formulario. No se lee el texto del 8-K (Item 1.03, quiebra), así que la segunda clase significa "no se detectó M&A", no "quiebra confirmada". Para las cotas de Shumway de T4b, los 77 eventos sin M&A llevan el retorno de deslistado imputado (−30 % primario; 0 % y −100 % como cotas) y los 135 de M&A, 0 % sobre el último precio.

## 6. Muestra de 10 eventos invertibles (selección pseudoaleatoria por hash del `event_id`)

| Emisor | Ticker | `acceptance_datetime_et` (τ) | `entry_date` | Unidades (≥ 10 k) | Volumen USD | C-level | Sólo directores | ADDV 60 d | Cierre previo |
|---|---|---|---|---|---|---|---|---|---|
| BRC Group Holdings (B. Riley) | RILY | 2019-02-26 17:00:44 −05:00 | 2019-02-27 | 3 (3) | 561.476 | sí | no | 1,50 M | 17,31 |
| FreightCar America | RAIL | 2019-05-14 15:35:32 −04:00 | 2019-05-15 | 3 (3) | 169.325 | sí | no | 0,68 M | 6,34 |
| Callaway Golf | CALY | 2019-05-23 16:15:56 −04:00 | 2019-05-24 | 3 (3) | 324.630 | sí | no | 19,87 M | 14,76 |
| Sally Beauty | SBH | 2019-05-31 16:06:13 −04:00 | 2019-06-03 | 3 (3) | 170.431 | sí | no | 24,48 M | 15,18 |
| Triumph Financial | TFIN | 2019-06-13 16:11:27 −04:00 | 2019-06-14 | 3 (3) | 167.295 | no | sí | 4,32 M | 29,63 |
| Greif | GEF | 2019-07-08 11:27:35 −04:00 | 2019-07-09 | 3 (3) | 653.494 | sí | no | 8,88 M | 33,53 |
| The Andersons | ANDE | 2019-11-12 14:43:08 −05:00 | 2019-11-13 | 3 (3) | 341.913 | sí | no | 6,59 M | 23,19 |
| BlueLinx | BXC | 2019-11-13 13:02:56 −05:00 | 2019-11-14 | 3 (3) | 309.583 | sí | no | 3,83 M | 14,36 |
| TMC the metals company | TMC | 2022-03-31 21:46:46 −04:00 | 2022-04-01 | 3 (3) | 137.062 | sí | no | 12,49 M | 2,59 |
| QCR Holdings | QCRH | 2022-11-07 17:35:07 −05:00 | 2022-11-08 | 4 (3) | 523.749 | no | sí | 3,56 M | 49,94 |

En los 10 casos: la entrada es T+1 porque todas las aceptaciones son después de las 09:00 ET, y el cierre previo y el ADDV son coherentes con el tamaño de cada emisor.

## 7. Decisiones de implementación (para revisar; no cambian reglas pre-registradas)

1. **Frescura en el disparo.**
   - Un arribo sólo puede disparar un evento si trae al menos una fila con `fecha ET de τ − transaction_date ≤ 15` días.
   - Una fila de 4/A hereda el lag de la fila original con la misma fecha para ser **elegible**, pero un 4/A tardío no puede **disparar** un cluster viejo: sólo actualiza los valores visibles.
   - Sin esta regla aparecían eventos disparados hasta 277 días después de las compras. Con ella, el máximo τ − última compra es 14 días.
2. **Unidades y deduplicación dentro de la ventana:** las unidades económicas, la deduplicación de vehículo compartido y el precio idéntico se calculan sobre las filas visibles de la ventana candidata, como en `audit_pilot`.
3. **Ventana candidata:** cuando varias ventanas de 7 días cumplen el umbral en el mismo arribo, se elige la de fecha inicial más temprana.
4. **Refractario:** el escenario queda bloqueado mientras la fecha ET de τ sea anterior a la sesión número 30 posterior a `entry_date`. En los datos, la distancia mínima entre eventos primarios consecutivos de un mismo emisor es de 45 días corridos.
5. **ADDV:** se calcula como (1/60)·Σ `close × volume` sobre las 60 sesiones previas, contando como 0 las sesiones faltantes (fórmula del §3).
   - `close × volume` de Yahoo es invariante a splits. Verificado con datos reales en `tests/test_quant_t4a.py`: el volumen en dólares es continuo a través del split 5:1 de TSLA (2020-08-31) y del 1:8 de GE (2021-08-02). Si el volumen no estuviera ajustado, se verían saltos de 5× y 8×.
6. **Régimen de entidad a la fecha:** son aproximaciones con `filings.recent` (fechas primera y última de FPI y de fondo, último N-54A/N-54C). El SIC de SPAC (6770) es el vigente, no el histórico.
7. **`individual_control`:** es *point-in-time*. Si luego llega otro comprador, eso no lo invalida (puede disparar además `sens_2plus`).

## 8. Validación

- `pytest`: **467 passed** (15 tests nuevos en `tests/test_quant_t4a.py`, incluido el chequeo con precios reales cacheados).
- `ruff check`: limpio.
- Socket guard en todo el pipeline: 0 intentos.
