# T3a — Factores diarios de Kenneth French y Security Master regulatorio (smoke)

Ejecutado el 2026-12-01 sobre la línea base `t2-prereg-baseline`. **Sin precios de `yfinance`, sin retornos de eventos y sin cruce eventos × mercado.** Se descargaron únicamente los 3 ZIP diarios de la Kenneth French Data Library y 152 JSON de `data.sec.gov/submissions/`. El universo de emisores sale sólo de los trimestres in-sample `2019q1–2019q4` y `2022q1–2022q4`; el CLI rechaza `>= 2023q1`.

Código: `src/insider_intel/market/ff_factors.py`, `src/insider_intel/market/edgar_master.py`. Tests: `tests/test_market_t3a.py` (offline).

---

## 1. Factores diarios (`data/processed/market/ff_factors_daily.parquet`)

**Fuente:** `https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/`. Los 3 ZIP quedan cacheados en `data/raw/french/` y no se vuelven a descargar.

| ZIP | Bytes | CSV interno | Columnas | Primer dato |
|---|---|---|---|---|
| `F-F_Research_Data_5_Factors_2x3_daily_CSV.zip` | 150.489 | `F-F_Research_Data_5_Factors_2x3_daily.CSV` | `Mkt-RF, SMB, HML, RMW, CMA, RF` | 1963-07-01 |
| `F-F_Momentum_Factor_daily_CSV.zip` | 85.338 | `F-F_Momentum_Factor_daily.CSV` | `Mom` | 1926-11-03 |
| `F-F_ST_Reversal_Factor_daily_CSV.zip` | 86.110 | `F-F_ST_Reversal_Factor_daily.CSV` | `ST_Rev` | 1926-01-26 |

Los tres archivos están construidos con la base CRSP `202609`. Los nombres internos y los encabezados coinciden exactamente con lo esperado: no hubo 404 ni cambios de formato.

**Tabla resultante:** columnas `date, mkt_rf, smb, hml, rmw, cma, rf, mom, st_rev`, en decimales (`0.50 % → 0.005`).

| Métrica | Valor |
|---|---|
| Filas (unión por fecha) | 26.467 |
| Rango | 1926-01-26 a **2026-09-30** |
| Filas con los 8 factores no nulos | 15.918 (desde 1963-07-01) |
| Filas desde 2006-01-03 | 5.218 |
| Nulos desde 2006 | **0** en las 8 columnas |
| Nulos totales | FF5 10.549 cada una (fechas pre-1963: el archivo FF5 empieza en 1963); `mom` 230 (fechas de 1926 anteriores a su inicio, el 1926-11-03); `st_rev` 0. **Ningún centinela** `-99.99`/`-999` en filas de datos: sólo aparecen en la leyenda de texto de los archivos de Mom y ST_Rev |
| Días hábiles por año completo 2006–2025 | entre 250 y 253 |

**Chequeos de sanidad (todos OK):**
- Fechas estrictamente crecientes y únicas.
- Cobertura completa desde 2006-01-03 hasta al menos 2025-12-31.
- 0 nulos en días hábiles desde 2006.
- Ningún hueco mayor a 5 días corridos.
- `RF` diario en [0; 0,0002].
- Suma anual de `RF` en [0; 0,06]: 2008 = 1,89 %, 2015 = 0,00 %, 2019 = 2,52 %, 2022 = 1,28 %, 2024 = 5,04 %.

**Medias y desvíos en escala decimal (2006-01-03 a 2026-09-30):**

| Factor | Media diaria | Desvío diario | Media anualizada (×252) | Desvío anualizado (×√252) |
|---|---|---|---|---|
| `mkt_rf` | 0,000433 | 0,01231 | 10,92 % | 19,55 % |
| `smb` | −0,000019 | 0,00644 | −0,47 % | 10,23 % |
| `hml` | −0,000024 | 0,00812 | −0,61 % | 12,89 % |
| `rmw` | 0,000102 | 0,00489 | 2,57 % | 7,77 % |
| `cma` | 0,000013 | 0,00413 | 0,32 % | 6,56 % |
| `rf` | 0,000069 | 0,00008 | 1,74 % | 0,13 % |
| `mom` | 0,000087 | 0,01086 | 2,19 % | 17,24 % |
| `st_rev` | 0,000273 | 0,00981 | 6,89 % | 15,57 % |

