# T4b — Resultados empíricos del MVP de investigación (piloto in-sample 2019 + 2022)

**Ejecución:** 2026-12-01 17:26 -0300, 100 % offline (socket guard: **0 intentos de red**).

**Comando:** `python -m insider_intel.quant.evaluate`.

**Especificación:** protocolo `03` + `03a` + `03b` + `03c` (SHA-256 `0532b6cb3fb8ed53b8d5c50ceac818e521114fce04f7466572f0fc9fff46739d`). La Enmienda 03c se escribió antes de calcular cualquier retorno.

**Muralla del holdout:** ninguna barra de precios ni factor con fecha ≥ 2023-01-01 se leyó (última barra leída: 2022-12-30). Ningún evento del holdout.

**Estatus inferencial:** según §5.1 del protocolo, `2019 + 2022` es una muestra **piloto** para validar el pipeline. Los p-valores de este informe son diagnósticos, no confirmatorios. Ningún umbral se ajustó tras ver resultados.

**Log de ensayos:** `docs/trials_log.md`, configuración `78fe2d32e4bc2aa3`, N = 16 portafolios brutos.


## 1. Veredicto ejecutivo

1. **Significancia estadística (H1, CTPR 7 factores).** EW H=20: α = -3.5 % anual, t = -0.22, p Holm = 1.0000, EW H=60: α = -4.3 % anual, t = -0.44, p Holm = 1.0000, ADDV H=20: α = +0.8 % anual, t = 0.05, p Holm = 1.0000, ADDV H=60: α = +4.7 % anual, t = 0.43, p Holm = 1.0000. Ninguno de los 4 alfas primarios es distinto de cero a FWER 5 % (Holm).
2. **Información incremental (H2, $M_1$ vs. $M_2$).** Diferencial emparejado 1:1 (cluster − control individual) en BHAR: H=20 -1.67 % (n = 300, p dos vías = 0.2715); H=60 -1.79 % (n = 284, p = 0.4125). Regresión con controles: H20 β = -0.72 %, p = 0.4416, q BH = 0.9851; H60 β = -0.47 %, p = 0.8091, q BH = 0.9851.
3. **Supervivencia tras costos y sesgo de supervivencia.** EW: H=20: Sharpe anual -0.36 / -0.45 / -0.59 / -0.83 (0/20/50/100 bps), DSR bruto 0.01; H=60: Sharpe anual -0.91 / -0.95 / -1.00 / -1.08 (0/20/50/100 bps), DSR bruto 0.00. BHAR medio observado H=20 -0.90 % → escenario 3 (cota extrema) -3.44 %; H=60 -2.30 % → -4.54 %.

Lectura: estos números describen una muestra piloto de dos años no contiguos; ninguno habilita una conclusión de inversión. El detalle está en las secciones 3–8.


## 2. Muestra, censura y calidad de precios

| Conjunto | Eventos | Con barra de entrada | Sin entrada válida | H=1 ok / cens. / trunc. | H=5 | H=20 | H=60 |
|---|---|---|---|---|---|---|---|
| Primarios invertibles | 361 | 359 | 2 | 359 / 0 / 0 | 359 / 0 / 0 | 347 / 12 / 0 | 318 / 41 / 0 |
| S1 Mat. B | 390 | 388 | 2 | 388 / 0 / 0 | 388 / 0 / 0 | 374 / 14 / 0 | 344 / 44 / 0 |
| S2 con precio idéntico | 379 | 377 | 2 | 377 / 0 / 0 | 377 / 0 / 0 | 364 / 13 / 0 | 335 / 42 / 0 |
| S3 ≥ 2 | 834 | 831 | 3 | 831 / 0 / 0 | 830 / 1 / 0 | 807 / 24 / 0 | 737 / 94 / 0 |
| Controles individuales invertibles | 3,020 | 3,016 | 4 | 3016 / 0 / 0 | 3009 / 7 / 0 | 2917 / 99 / 0 | 2678 / 338 / 0 |

