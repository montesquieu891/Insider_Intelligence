# T3b — Security Master *point-in-time* y precios diarios `yfinance` con validación anti *ticker reuse* (smoke)

Ejecutado el 2026-12-01 sobre `t2-prereg-baseline` + T3a.

**Lo que NO se hizo:** no se calcularon retornos, retornos anormales, event studies, CTPR ni modelos, y no se usaron eventos del holdout. La ventana de precios es [2018-06-01, 2023-07-01); llega a mediados de 2023 sólo para cubrir las ventanas futuras de eventos de fin de 2022. Las transacciones contrastadas son exclusivamente Nivel 5 de `2019q1–2019q4` y `2022q1–2022q4`.

**Código:**
- `src/insider_intel/market/edgar_master.py`: nuevos campos y modo `--reparse-cached`.
- `src/insider_intel/market/prices.py`
- `src/insider_intel/market/validate_prices.py`
- Tests: `tests/test_market_t3b.py` (24 tests, offline).

---

## 1. Security Master *point-in-time* (re-parseo offline, 3.458 emisores)

**Comando:** `python -m insider_intel.market.edgar_master --quarters 2019q1 … 2022q4 --reparse-cached`

Resultado: 3.458 JSON leídos desde `data/raw/submissions/`, **0 requests a la SEC, 0 intentos de socket** (guard activo), 3.458 `ok`, 42,8 s.

**Campos nuevos:**
- `first/last_fpi_form_date`, `first/last_fund_bdc_form_date`
- `last_periodic_report_date`, `terminal_event_date`, `is_terminal_delisted`
- `form25_but_still_reporting`
- `lookup_tickers`
- `has_l5_cluster_2plus`

### 1.1 Resumen del universo

| Métrica | Universo L5 (3.458) | Clusters L5 ≥ 2 (1.580) | Clusters L5 ≥ 3 (838) |
|---|---|---|---|
| Nasdaq / NYSE / sin exchange / sólo OTC | 1.237 / 866 / 1.141 / 177 | 599 / 359 / 531 / 72 | 324 / 190 / 281 / 34 |
| Otros (Nasdaq+OTC, NYSE+OTC, TXSE, CBOE) | 19 / 11 / 6 / 1 | 10 / 5 / 4 / 0 | 6 / 2 / 1 / 0 |
| `is_major_us_exchange_current` | 2.133 (61,7 %) | 973 | 522 |
| FPI / SPAC / fondo-BDC (flags vigentes) | 56 / 14 / 19 | 29 / 3 / 13 | 16 / 2 / 7 |
| `has_form_25` / `has_form_15` | 1.709 / 1.241 | 815 / 561 | 451 / 297 |
| **`is_terminal_delisted`** | **1.060 (30,7 %)** | **490 (31,0 %)** | **265 (31,6 %)** |
| `form25_but_still_reporting` (deuda, warrants, traspaso de mercado) | 813 | 387 | 222 |
| `ticker_mismatch_flag = True` | 1.389 / 3.425 (40,6 %) | 649 / 1.565 | 343 / 830 |
| `lookup_tickers` vacío (sin ticker utilizable) | 28 | 13 | 6 |

**Detalle de la señal terminal:**
- `is_terminal_delisted` por año de `terminal_event_date`:

  | Año | Emisores |
  |---|---|
  | 2007–2016 | 6 |
  | 2019 | 36 |
  | 2020 | 96 |
  | 2021 | 112 |
  | 2022 | 125 |
  | 2023 | 184 |
  | 2024 | 181 |
  | 2025 | 179 |
  | 2026 | 141 |

- 37 emisores terminales siguen cotizando en OTC.
- 58 emisores sin exchange y con Form 25/15 **no** son terminales: presentaron un 10-K/10-Q después de su último Form 25/15.

### 1.2 Fechas *point-in-time* de régimen

Los flags vigentes de T3a se corrigen con fechas:

- **FPI:** 24 de los 56 emisores con formularios de FPI dejaron de presentarlos **antes de 2019**, así que eran emisores domésticos durante el piloto.
  - Ejemplos: Teva (último 6-K en 2017-12-27; desde 2018 presenta 10-K), Adams Resources (un 6-K aislado en 2009), Zymeworks (FPI 2017-04-28 → 2018-03-07, luego doméstico), Enbridge, Luxfer, IHS Markit.
  - Sólo 2 se vuelven FPI **después** del piloto: Kidoz (2023-02-22) y Triton International (2025-02-06).
- **Fondo/BDC:** la mayoría de los 19 lo fue sólo en el pasado.
  - Seven Hills Realty Trust: último formulario de fondo 2021-02-25. Era fondo en 2019 y no en 2022.
  - Medallion Financial: BDC hasta 2018-04-02.
  - Red Cat, Silo Pharma, United Health Products: formularios N-54A/N-54C de hace más de 10 años.
- **Nota para T4:** `N-54C` es la notificación de **retiro** de la elección BDC. Hoy cuenta como evidencia de fondo, tal como pediste, pero en una regla *point-in-time* correcta N-54A abre el régimen BDC y N-54C lo cierra.
- **Controles:**
  - Owl Rock (`0001747777`): formularios de fondo 2018-08-10 → 2021-06-07.
  - TCG BDC II (`0001702510`): 2017-10-02 → 2026-11-04. Es terminal (`is_terminal_delisted = True`) y sin ticker utilizable.

---

## 2. Precios `yfinance`: smoke de 150 emisores con cluster L5 ≥ 3

**Comando:** `python -m insider_intel.market.prices --scope clusters3 --limit 150 --delay 0.4`

| Métrica | Valor |
|---|---|
| Seleccionados | 152: primeros 150 por `md5(issuer_cik)` con cluster L5 ≥ 3 + controles `0000910073` (NYCB → FLG) y `0001361658` (WYND → TNL) |
| Requests a Yahoo | 265 (precios + historial de splits). **0 rate limits**, 0 errores, 267,5 s |
| `status` | **111 `ok`**, **41 `empty`**, 0 `error` |
| Ticker usado | siempre el primer candidato de `lookup_tickers`. El fallback al segundo candidato no hizo falta en ningún caso con datos; en los 41 vacíos se probaron todos los candidatos (p. ej. Forte Biosciences `FBRX` → `TOCA`, 9 Meters `NMTR` → `INNT`) |
| Caché | `data/raw/prices/{cik}.parquet` (111) + `data/raw/prices/_status/{cik}.json` (152). Un re-run no vuelve a consultar Yahoo |

### 2.1 Sentido de la reconstrucción nominal (verificado con datos reales)

En `yfinance` con `auto_adjust=False`, los OHLC vienen ajustados por **todos** los splits hasta hoy, incluso los posteriores a la ventana. El nominal se reconstruye **multiplicando**: `nominal = x × cum_split_after(d)`.

- **AAPL, split 4:1 del 2020-08-31:** close de Yahoo del 2020-08-28 = 124,8075 → × 4 = **499,23**, que es exactamente el cierre negociado ese día.
- **FLG, reverse split 1:3 del 2024-07-12 (posterior a la ventana):** las compras de NYCB de 2019 a 11,61 coinciden con 34,98 × 1/3 = 11,66 (error 0,45 %). Por eso `prices.py` guarda el **historial completo** de splits (`splits_all`).
- **Contraste sobre los 27 emisores del smoke con algún split posterior a una compra:**

  | Dirección | Emisores con error mediano ≤ 10 % |
  |---|---|
  | Multiplicar | 23 de 27 (mejor en 27 de 27) |
  | Dividir | 0 |
  | No ajustar | 0 |

- **Casos extremos que el método resuelve:**
  - NRIM, split 4:1: error 0,6 % multiplicando vs. 300 % sin ajuste.
  - IESC, split 2:1: 0,9 %.
  - HPP, reverse split: 0,7 %.

### 2.2 Validación anti *ticker reuse* (`validate_prices.py`, 100 % offline)

Se contrastaron 3.409 compras L5 de los 152 emisores. 2.843 se emparejaron con un día de mercado (± 1 día hábil) y 2.721 cayeron en el rango nominal ±10 %. Socket guard: 0 intentos.