Un desvío diario de `mkt_rf` del orden de 1,2 % confirma que la conversión de porcentaje a decimal es correcta: si no se hubiera dividido por 100, sería 123 %.

> Los factores son series de mercado, no eventos de insiders. Llegar a 2026 no toca el holdout de eventos (§7 del protocolo).

---

## 2. Security Master — smoke de 150 emisores (`data/processed/market/issuer_security_master.parquet`)

**Comando ejecutado:**

```
python -m insider_intel.market.edgar_master --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4 --limit 150 --workers 4 --rate 6
```

| Métrica | Valor |
|---|---|
| Universo L5 (emisores con ≥ 1 fila Nivel 5) | **3.458** |
| Seleccionados | 152: los primeros 150 por `md5(issuer_cik)` + los controles `0001747777` y `0001702510` (ambos también en L5) |
| …con algún cluster L5 ≥ 3 | 43 |
| Requests a la red / cache hits | 152 / 0 |
| Errores (`fetch_status`) | **0**: 152 `ok`, 0 eventos de calidad |
| Duración | 25,7 s, equivalente a 5,9 req/s efectivos |

Salidas adicionales: `issuer_security_master_quality.parquet` (vacía en este smoke) e `issuer_security_master_run.json`.

### 2.1 Mercado vigente según EDGAR

`submissions.exchanges` refleja el **estado vigente**, no un historial *point-in-time*. Un emisor que en 2019 cotizaba en NYSE y hoy está deslistado aparece "sin exchange".

| Exchanges vigentes (por emisor) | Emisores |
|---|---|
| Nasdaq | 54 |
| NYSE | 49 |
| sin exchange (deslistado, nunca listado o fondo privado) | 46 |
| OTC | 2 |
| Nasdaq + OTC (iHeartMedia) | 1 |

- `is_major_us_exchange_current` = **104 / 152 (68,4 %)**. El conjunto usado es {NYSE, Nasdaq, NYSE American, Cboe BZX, ARCA}; en esta muestra sólo aparecieron NYSE, Nasdaq y OTC.
- Hay 101 emisores que cotizan hoy en un mercado mayor y no son FPI, SPAC ni fondo. Sirve sólo como referencia: no es el universo del protocolo, que debe evaluarse *ex-ante* a τ.

### 2.2 Clasificación de entidad

| Flag | Emisores | Detalle |
|---|---|---|
| `is_fpi` (20-F, 20-F/A, 6-K en `filings.recent`) | **2** | Zymeworks BC Inc. y MiX Telematics. Ambos presentaban 10-K/Form 4 como emisores domésticos en 2019/2022, así que el flag es **vigente, no point-in-time** |
| `is_spac_sic` (SIC 6770) | **1** | Music Acquisition Corp |
| `is_fund_or_bdc_edgar` | **5** | ver abajo |

| issuer_cik | Nombre EDGAR (Form 4) | Evidencia | Exchange vigente |
|---|---|---|---|
| **0001747777** | Blue Owl Technology Finance Corp. (*Owl Rock Technology Finance Corp.*) | `N-2`, `N-2/A`, `N-54A` | NYSE (`OTF`) |
| **0001702510** | Carlyle Credit Solutions, Inc. (*TCG BDC II, Inc.*) | `N-54A`, `N-54C`, file number `811-`/`814-` en algún Form 4 | — |
| 0001786108 | Trinity Capital Inc. | `N-2`, `N-2/A`, `N-54A` | NYSE |
| 0001901606 | Golub Capital Direct Lending Unlevered Corp | `N-54A` | — (BDC privado) |
| 0001452477 | Seven Hills Realty Trust | `497`, `N-2`, `N-2/A`, `N-CSR`, `N-CSRS` | Nasdaq |

**Controles BDC:**
- **Owl Rock (`0001747777`):** queda correctamente como fondo/BDC por el Form **N-54A** (elección de status BDC) y por N-2, aunque su file number en los Form 4 (`000-55977`) no empieza con `814-`. `form4_bdc_flag = False` confirma que el filtro L2 lo dejaba pasar. Hoy cotiza en NYSE como `OTF`, así que un filtro "sólo mercado mayor" tampoco lo habría excluido.
- **TCG BDC II (`0001702510`):** queda correctamente como fondo/BDC por **N-54A/N-54C**. Además, algún Form 4 del emisor en 2019/2022 sí trae un file number `814-`, por eso `form4_bdc_flag = True` (aun así 9 de sus filas pasaron a L5). Sin exchange vigente: es un BDC no cotizado y presentó Form 15 el 2026-11-04.
- En ambos, el ticker de los Form 4 es el literal `NONE`, por lo que `ticker_mismatch_flag = None`.