- Motivos sin entrada válida: {'no_entry_bar': 6, 'no_price_series': 6, 'no_entry_date_or_holdout': 1}.
- **cens.** = salida en 2023 (muralla del holdout, 03c.2); **trunc.** = la serie termina antes de la salida (posible deslistado intra-ventana; lista en §8).
- Log de calidad de precios (barras < 2023, emisores cargados): 1935 anomalías en 3 emisores — {'adj_close_nonpositive_or_null': 1935}. Las barras con cierre o `Adj Close` no positivos se descartan; una apertura no positiva sólo invalida esa apertura.
- Emisores sin retorno calculable: Avenzo Therapeutics, Inc. (AVZO): no_price_series, 6 eventos; CRESCENT BIOPHARMA, INC. (CBIO): no_entry_bar, 1 eventos; INNOVATE Corp. (VATE): no_entry_bar, 5 eventos; Target Hospitality Corp. (TH): no_entry_date_or_holdout, 1 eventos. `no_entry_date_or_holdout` = evento de diciembre de 2022 cuya entrada cae en 2023 (muralla del holdout).
- Primarios con cierre previo a la entrada que no es la sesión inmediatamente anterior (sin barra ese día): 0.


## 3. Descomposición en tres tramos (eventos primarios invertibles)

Tramo 1 = `adj_close(entry−1) / adj_close(first_tx) − 1`; tramo 2 = `adj_open(entry) / adj_close(entry−1) − 1`; tramo 3 = `adj_close(salida_H) / adj_open(entry) − 1`. BHAR = tramo 3 − retorno compuesto de `mkt_rf + rf` en las mismas sesiones. Sólo el tramo 3 / BHAR es capturable.

| Medida | n | Media | Mediana | Win rate | IC 95 % (bootstrap emisor) | t (emisor × mes) | p |
|---|---|---|---|---|---|---|---|
| Tramo 1 · pre-filing | 359 | +2.84 % | +1.16 % | 58.2 % | [+1.82 %, +3.99 %] | 4.86 | 6.6e-05 |
| Tramo 2 · salto de apertura | 359 | +1.50 % | +0.91 % | 74.7 % | [+1.24 %, +1.77 %] | 6.68 | 8.2e-07 |
| Tramo 3 · deriva H=1 | 359 | +0.73 % | +0.34 % | 55.7 % | [+0.27 %, +1.22 %] | 2.30 | 0.0310 |
| Tramo 3 · deriva H=5 | 359 | +0.35 % | -0.26 % | 47.6 % | [-0.54 %, +1.28 %] | 0.60 | 0.5527 |
| Tramo 3 · deriva H=20 | 347 | -0.64 % | +0.00 % | 49.9 % | [-2.22 %, +0.97 %] | -0.41 | 0.6820 |
| Tramo 3 · deriva H=60 | 318 | -1.16 % | -1.92 % | 46.5 % | [-4.21 %, +2.00 %] | -0.46 | 0.6468 |
| Mercado H=1 | 359 | +0.08 % | +0.08 % | 53.5 % | [-0.08 %, +0.24 %] | 1.38 | 0.1824 |
| Mercado H=5 | 359 | -0.11 % | +0.05 % | 50.4 % | [-0.43 %, +0.19 %] | -0.34 | 0.7364 |
| Mercado H=20 | 347 | +0.26 % | +1.39 % | 57.9 % | [-0.27 %, +0.78 %] | 0.25 | 0.8026 |
| Mercado H=60 | 318 | +1.14 % | +2.73 % | 64.8 % | [+0.40 %, +1.89 %] | 0.70 | 0.4925 |
| **BHAR mercado H=1** | 359 | +0.65 % | +0.36 % | 54.6 % | [+0.20 %, +1.13 %] | 2.20 | 0.0383 |
| **BHAR mercado H=5** | 359 | +0.45 % | -0.48 % | 46.5 % | [-0.36 %, +1.32 %] | 0.95 | 0.3538 |
| **BHAR mercado H=20** | 347 | -0.90 % | -0.68 % | 46.1 % | [-2.40 %, +0.59 %] | -0.91 | 0.3744 |
| **BHAR mercado H=60** | 318 | -2.30 % | -2.55 % | 43.7 % | [-5.40 %, +0.70 %] | -1.42 | 0.1710 |

Identidad multiplicativa verificada por evento (tests) y en datos: 347 primarios con los tres tramos a H=20.

Por año (BHAR, eventos primarios):