| `validation_status` | Emisores | Compras L5 | Lectura |
|---|---|---|---|
| `verified_match` | **102** | 2.738 | error mediano típico 1,3 % (p90 4,0 %) |
| `split_or_minor_mismatch` | 7 | 105 | ver §2.3: compras de IPO/colocación, acciones preferidas, merger y un *ticker reuse* probable |
| `ticker_reuse_suspected` | 2 | 14 | 1 *ticker reuse* real (DCOM), 1 falso positivo (colocación privada de ICTS) |
| `missing_dates_partial` | 0 | 0 | — |
| `no_price_data_delisted` | **40** | 546 | Yahoo no tiene histórico de tickers deslistados |
| `no_price_data_other` | 1 | 6 | Cambium Networks (`CMBM`): Yahoo vacío sin deslistado terminal en EDGAR |

### 2.3 Detalle literal de los 9 casos marcados

Columnas: precio Form 4 vs. nominal reconstruido (bajo–alto, cierre) en la fecha de mercado emparejada, con el factor `cum_split_after`.

| Estado | Emisor | Ticker | Fecha Form 4 | Precio Form 4 | Nominal bajo–alto / cierre | Factor | % en rango / error mediano | Diagnóstico |
|---|---|---|---|---|---|---|---|---|
| `ticker_reuse_suspected` | Dime Community Bancshares (`0001005409`) | DCOM | 2018-11-21 | 16,79 | 28,62–29,77 / 29,26 | 1 | 0 % / 41,3 % | **Reuse real.** En la fusión de 2021 Bridge Bancorp fue el adquirente legal y tomó el nombre y el ticker DCOM. Yahoo guarda bajo DCOM la historia de Bridge (BDGE, ~29 USD); la vieja Dime cotizaba a ~17 USD |
| `ticker_reuse_suspected` | ICTS International (`0001010134`) | ICTSF | 2019-05-31 | 0,40 | 0,17–0,17 / 0,17 | 1 | 0 % / 135 % | **Falso positivo.** Las 7 compras son el cluster de precio idéntico a 0,40 (colocación privada de US$ 960.000) en un OTC ilíquido (alto = bajo = cierre). Es FPI y OTC: el universo §3 lo excluiría |
| `split_or_minor_mismatch` | RPT Realty (`0000842183`) | RPT | 2018-12-31 | 10,97 | 11,83–12,16 / 12,05 | 1/6 | 25 % / 13,2 % | **Probable reuse.** RPT Realty fue absorbida en 2024; el ticker RPT hoy es de otra compañía, con un reverse split 1:6 del 2025-12-31 que no corresponde al emisor original. El nivel de precios casi coincide por azar. **Auditar a mano** |
| `split_or_minor_mismatch` | Castle Biosciences (`0001447362`) | CSTL | 2019-07-29 | 16,00 | 22,84–24,52 / 23,99 | 1 | 43 % / 33,3 % | compras al **precio de IPO** (16 USD, IPO 2019-07-25) sin footnote que lo diga |
| `split_or_minor_mismatch` | Peloton (`0001639825`) | PTON | 2019-09-26 | 29,00 | 24,75–27,98 / 25,76 | 1 | 50 % / 14,1 % | compras al **precio de IPO** (29 USD) |
| `split_or_minor_mismatch` | Gossamer Bio (`0001728117`) | GOSS | 2019-02-12 | 16,00 | 17,50–18,65 / 18,50 | 1/80 | 67 % / 13,5 % | compras al **precio de IPO** (16 USD). El reverse split 1:80 de 2026 se deshace bien |
| `split_or_minor_mismatch` | BioCryst (`0000882796`) | BCRX | 2019-11-18 | 1,45 | — | 1 | 18 % / 14,7 % | compras de la **colocación** de nov-2019 a 1,45 (cluster de precio idéntico); las compras de mercado (8,30 vs. 8,32) coinciden |
| `split_or_minor_mismatch` | Vyome Holdings (ex Obalon, `0001427570`) | HIND | 2019-08-06 | 4,00 | 9,21–10,50 / 9,75 | 3,4·10⁻⁶ | 47 % / 59 % | 5 reverse splits (1:10 → 1:4) y dos fusiones inversas: la serie de Yahoo mezcla entidades. Las compras de 2022 coinciden, las de 2019 no |
| `split_or_minor_mismatch` | Watford Holdings (`0001601669`) | WTRE | 2019-05-02 | 27,30 | 31,49–31,65 / 31,55 | 1 | 0 % / 19,7 % | 46 compras de "Common Shares" con un desvío sistemático de ~20 %. No se explica por splits. **Auditar** (posible serie de otra clase o error de Yahoo) |