**Falso positivo de punto en el tiempo:** Seven Hills Realty Trust (ex RMR Mortgage Trust) era un fondo cerrado y se convirtió en REIT en 2021. El flag lo marca por formularios N-* que siguen dentro de `filings.recent`. En 2019 era fondo; en 2022 ya no. La exclusión del protocolo (§3) tiene que fecharse contra τ, no tomarse de este flag vigente.

### 2.3 Deslistados y bajas de registro (tasa temprana)

| Métrica (152 emisores) | Total | Emisores con cluster L5 ≥ 3 (43) |
|---|---|---|
| `has_form_25` (25 / 25-NSE / enmiendas) | 81 (53,3 %) | 21 |
| `has_form_15` (15-12G / 15-12B / 15-15D + /A) | 52 (34,2 %) | 14 |
| Form 25 **o** 15 | 88 (57,9 %) | — |
| **Sin exchange vigente** | **46 (30,3 %)** | **12 (27,9 %)** |
| …de esos, con Form 25 o 15 | 43 | — |

Las líneas de abajo se basan en estos conteos de la muestra:
- **`has_form_25` no equivale a deslistado de la acción común.** De los 81 emisores con Form 25, 40 siguen cotizando y 38 presentaron un 10-Q posterior a su último Form 25. El Form 25 también cubre deuda, preferidas, warrants y traspasos entre mercados (p. ej. NYSE → Nasdaq).
- **La señal terminal útil es otra:** "sin exchange vigente + Form 25/15", con 43 emisores. Los 3 sin exchange y sin 25/15 son ARtelligence Holdings, Cannabist Co Holdings y Golub Capital Direct Lending: emisores OTC/no listados o BDC privado.
- **Año del primer Form 25/15 entre los sin exchange:** 2023 (10), 2024 (5), 2020–2022 (4 cada año), 2025 (4), 2026 (2) y 10 antes de 2019. Una atrición de ~30 % hacia 2026 sobre emisores activos en 2019/2022 es exactamente el sesgo de supervivencia que `yfinance` no cubre: el §6.2 del protocolo es obligatorio.
- **Cobertura de `filings.recent`:**
  - 64 emisores tienen páginas antiguas no descargadas (`has_paginated_older_filings`).
  - En 31 emisores la ventana `recent` empieza después de 2019-01-01.
  - Un formulario anterior a esa ventana (p. ej. un 20-F de 2018) no se ve.

### 2.4 `ticker_mismatch_flag`

Compara el último ticker de los Form 4 de 2019/2022 contra los `tickers` vigentes de EDGAR. Antes de comparar se normaliza: mayúsculas, sin prefijo "NASDAQ:", y separado por `,`/`;`, de modo que `BRK.B` coincide con `BRK-B`.

| Valor | Emisores |
|---|---|
| `True` (no figura) | **55 (37,0 % de 149 con ticker)** |
| `False` | 94 |
| `None` (Form 4 sin ticker o `NONE`) | 3 |

- **44 de los 55 no tienen exchange vigente.** Son deslistados o adquiridos: Tellurian, Libbey, Skechers, Chimerix, Conn's, Guaranty Bancshares, entre otros.
- **Los 11 restantes siguen cotizando con otro ticker** (renombres y fusiones inversas): MEEC → BCHT, NYCB → FLG, WYND → TNL, SELB → RNAC, ADIL → AZR, FREQ → KRRO, TRUL → TRLV, MWK → ATER, MSGE → SPHR, VIRI → DWTX, FLME → SOC.
- **Por qué importa para T3b:** el ticker para buscar precios no puede tomarse de `submissions.tickers` ni del Form 4 sin una tabla de vigencias por fecha. Esto refuerza la validación cruzada de precio Form 4 vs. mercado (§6.1 del protocolo) para detectar *ticker reuse*.
- Los Form 4 cambian de ticker dentro del propio piloto en 6 emisores (`form4_tickers` con más de un valor).

---

## 3. Validación

- `pytest`: 391 passed (incluye 28 tests nuevos en `tests/test_market_t3a.py`, 100 % offline con `MockTransport` y socket guard).
- `ruff check`: limpio.

## 4. Backfill completo (correr en tu terminal)