| Medida | n | Media | Mediana | Win rate | IC 95 % (bootstrap emisor) | t (emisor × mes) | p |
|---|---|---|---|---|---|---|---|
| 2019 BHAR H=20 | 151 | +0.75 % | -0.42 % | 48.3 % | [-1.21 %, +2.77 %] | 0.44 | 0.6650 |
| 2019 BHAR H=60 | 151 | -4.59 % | -5.32 % | 39.1 % | [-8.61 %, -0.00 %] | -1.74 | 0.1093 |
| 2022 BHAR H=20 | 196 | -2.18 % | -1.03 % | 44.4 % | [-4.33 %, -0.08 %] | -2.14 | 0.0553 |
| 2022 BHAR H=60 | 167 | -0.23 % | -0.76 % | 47.9 % | [-3.93 %, +3.87 %] | -0.14 | 0.8941 |

## 4. CTPR diaria (eventos primarios invertibles)

Exceso diario del portafolio sobre RF. Newey-West HAC con `maxlags = 5` (la regla $\lfloor 4(T/100)^{2/9} \rfloor$ da el valor de la columna *NW regla*). **ADDV** = ponderado por ADDV 60 d con tope 10 % (no hay *value-weighted*: todavía no se ingirió *shares outstanding*). La CTPR mensual definitiva requiere una muestra contigua multi-año (§5.1).

| Pesos | H | Modelo | Días | α diario (bps) | α anual (×252) | t | p | R² | β Mkt | β SMB | β HML | β Mom | β ST_Rev | NW regla |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EW | 20 | capm | 505 | -5.27 | -13.3 % | -0.78 | 0.4326 | 0.44 | 1.10 | — | — | — | — | 5 |
| EW | 20 | ff5 | 505 | -1.13 | -2.8 % | -0.18 | 0.8567 | 0.54 | 0.93 | 1.09 | 0.19 | — | — | 5 |
| EW | 20 | ff5_mom_strev | 505 | -1.39 | -3.5 % | -0.22 | 0.8262 | 0.54 | 0.88 | 0.99 | 0.17 | -0.14 | 0.06 | 5 |
| EW | 60 | capm | 546 | -7.69 | -19.4 % | -1.52 | 0.1277 | 0.69 | 1.13 | — | — | — | — | 5 |
| EW | 60 | ff5 | 546 | -1.65 | -4.2 % | -0.42 | 0.6728 | 0.80 | 1.05 | 1.15 | 0.15 | — | — | 5 |
| EW | 60 | ff5_mom_strev | 546 | -1.71 | -4.3 % | -0.44 | 0.6607 | 0.80 | 1.01 | 1.07 | 0.11 | -0.10 | 0.12 | 5 |
| ADDV | 20 | capm | 505 | -3.70 | -9.3 % | -0.55 | 0.5843 | 0.46 | 1.16 | — | — | — | — | 5 |
| ADDV | 20 | ff5 | 505 | 0.61 | +1.5 % | 0.10 | 0.9222 | 0.56 | 0.98 | 1.08 | 0.19 | — | — | 5 |
| ADDV | 20 | ff5_mom_strev | 505 | 0.30 | +0.8 % | 0.05 | 0.9621 | 0.56 | 0.91 | 0.93 | 0.15 | -0.23 | 0.07 | 5 |
| ADDV | 60 | capm | 546 | -4.44 | -11.2 % | -0.82 | 0.4132 | 0.67 | 1.19 | — | — | — | — | 5 |
| ADDV | 60 | ff5 | 546 | 1.98 | +5.0 % | 0.45 | 0.6493 | 0.77 | 1.08 | 1.07 | 0.15 | — | — | 5 |
| ADDV | 60 | ff5_mom_strev | 546 | 1.86 | +4.7 % | 0.43 | 0.6638 | 0.78 | 1.01 | 0.91 | 0.10 | -0.22 | 0.16 | 5 |

Familia primaria (α de 7 factores, Holm-Bonferroni, FWER 5 %):

| Pesos | H | α anual | t | p crudo | p Holm |
|---|---|---|---|---|---|
| EW | 20 | -3.5 % | -0.22 | 0.8262 | 1.0000 |
| EW | 60 | -4.3 % | -0.44 | 0.6607 | 1.0000 |
| ADDV | 20 | +0.8 % | 0.05 | 0.9621 | 1.0000 |
| ADDV | 60 | +4.7 % | 0.43 | 0.6638 | 1.0000 |

Actividad del portafolio:

| Pesos | H | Eventos con posición | Días con ≥ 1 posición | Días con ≥ 5 | Posiciones promedio |
|---|---|---|---|---|---|
| EW | 20 | 359 | 505 | 407 | 14.0 |
| EW | 60 | 359 | 546 | 504 | 37.2 |
| ADDV | 20 | 359 | 505 | 407 | 14.0 |
| ADDV | 60 | 359 | 546 | 504 | 37.2 |

Costos *round-trip* (mitad al entrar, mitad al salir de cada posición; sin costos de rebalanceo). Retorno anual = media diaria × 252; DSR con N = 16 y V[SR] = 1.98e-03 entre portafolios brutos.

| Pesos | H | Costo (bps) | Retorno anual | Retorno acumulado (días activos) | Sharpe anual | α 7F anual neto | t α | DSR |
|---|---|---|---|---|---|---|---|---|
| EW | 20 | 0 | -9.9 % | -26.4 % | -0.36 | -3.5 % | -0.22 | 0.01 |
| EW | 20 | 20 | -13.0 % | -30.8 % | -0.45 | -6.6 % | -0.41 | 0.01 |
| EW | 20 | 50 | -17.6 % | -36.9 % | -0.59 | -11.3 % | -0.71 | 0.00 |
| EW | 20 | 100 | -25.3 % | -46.0 % | -0.83 | -19.0 % | -1.20 | 0.00 |
| EW | 60 | 0 | -29.2 % | -53.3 % | -0.91 | -4.3 % | -0.44 | 0.00 |
| EW | 60 | 20 | -30.4 % | -54.5 % | -0.95 | -5.4 % | -0.55 | 0.00 |
| EW | 60 | 50 | -32.1 % | -56.2 % | -1.00 | -7.1 % | -0.73 | 0.00 |
| EW | 60 | 100 | -35.0 % | -58.8 % | -1.08 | -10.0 % | -1.02 | 0.00 |
| ADDV | 20 | 0 | -5.8 % | -20.9 % | -0.23 | +0.8 % | 0.05 | 0.02 |
| ADDV | 20 | 20 | -9.0 % | -25.6 % | -0.32 | -2.4 % | -0.15 | 0.01 |
| ADDV | 20 | 50 | -13.6 % | -32.3 % | -0.46 | -7.0 % | -0.44 | 0.01 |
| ADDV | 20 | 100 | -21.4 % | -42.0 % | -0.68 | -14.9 % | -0.94 | 0.00 |
| ADDV | 60 | 0 | -21.7 % | -46.1 % | -0.65 | +4.7 % | 0.43 | 0.00 |
| ADDV | 60 | 20 | -22.9 % | -47.4 % | -0.68 | +3.5 % | 0.33 | 0.00 |
| ADDV | 60 | 50 | -24.6 % | -49.4 % | -0.73 | +1.8 % | 0.17 | 0.00 |
| ADDV | 60 | 100 | -27.5 % | -52.5 % | -0.81 | -1.0 % | -0.10 | 0.00 |

## 5. Información incremental: $M_1$ (clusters) vs. $M_2$ (compras individuales)

- Controles `individual_control` invertibles: 3020. Excluidos por ventana con ≥ 2 unidades económicas a ±30 sesiones: 909. **$M_2$ limpio: 2111.**
- Emisores con alguna ventana de 7 días con ≥ 2 unidades (filas elegibles, estado final post-4/A): 1475.
- Emparejamiento óptimo sin reemplazo dentro del trimestre de `entry_date`, caliper 0,25 DE por variable: **1:1 → 325 de 361** clusters emparejados; 1:3 → 167 con 3 controles y 290 con al menos 1.

Balance de covariables (diferencia de medias estandarizada; |SMD| < 0,1 se considera balanceado):

| Variable | Media clusters (todos) | Media $M_2$ (todos) | SMD antes | Media clusters (emparejados) | Media controles (emparejados) | SMD después (1:1) |
|---|---|---|---|---|---|---|
| log_total_usd | 13.012 | 11.950 | 0.735 | 12.822 | 12.772 | 0.050 |
| log_addv | 16.113 | 16.559 | -0.234 | 16.052 | 16.075 | -0.013 |
| prior_ret_20d | -0.088 | -0.047 | -0.200 | -0.090 | -0.049 | -0.201 |
| prior_ret_60d | -0.178 | -0.079 | -0.406 | -0.184 | -0.096 | -0.368 |
| vol_60d | 0.038 | 0.030 | 0.390 | 0.038 | 0.032 | 0.286 |