### 2.4 Controles de renombre

| Control | Ticker usado | Candidatos | Estado | Detalle |
|---|---|---|---|---|
| NYCB → FLG (`0000910073`) | **FLG** (al primer intento) | FLG, FLG-PA, FLG-PU, NYCB | `verified_match` | 6 compras: las 4 de acción común coinciden (2019-03-27: 11,61 vs. 11,66 nominal, error 0,45 %; 2022-06-10: 9,27 vs. 9,22). Hace falta deshacer el reverse split 1:3 de 2024; sin ese ajuste el error sería ~200 %. Las 2 filas fuera de rango (26,31 y 24,85) son **Series A Preferred Stock**, no la acción común |
| WYND → TNL (`0001361658`) | **TNL** (al primer intento) | TNL, WYND | `verified_match` | 2 de 2 en rango: 2019-03-04 44,64 vs. 44,96; 2019-08-08 40,16 vs. 40,83. Yahoo guarda la historia de Wyndham Destinations bajo TNL, así que poner primero el ticker vigente de EDGAR funciona |

### 2.5 Hallazgos para decidir antes de T4 (no se cambió ninguna regla congelada)

1. **El sesgo de supervivencia de la Opción A es grande y está medido.**
   - 41 de 152 emisores con cluster ≥ 3 (27 %) no tienen **ningún** precio en Yahoo; 40 quedan clasificados como deslistados (39 con `is_terminal_delisted`, más Party City por "sin exchange + Form 25/15").
   - Ejemplos: Karuna, Hanesbrands, Libbey, Conn's, On Deck, MTS Systems, RE/MAX.
   - Eso deja 546 compras L5 sin precio, y los deslistados no son aleatorios (M&A y quiebras).
   - Con datos gratuitos no se pueden medir; el §6.2 del protocolo (Form 25/15 + cotas de Shumway) es la única defensa disponible. **Decidir si la Opción A sigue siendo suficiente** o si hace falta una fuente con histórico de deslistados.
2. **El Nivel 5 no filtra la clase de título.** FLG incluye filas de *Series A Preferred Stock* dentro de L5 y el validador las detecta. Hay que pre-registrar (como enmienda 03a) un filtro de acción común por `security_title` antes de T4.
3. **Compras al precio de IPO u oferta que sobreviven a L4/L5** (Castle, Peloton, Gossamer, BioCryst) aparecen como `split_or_minor_mismatch`. El validador funciona también como detector de colocaciones sin footnote. Se puede convertir en regla pre-registrada (p. ej. excluir compras fuera del rango nominal ±10 %).
4. **Cobertura parcial:** California Resources (`CRC`) quedó `verified_match` con 1 de 14 compras emparejadas (7 %). La serie de Yahoo empieza en 2020-10-28, tras la reestructuración, y las compras de 2019 son de la acción anterior. Propuesta: exigir `pct_tx_dates_covered ≥ 0,5` para `verified_match` y, si no, `missing_dates_partial`.
5. ***Ticker reuse* con niveles de precio parecidos (RPT)** puede quedar como `split_or_minor_mismatch` en vez de `ticker_reuse_suspected`. Antes de T4 conviene una revisión manual de los `split_or_minor_mismatch` restantes.
6. **TXSE/CBOE** y la regla de FPI por "último reporte anual antes de τ" siguen pendientes de decisión (ver `docs/t3a_security_master_smoke.md` §5).