Cubre 3.458 emisores L5 + 2 controles. Los 152 del smoke ya están en caché, así que hay ~3.306 requests nuevos a 6 req/s, unos **9–10 minutos**. Es reanudable: si se corta, al relanzar sólo descarga lo que falta. Requiere `SEC_USER_AGENT` en `.env`.

```powershell
.venv\Scripts\python.exe -m insider_intel.market.edgar_master --quarters 2019q1 2019q2 2019q3 2019q4 2022q1 2022q2 2022q3 2022q4 --workers 4 --rate 6
```

El resultado sobrescribe `data/processed/market/issuer_security_master.parquet` con el universo completo. Los errores por emisor quedan en `issuer_security_master_quality.parquet` y los totales en `issuer_security_master_run.json`.

---

## 5. Backfill completo (2026-12-01, universo L5 completo)

Se corrió el mismo comando de §4. Resultado: **3.458 emisores, 3.458 `ok`, 0 eventos de calidad, 0 errores de transporte**. Hubo 3.306 requests a la red y 152 cache hits (los del smoke), en 552,5 s (≈ 6,0 req/s). El universo L5 ya incluye a los 2 controles BDC.

| Métrica | Universo L5 (3.458) | Emisores con cluster L5 ≥ 3 (838) |
|---|---|---|
| Nasdaq / NYSE / sin exchange / sólo OTC | 1.237 / 866 / 1.141 / 177 | 324 / 190 / 281 / 34 |
| `is_major_us_exchange_current` | 2.133 (61,7 %) | 522 (62,3 %) |
| `is_fpi` / `is_spac_sic` / `is_fund_or_bdc_edgar` | 56 / 14 / 19 | 16 / 2 / 7 |
| `has_form_25` / `has_form_15` | 1.709 (49,4 %) / 1.241 (35,9 %) | 451 (53,8 %) / 297 (35,4 %) |
| **Sin exchange vigente + Form 25 o 15** | **1.081 (31,3 %)** | **275 (32,8 %)** |
| `ticker_mismatch_flag = True` | 1.389 / 3.425 (40,6 %); 273 siguen cotizando con otro ticker | 343 / 830 (41,3 %); 67 cotizando |
| Mercado mayor vigente y no FPI/SPAC/fondo | 2.097 (60,6 %) | 512 (61,1 %) |

**Año del primer Form 25/15 de los emisores sin exchange vigente:**

| Período | Emisores |
|---|---|
| ≤ 2018 | 190 |
| 2019 | 65 |
| 2020 | 98 |
| 2021 | 114 |
| 2022 | 116 |
| 2023 | 151 |
| 2024 | 134 |
| 2025 | 123 |
| 2026 | 90 |

Unos 190 emisores con Form 25/15 anterior a 2019 siguen apareciendo con compras P en 2019/2022: presentaron un Form 25 por otra clase de título, se re-listaron o son OTC. La auditoría del §6.2 del protocolo los clasificará.

**Hallazgos para decidir antes de T3b (no se cambió ninguna regla):**

1. **Exchanges no previstos:** EDGAR reporta `TXSE` (Texas Stock Exchange, 6 emisores) y `CBOE` (1). Ninguno entra en el conjunto {NYSE, Nasdaq, NYSE American, Cboe BZX, ARCA}, porque `CBOE` no coincide literalmente con "Cboe BZX". Hay que decidir si cuentan como mercado mayor.
2. **`is_fpi` por presencia de formularios no es point-in-time:**
   - **Falsos positivos:** Adams Resources & Energy (un 6-K aislado en 2009 y 112 10-K/10-Q) y Teva (FPI hasta 2017; desde 2018 presenta 10-K, así que en 2019/2022 era emisor doméstico).
   - **Regla propuesta para el universo ex-ante:** usar el tipo del último reporte anual anterior a τ (10-K vs. 20-F/40-F). Además, `40-F` (canadienses MJDS) no está en el conjunto actual.
3. **Fondos/BDC:** 11 de los 19 detectados cotizan hoy en un mercado mayor, y 15 no tenían el flag `811-`/`814-` en sus Form 4. El filtro de mercado y el L2 actual no alcanzan; la evidencia N-54A/N-2 sí.
4. **Cobertura de `filings.recent`:** 1.577 emisores tienen páginas antiguas sin descargar y en 589 la ventana `recent` empieza después de 2019-01-01. Las reglas point-in-time de T3b van a necesitar esas páginas (`filings.files`).