Diferencial emparejado de BHAR (cluster − media de sus controles):

| Matching | H | Pares | BHAR cluster | BHAR control | Diferencia media | Diferencia mediana | t (dos vías) | p | p Wilcoxon | p permutación |
|---|---|---|---|---|---|---|---|---|---|---|
| 1:1 | 1 | 323 | +0.62 % | +0.66 % | -0.04 % | -0.28 % | -0.11 | 0.9157 | 0.6318 | 0.8928 |
| 1:1 | 5 | 322 | +0.39 % | +1.06 % | -0.66 % | -1.11 % | -1.22 | 0.2346 | 0.0862 | 0.2688 |
| 1:1 | 20 | 300 | -1.08 % | +0.59 % | -1.67 % | -2.20 % | -1.13 | 0.2715 | 0.1280 | 0.0993 |
| 1:1 | 60 | 284 | -1.60 % | +0.20 % | -1.79 % | -1.55 % | -0.84 | 0.4125 | 0.3638 | 0.3619 |
| 1:3 | 1 | 289 | +0.80 % | +0.38 % | +0.42 % | +0.06 % | 1.27 | 0.2153 | 0.3124 | 0.1509 |
| 1:3 | 5 | 289 | +0.66 % | +0.54 % | +0.12 % | -0.70 % | 0.23 | 0.8164 | 0.3302 | 0.8377 |
| 1:3 | 20 | 276 | -0.51 % | +0.00 % | -0.51 % | -0.98 % | -0.49 | 0.6291 | 0.3091 | 0.6072 |
| 1:3 | 60 | 256 | -1.39 % | -0.69 % | -0.70 % | -0.30 % | -0.42 | 0.6776 | 0.5064 | 0.6994 |

Regresión de sección cruzada sobre clusters + $M_2$ limpio (`bhar_mkt_H ~ is_cluster + log(total_usd) + log(addv_60d) + prior_ret_20d + prior_ret_60d + vol_60d + year_2022`), errores agrupados emisor × año-mes:

| Variable dependiente | Especificación | n | Emisores | Meses | β is_cluster | EE dos vías | EE MCO ingenuo | t | p |
|---|---|---|---|---|---|---|---|---|---|
| bhar_mkt_20 | dummy de año | 2,379 | 1,391 | 24 | -0.72 % | +0.92 % | +0.71 % | -0.78 | 0.4416 |
| bhar_mkt_20 | efectos fijos de mes | 2,379 | 1,391 | 24 | -0.84 % | +0.93 % | +0.71 % | -0.91 | 0.3722 |
| bhar_mkt_60 | dummy de año | 2,186 | 1,319 | 22 | -0.47 % | +1.90 % | +1.45 % | -0.24 | 0.8091 |
| bhar_mkt_60 | efectos fijos de mes | 2,186 | 1,319 | 22 | -0.63 % | +1.92 % | +1.44 % | -0.33 | 0.7458 |

## 6. Sensibilidades pre-registradas y multiple testing

Familia secundaria (§5.3, 10 tests) con Benjamini-Hochberg. Precio ≥ US$ 5 y estabilidad por año quedan **fuera de la familia** (03c.5): se muestran con p crudo y un q de familia extendida sólo informativo.