---

## 3. Validación

- `pytest`: **415 passed** (24 nuevos en `tests/test_market_t3b.py`).
- `ruff check`: limpio.

## 4. Comandos para el backfill completo (en tu terminal)

Ritmo medido: ~1,76 s por emisor con `--delay 0.4`. Los 152 del smoke ya están en caché y no se vuelven a consultar.

**1. Precios.** Elegí uno de los dos alcances. Ambos son reanudables; si Yahoo devolvió `error`, agregá `--retry-errors`.

Clusters L5 ≥ 2 (1.580 emisores, ~45 minutos):
```powershell
.venv\Scripts\python.exe -m insider_intel.market.prices --scope clusters2 --delay 0.4
```

Todo el universo L5 (3.458 emisores, ~100 minutos):
```powershell
.venv\Scripts\python.exe -m insider_intel.market.prices --scope all_l5 --delay 0.4
```

**2. Validación completa** (offline, sobre todo lo descargado):
```powershell
.venv\Scripts\python.exe -m insider_intel.market.validate_prices --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4
```

**3. Opcional.** Re-parsear el Security Master offline si cambia `edgar_master.py`:
```powershell
.venv\Scripts\python.exe -m insider_intel.market.edgar_master --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4 --reparse-cached
```

**Salidas:**
- `data/processed/market/price_validation_summary.parquet` (una fila por emisor)
- `data/processed/market/price_validation_tx.parquet` (una fila por compra L5 contrastada)

---

> **Nota:** las secciones 1–4 describen el smoke **antes** de la Enmienda 03a. Las secciones 5 y 6 aplican las reglas vigentes (03a).

## 5. Re-validación del smoke con la Enmienda 03a (offline)

La re-validación usa los mismos 152 emisores y los mismos precios en caché, con 0 requests.

| `validation_status` | Antes de 03a | Con 03a |
|---|---|---|
| `verified_match` | 102 | 101 |
| `split_or_minor_mismatch` | 7 | 5 |
| `ticker_reuse_suspected` | 2 | 4 |
| `missing_dates_partial` | 0 | 1 |
| `no_price_data_delisted` | 40 | 40 |
| `no_price_data_other` | 1 | 1 |

| Emisor | Antes | Con 03a | Motivo |
|---|---|---|---|
| RPT Realty | `split_or_minor_mismatch` | `ticker_reuse_suspected` | deslistado terminal el 2024-01-02; el ticker registra un split el 2025-12-31 |
| Watford (WTRE) | `split_or_minor_mismatch` | `ticker_reuse_suspected` | absorbida el 2021-07-01, pero hay cotizaciones de WTRE hasta 2023; además 2 filas eran *Preference Shares* |
| California Resources (CRC) | `verified_match` | `missing_dates_partial` | cobertura de fechas de 1 sobre 14 (7 %) |
| Flagstar/NYCB (FLG) | `verified_match` (67 % en rango) | `verified_match` (100 %, error 0,8 %) | las 2 filas *Series A Preferred* quedan fuera de las estadísticas |

En el smoke hay 4 filas no comunes. `off_market_price_flag` marca 87 de 2.839 compras comunes emparejadas (3,1 %).

## 6. Backfill completo `--scope all_l5` (2026-12-01)

**Comando:** `python -m insider_intel.market.prices --scope all_l5 --delay 0.4`, seguido de `--retry-errors` para el único error.

**Descarga:**

| Métrica | Valor |
|---|---|
| Emisores | 3.458 (152 ya en caché) |
| Requests a Yahoo | 5.610 + 2 del reintento |
| Rate limits | **0** |
| Duración | 5.545 s (≈ 92 min) |
| Estado final | **2.381 `ok`**, **1.077 `empty`**, 0 `error` |
| Ticker distinto del primer candidato | 11 emisores |

El único error fue de red (`curl (16)`, HTTP/2) en Entrada Therapeutics (`TRDA`); se resolvió con `--retry-errors` y quedó `verified_match`.