| Test | Familia | Método | n | Estimación | t | p crudo | q BH (familia) | q BH extendida |
|---|---|---|---|---|---|---|---|---|
| H2_is_cluster_H20 | secondary | BHAR regression, 2-way clustered | 2,379 | -0.72 % | -0.78 | 0.4416 | 0.9851 | 0.9851 |
| H3_c_level_vs_directors_H20 | secondary | BHAR regression within M1, 2-way | 327 | +0.22 % | 0.16 | 0.8774 | 0.9851 | 0.9851 |
| H2_is_cluster_H60 | secondary | BHAR regression, 2-way clustered | 2,186 | -0.47 % | -0.24 | 0.8091 | 0.9851 | 0.9851 |
| H3_c_level_vs_directors_H60 | secondary | BHAR regression within M1, 2-way | 300 | +0.06 % | 0.02 | 0.9842 | 0.9851 | 0.9851 |
| s1_mat_b_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 388 | +2.13 % | 0.13 | 0.8964 | 0.9851 | 0.9851 |
| s1_mat_b_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 388 | -3.39 % | -0.29 | 0.7705 | 0.9851 | 0.9851 |
| s2_with_identical_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 377 | +1.39 % | 0.09 | 0.9313 | 0.9851 | 0.9851 |
| s2_with_identical_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 377 | -7.79 % | -0.74 | 0.4572 | 0.9851 | 0.9851 |
| s3_2plus_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 831 | -0.21 % | -0.02 | 0.9851 | 0.9851 | 0.9851 |
| s3_2plus_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 831 | +9.33 % | 0.76 | 0.4456 | 0.9851 | 0.9851 |
| price_ge_5_alpha7f_EW_H20 | outside | CTPR EW 7F, NW(5) | 303 | +5.21 % | 0.40 | 0.6924 | — | 0.9851 |
| price_ge_5_alpha7f_EW_H60 | outside | CTPR EW 7F, NW(5) | 303 | -5.13 % | -0.53 | 0.5944 | — | 0.9851 |
| year_2022_minus_2019_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 347 | -2.93 % | -1.51 | 0.1442 | — | 0.9851 |
| year_2022_minus_2019_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 318 | +4.35 % | 1.41 | 0.1741 | — | 0.9851 |

Estimación: β de la regresión (H2, H3, año) o α anual de 7 factores (CTPR).


BHAR descriptivo y α CTPR EW (7 factores) por conjunto:

| Conjunto | Eventos | BHAR H=20 | t | α 7F EW H=20 | t α | BHAR H=60 | t | α 7F EW H=60 | t α |
|---|---|---|---|---|---|---|---|---|---|
| Primario | 361 | -0.90 % | -0.91 | -3.5 % | -0.22 | -2.30 % | -1.42 | -4.3 % | -0.44 |
| ≥ 1 C-level | 278 | -1.12 % | -0.97 | — | — | -2.86 % | -1.51 | — | — |
| Sólo directores | 63 | -1.13 % | -0.74 | — | — | -1.80 % | -0.68 | — | — |
| Precio ≥ US$ 5 | 304 | -0.65 % | -0.96 | +5.2 % | 0.40 | -1.82 % | -0.94 | -5.1 % | -0.53 |
| S1 Mat. B | 390 | -0.44 % | -0.34 | +2.1 % | 0.13 | -2.25 % | -1.45 | -3.4 % | -0.29 |
| S2 con idéntico | 379 | -0.81 % | -0.86 | +1.4 % | 0.09 | -2.10 % | -1.31 | -7.8 % | -0.74 |
| S3 ≥ 2 unidades | 834 | -0.21 % | -0.28 | -0.2 % | -0.02 | -1.11 % | -0.94 | +9.3 % | 0.76 |
| 2019 | 152 | +0.75 % | 0.44 | +34.2 % | 1.55 | -4.59 % | -1.74 | +5.1 % | 0.43 |
| 2022 | 209 | -2.18 % | -2.14 | -37.5 % | -1.80 | -0.23 % | -0.14 | -17.6 % | -1.08 |

## 7. Cotas de sesgo de supervivencia (Shumway refinado)

Eventos primarios sin precio ejecutable: **212**. Con precio promedio declarado en el Form 4 ≥ US$ 2: **171**. Tasa empírica de aprobación de ADDV entre admisibles con precio ≥ US$ 2: 361 / 398 = 0.907.

| Grupo (distancia entrada → `terminal_event_date`) | Eventos | Precio Form 4 ≥ US$ 2 | Invertibles estimados |
|---|---|---|---|
| near_non_ma | 0 | 0 | 0.0 |
| near_ma | 2 | 2 | 1.8 |
| late_non_ma | 77 | 52 | 47.2 |
| late_ma | 133 | 117 | 106.1 |
| unknown_timing | 0 | 0 | 0.0 |

`near` = salida ≤ 180 días después de `entry_date`; `late` = > 180 días (fuera de la ventana de 60 sesiones); `unknown_timing` = sin fecha terminal o anterior a la entrada. M&A = formularios de fusión/OPA en [−180, +60] días de la salida; no-M&A = salida sin esos formularios (no es quiebra confirmada).

**Lectura de la tabla:** 210 de 212 eventos faltantes salen del mercado más de 180 días después de la entrada. Durante su ventana de 60 sesiones cotizaban normalmente: faltan porque `yfinance` sólo cubre tickers vigentes, no por un deslistado dentro de la ventana. Imputarles −30 % (S2, S3) es por eso una cota de estrés, no una estimación del retorno de deslistado. Como no hay eventos cercanos sin M&A, S3 coincide con S2.

| H | Escenario | Observados | Imputados (efectivos) | BHAR medio | Cambio vs. observados |
|---|---|---|---|---|---|
| 20 | s0_observed_only | 347 | 0.0 | -0.90 % | +0.00 % |
| 20 | s1_conservative | 347 | 155.1 | -2.15 % | -1.25 % |
| 20 | s1b_conservative_late0 | 347 | 155.1 | -0.62 % | +0.28 % |
| 20 | s2_shumway_all_non_ma | 347 | 155.1 | -3.44 % | -2.54 % |
| 20 | s3_extreme_lower | 347 | 155.1 | -3.44 % | -2.54 % |
| 60 | s0_observed_only | 318 | 0.0 | -2.30 % | +0.00 % |
| 60 | s1_conservative | 318 | 155.1 | -3.17 % | -0.87 % |
| 60 | s1b_conservative_late0 | 318 | 155.1 | -1.55 % | +0.75 % |
| 60 | s2_shumway_all_non_ma | 318 | 155.1 | -4.54 % | -2.24 % |
| 60 | s3_extreme_lower | 318 | 155.1 | -4.54 % | -2.24 % |

Imputaciones: S1 cercanos sin M&A −30 %, M&A 0 %, tardíos −5 % (S1b: tardíos 0 %); S2 todo no-M&A −30 %, M&A 0 %; S3 cercanos sin M&A −100 %, tardíos no-M&A −30 %, M&A 0 %. `unknown_timing` sigue a los tardíos.


## 8. Eventos con serie truncada antes de H (posible deslistado intra-ventana)

Ninguno.


## 9. ¿Justifica esto ampliar el backfill in-sample a 2016–2022?

Diagnóstico de potencia con los errores estándar observados (efecto mínimo detectable al 5 % bilateral con 80 % de potencia ≈ 2,8 × EE; con 7 años en lugar de 2 el EE se reduce aproximadamente en $\sqrt{3{,}5} \approx 1{,}87$):

| Estadístico | Estimación | EE | MDE actual | MDE proyectado 2016–2022 |
|---|---|---|---|---|
| BHAR H=20 (evento) | -0.90 % | +1.00 % | +2.79 % | +1.49 % |
| BHAR H=60 (evento) | -2.30 % | +1.62 % | +4.55 % | +2.43 % |
| α 7F EW H=20 (anual) | -3.5 % | +16.0 % | +44.8 % | +23.9 % |

Puntos factuales para la decisión:

- El protocolo (§5.1) ya exige una serie contigua multi-año para la inferencia CTPR; este piloto no la reemplaza.
- Dos años no contiguos dan una serie diaria corta y una sola realización de cada régimen de mercado (2019 alcista y el primer trimestre de 2020 dentro de las salidas de H=60; 2022 bajista). La estabilidad por año (§6) es la única evidencia de heterogeneidad temporal disponible.
- La ampliación no requiere tocar el holdout ni cambiar reglas: reusa el parser `v3` congelado, el motor T4a y esta evaluación T4b tal cual.
- Antes de tocar 2023–2026 deberían cerrarse: (i) la serie in-sample contigua, (ii) la capitalización point-in-time (VW y matching completo de §5.2) y (iii) la revisión de este piloto. Ninguno de estos pasos usa datos del holdout.


## 10. Archivos

- Código: `src/insider_intel/quant/{returns,ctpr,incremental,sensitivities,survival_bounds,inference,evaluate}.py`.
- Tests: `tests/test_quant_t4b.py`.
- Tablas: `data/processed/quant/results/` (`event_returns`, `price_quality_log`, `ctpr_regressions`, `ctpr_costs`, `ctpr_daily_portfolios`, `controls_m2`, `matches_1to1`, `matches_1to3`, `balance_1to1`, `matched_differential_1to1`, `incremental_regressions`, `sensitivities_bh`, `survival_missing_events`, `survival_bounds`, `truncated_events` `.parquet`, y `run.json`).