**Validación** (`python -m insider_intel.market.validate_prices --quarters …`; 0 intentos de red):

| `validation_status` | Universo L5 (3.458) | % compras L5 (34.642) | Clusters ≥ 2 (1.580) | Clusters ≥ 3 (838) | % compras C3 (16.336) |
|---|---|---|---|---|---|
| `verified_match` | 2.170 (62,8 %) | 68,6 % | 995 | 524 (62,5 %) | **70,1 %** |
| `split_or_minor_mismatch` | 54 | 0,7 % | 28 | 20 | 1,1 % |
| `ticker_reuse_suspected` | 131 (3,8 %) | 3,8 % | 48 | 30 | 4,0 % |
| `missing_dates_partial` | 26 | 0,9 % | 11 | 7 | 0,5 % |
| `no_price_data_delisted` | **965 (27,9 %)** | 23,5 % | 454 | 243 (29,0 %) | 22,5 % |
| `no_price_data_other` | 112 | 2,4 % | 44 | 14 | 1,8 % |

**Detalle:**
- **Calidad del emparejamiento:** en los `verified_match` el error mediano típico es 1,1 % (p90 4,0 %).
- **Clase de título y precio fuera de mercado:** 244 filas no comunes (marcadas, fuera de las estadísticas). `off_market_price_flag` marca 1.237 de las 25.056 compras comunes emparejadas (4,9 %).
- **`ticker_reuse_suspected` (131):**
  - 61 salen por la regla post-deslistado (03a.3 paso 2) y 70 por error de precio.
  - Por precio, los casos lucen reales: Barnes Group (`B`, hoy de otra compañía) y WW International (Yahoo devolvió `WTW`, que es Willis Towers Watson).
  - Sturm Ruger (`RGR`, error mediano 172 %) e InnSuites (`IHT`) cotizan todavía con su ticker. **Revisar a mano**: parece un problema del dato del Form 4 o de Yahoo, no *ticker reuse*.
- **`no_price_data_other` (112):**
  - 18 no tienen ticker utilizable.
  - El resto son tickers cambiados o con formato que Yahoo no reconoce (`SGMS` → Light & Wonder, `HBIA-PK`).
  - También hay emisores todavía activos que Yahoo devolvió vacíos (`RAMP`, `DBD`); conviene reintentarlos, porque pueden ser vacíos transitorios.
- **Controles:** FLG y TNL `verified_match`; RPT, WTRE y DCOM `ticker_reuse_suspected`; CRC `missing_dates_partial`. Todos coinciden con el smoke.

### 6.1 Falsos positivos de la regla post-deslistado (03a.3 paso 2)

De los 61 emisores marcados por actividad posterior al deslistado, **29 tienen precios que coinciden** (error mediano ≤ 10 % y cobertura ≥ 50 %). No son *ticker reuse*. Son de dos tipos:
- **Siguieron cotizando en OTC** tras darse de baja del mercado o del registro: CCUR Holdings, Qualstar, WVS Financial, Hydromer, Micron Solutions, ImageWare, Autoscope.
- **Se reorganizaron** con otro CIK manteniendo el ticker: Texas Pacific Land Trust → Texas Pacific Land Corp; Core Laboratories N.V. → Inc.

**Impacto:** sólo 2 de esos 29 tienen cluster L5 ≥ 3, así que el efecto sobre la especificación primaria es chico.

**Corrección propuesta (requiere Enmienda 03b, porque 03a está congelada):** aplicar el guard post-deslistado sólo cuando, además, los precios no validan (`median_rel_error > 0,10` o `pct_in_range < 0,80`). Los emisores marcados por la regla que sí validan se tratarían como `verified_match` con un flag de auditoría.

### 6.2 Supervivencia (Opción A)

1.077 emisores (31 %) no tienen ninguna serie en Yahoo. 965 de ellos son deslistados.
- Representan el 23,5 % de las compras L5 del universo y el 22,5 % de las de clusters ≥ 3.
- Esas compras no tienen precio ejecutable en la Opción A.
- Sólo entran al reporte de atrición y a las cotas de Shumway (§6.2 del protocolo).
