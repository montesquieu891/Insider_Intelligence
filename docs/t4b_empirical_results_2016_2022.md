# T4b — Resultados empíricos in-sample contiguos 2016–2022

**Ejecución:** 2026-12-02 13:52 -0300, 100 % offline (socket guard: **0 intentos de red**).

**Comando:** `python -m insider_intel.quant.evaluate --quarters 2016q1 … 2022q4 --events-dir data/processed/quant/is_2016_2022` (28 trimestres).

**Especificación:** protocolo `03` + `03a` + `03b` + `03c` (SHA-256 `0532b6cb3fb8ed53b8d5c50ceac818e521114fce04f7466572f0fc9fff46739d`) + Enmienda 03d (`docs/03d_amendment_insample_2016_2022.md`, SHA-256 `fd9592ddd3c5d587b9b46ab4833c40b683d42596670a2b9d7715a171972af84c`), escrita y commiteada antes de calcular cualquier retorno de la muestra ampliada.

**Muralla del holdout:** ninguna barra de precios ni factor con fecha ≥ 2023-01-01 se leyó (última barra leída: 2022-12-30). Ningún evento del holdout.

**Estatus inferencial (03d.1):** `2016–2022` es la serie in-sample contigua que exige §5.1. La especificación sigue siendo la de 03c (ponderación ADDV en lugar de VW, emparejamiento sin capitalización), así que estos resultados son la inferencia in-sample **con la especificación 03c**, no la especificación completa de §5.2. Ningún umbral se ajustó tras ver resultados; el holdout 2023–2026 no se tocó.

**Log de ensayos:** `docs/trials_log.md`, configuración `56018a024ef7d9fd`, N = 26 portafolios brutos.


## 1. Veredicto ejecutivo

1. **Significancia estadística (H1, CTPR 7 factores).** EW H=20: α = +9.9 % anual, t = 1.20, p Holm = 0.9140, EW H=60: α = +5.0 % anual, t = 1.01, p Holm = 0.9140, ADDV H=20: α = +9.4 % anual, t = 1.13, p Holm = 0.9140, ADDV H=60: α = +3.1 % anual, t = 0.59, p Holm = 0.9140. Ninguno de los 4 alfas primarios es distinto de cero a FWER 5 % (Holm).
2. **Información incremental (H2, $M_1$ vs. $M_2$).** Diferencial emparejado 1:1 (cluster − control individual) en BHAR: H=20 +0.09 % (n = 916, p dos vías = 0.9100); H=60 +0.64 % (n = 900, p = 0.7351). Regresión con controles: H20 β = -0.43 %, p = 0.6054, q BH = 0.6054; H60 β = +1.26 %, p = 0.3233, q BH = 0.4618.
3. **Supervivencia tras costos y sesgo de supervivencia.** EW: H=20: Sharpe anual 0.61 / 0.53 / 0.40 / 0.19 (0/20/50/100 bps), DSR bruto 0.00; H=60: Sharpe anual 0.63 / 0.60 / 0.55 / 0.47 (0/20/50/100 bps), DSR bruto 0.00. BHAR medio observado H=20 +0.61 % → escenario 3 (cota extrema) -2.70 %; H=60 +3.56 % → -0.97 %.

Lectura: resultados in-sample 2016–2022; el holdout sigue cerrado, así que ninguno habilita por sí solo una conclusión de inversión. El detalle está en las secciones 3–8.


## 2. Muestra, censura y calidad de precios

| Conjunto | Eventos | Con barra de entrada | Sin entrada válida | H=1 ok / cens. / trunc. | H=5 | H=20 | H=60 |
|---|---|---|---|---|---|---|---|
| Primarios invertibles | 1,082 | 1,079 | 3 | 1079 / 0 / 0 | 1079 / 0 / 0 | 1067 / 12 / 0 | 1038 / 41 / 0 |
| S1 Mat. B | 1,184 | 1,181 | 3 | 1181 / 0 / 0 | 1181 / 0 / 0 | 1167 / 14 / 0 | 1137 / 44 / 0 |
| S2 con precio idéntico | 1,137 | 1,134 | 3 | 1134 / 0 / 0 | 1134 / 0 / 0 | 1121 / 13 / 0 | 1092 / 42 / 0 |
| S3 ≥ 2 | 2,656 | 2,652 | 4 | 2652 / 0 / 0 | 2651 / 1 / 0 | 2628 / 24 / 0 | 2558 / 94 / 0 |
| Controles individuales invertibles | 9,650 | 9,643 | 7 | 9643 / 0 / 0 | 9637 / 6 / 0 | 9545 / 98 / 0 | 9307 / 336 / 0 |

- Motivos sin entrada válida: {'no_entry_bar': 13, 'no_price_series': 6, 'no_entry_date_or_holdout': 1}.
- **cens.** = salida en 2023 (muralla del holdout, 03c.2); **trunc.** = la serie termina antes de la salida (posible deslistado intra-ventana; lista en §8).
- Log de calidad de precios (barras < 2023, emisores cargados): 3449 anomalías en 3 emisores — {'adj_close_nonpositive_or_null': 3449}. Las barras con cierre o `Adj Close` no positivos se descartan; una apertura no positiva sólo invalida esa apertura.
- Emisores sin retorno calculable: Avenzo Therapeutics, Inc. (AVZO): no_price_series, 6 eventos; CRESCENT BIOPHARMA, INC. (CBIO): no_entry_bar, 2 eventos; INNOVATE Corp. (VATE): no_entry_bar, 11 eventos; Target Hospitality Corp. (TH): no_entry_date_or_holdout, 1 eventos. `no_entry_date_or_holdout` = evento de diciembre de 2022 cuya entrada cae en 2023 (muralla del holdout).
- Primarios con cierre previo a la entrada que no es la sesión inmediatamente anterior (sin barra ese día): 0.


## 3. Descomposición en tres tramos (eventos primarios invertibles)

Tramo 1 = `adj_close(entry−1) / adj_close(first_tx) − 1`; tramo 2 = `adj_open(entry) / adj_close(entry−1) − 1`; tramo 3 = `adj_close(salida_H) / adj_open(entry) − 1`. BHAR = tramo 3 − retorno compuesto de `mkt_rf + rf` en las mismas sesiones. Sólo el tramo 3 / BHAR es capturable.

| Medida | n | Media | Mediana | Win rate | IC 95 % (bootstrap emisor) | t (emisor × mes) | p |
|---|---|---|---|---|---|---|---|
| Tramo 1 · pre-filing | 1,079 | +0.64 % | +0.17 % | 51.1 % | [-0.07 %, +1.33 %] | 0.44 | 0.6603 |
| Tramo 2 · salto de apertura | 1,079 | +1.10 % | +0.83 % | 73.6 % | [+0.89 %, +1.31 %] | 4.25 | 5.7e-05 |
| Tramo 3 · deriva H=1 | 1,079 | +0.48 % | +0.20 % | 52.1 % | [+0.19 %, +0.79 %] | 2.53 | 0.0134 |
| Tramo 3 · deriva H=5 | 1,079 | +0.40 % | +0.00 % | 49.9 % | [-0.40 %, +1.29 %] | 0.62 | 0.5361 |
| Tramo 3 · deriva H=20 | 1,067 | +2.02 % | +1.70 % | 57.2 % | [+0.79 %, +3.37 %] | 1.72 | 0.0888 |
| Tramo 3 · deriva H=60 | 1,038 | +9.72 % | +6.05 % | 61.6 % | [+7.29 %, +12.11 %] | 1.94 | 0.0558 |
| Mercado H=1 | 1,079 | -0.23 % | +0.01 % | 50.6 % | [-0.41 %, -0.06 %] | -0.97 | 0.3339 |
| Mercado H=5 | 1,079 | -0.56 % | +0.24 % | 53.0 % | [-0.83 %, -0.30 %] | -0.81 | 0.4211 |
| Mercado H=20 | 1,067 | +1.41 % | +1.80 % | 65.7 % | [+0.96 %, +1.84 %] | 1.67 | 0.0986 |
| Mercado H=60 | 1,038 | +6.16 % | +5.11 % | 76.6 % | [+5.58 %, +6.79 %] | 2.35 | 0.0213 |
| **BHAR mercado H=1** | 1,079 | +0.71 % | +0.32 % | 54.5 % | [+0.41 %, +1.01 %] | 4.21 | 6.5e-05 |
| **BHAR mercado H=5** | 1,079 | +0.96 % | +0.10 % | 50.9 % | [+0.23 %, +1.75 %] | 2.44 | 0.0167 |
| **BHAR mercado H=20** | 1,067 | +0.61 % | -0.01 % | 50.0 % | [-0.43 %, +1.77 %] | 0.74 | 0.4585 |
| **BHAR mercado H=60** | 1,038 | +3.56 % | +0.31 % | 51.5 % | [+1.40 %, +5.69 %] | 1.43 | 0.1562 |

Identidad multiplicativa verificada por evento (tests) y en datos: 1067 primarios con los tres tramos a H=20.

Por año (BHAR, eventos primarios):

| Medida | n | Media | Mediana | Win rate | IC 95 % (bootstrap emisor) | t (emisor × mes) | p |
|---|---|---|---|---|---|---|---|
| 2016 BHAR H=20 | 100 | +4.91 % | +2.00 % | 66.0 % | [+2.18 %, +7.98 %] | 2.84 | 0.0161 |
| 2016 BHAR H=60 | 100 | +8.46 % | +2.73 % | 64.0 % | [+3.94 %, +13.73 %] | 2.54 | 0.0275 |
| 2017 BHAR H=20 | 96 | +1.66 % | +0.72 % | 54.2 % | [-0.43 %, +3.89 %] | 1.12 | 0.2871 |
| 2017 BHAR H=60 | 96 | +1.14 % | +0.71 % | 52.1 % | [-3.33 %, +5.62 %] | 0.68 | 0.5091 |
| 2018 BHAR H=20 | 140 | +1.03 % | +1.20 % | 54.3 % | [-0.47 %, +2.57 %] | 0.72 | 0.4836 |
| 2018 BHAR H=60 | 140 | +2.63 % | +2.89 % | 57.9 % | [-0.72 %, +5.97 %] | 1.18 | 0.2639 |
| 2019 BHAR H=20 | 152 | +0.73 % | -0.44 % | 48.0 % | [-1.21 %, +2.70 %] | 0.44 | 0.6711 |
| 2019 BHAR H=60 | 152 | -4.56 % | -5.04 % | 38.8 % | [-8.54 %, -0.00 %] | -1.74 | 0.1093 |
| 2020 BHAR H=20 | 263 | +0.13 % | -1.65 % | 44.5 % | [-3.15 %, +3.63 %] | 0.05 | 0.9589 |
| 2020 BHAR H=60 | 263 | +12.56 % | +3.90 % | 56.3 % | [+6.71 %, +18.81 %] | 2.80 | 0.0188 |
| 2021 BHAR H=20 | 120 | +1.18 % | +0.11 % | 51.7 % | [-1.43 %, +4.02 %] | 0.52 | 0.6159 |
| 2021 BHAR H=60 | 120 | -1.63 % | -2.88 % | 44.2 % | [-6.61 %, +4.03 %] | -0.56 | 0.5856 |
| 2022 BHAR H=20 | 196 | -2.18 % | -1.03 % | 44.4 % | [-4.33 %, -0.08 %] | -2.14 | 0.0553 |
| 2022 BHAR H=60 | 167 | -0.23 % | -0.76 % | 47.9 % | [-3.93 %, +3.87 %] | -0.14 | 0.8941 |

## 4. CTPR diaria (eventos primarios invertibles)

Exceso diario del portafolio sobre RF. Newey-West HAC con `maxlags = 5` (la regla $\lfloor 4(T/100)^{2/9} \rfloor$ da el valor de la columna *NW regla*). **ADDV** = ponderado por ADDV 60 d con tope 10 % (no hay *value-weighted*: todavía no se ingirió *shares outstanding*).

| Pesos | H | Modelo | Días | α diario (bps) | α anual (×252) | t | p | R² | β Mkt | β SMB | β HML | β Mom | β ST_Rev | NW regla |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EW | 20 | capm | 1,722 | 3.28 | +8.3 % | 0.85 | 0.3937 | 0.43 | 1.18 | — | — | — | — | 7 |
| EW | 20 | ff5 | 1,722 | 4.82 | +12.1 % | 1.48 | 0.1396 | 0.57 | 1.01 | 0.99 | 0.42 | — | — | 7 |
| EW | 20 | ff5_mom_strev | 1,722 | 3.92 | +9.9 % | 1.20 | 0.2285 | 0.59 | 0.94 | 0.89 | 0.24 | -0.24 | 0.22 | 7 |
| EW | 60 | capm | 1,753 | 1.61 | +4.1 % | 0.58 | 0.5612 | 0.59 | 1.18 | — | — | — | — | 7 |
| EW | 60 | ff5 | 1,753 | 2.86 | +7.2 % | 1.39 | 0.1655 | 0.79 | 1.04 | 0.97 | 0.46 | — | — | 7 |
| EW | 60 | ff5_mom_strev | 1,753 | 2.00 | +5.0 % | 1.01 | 0.3134 | 0.82 | 0.97 | 0.87 | 0.26 | -0.25 | 0.24 | 7 |
| ADDV | 20 | capm | 1,722 | 3.10 | +7.8 % | 0.80 | 0.4224 | 0.44 | 1.21 | — | — | — | — | 7 |
| ADDV | 20 | ff5 | 1,722 | 4.72 | +11.9 % | 1.43 | 0.1532 | 0.57 | 1.05 | 0.95 | 0.43 | — | — | 7 |
| ADDV | 20 | ff5_mom_strev | 1,722 | 3.71 | +9.4 % | 1.13 | 0.2591 | 0.59 | 0.97 | 0.84 | 0.21 | -0.29 | 0.25 | 7 |
| ADDV | 60 | capm | 1,753 | 0.79 | +2.0 % | 0.28 | 0.7796 | 0.59 | 1.23 | — | — | — | — | 7 |
| ADDV | 60 | ff5 | 1,753 | 2.30 | +5.8 % | 1.04 | 0.2986 | 0.75 | 1.09 | 0.85 | 0.45 | — | — | 7 |
| ADDV | 60 | ff5_mom_strev | 1,753 | 1.23 | +3.1 % | 0.59 | 0.5522 | 0.80 | 1.00 | 0.71 | 0.20 | -0.33 | 0.30 | 7 |

Familia primaria (α de 7 factores, Holm-Bonferroni, FWER 5 %):

| Pesos | H | α anual | t | p crudo | p Holm |
|---|---|---|---|---|---|
| EW | 20 | +9.9 % | 1.20 | 0.2285 | 0.9140 |
| EW | 60 | +5.0 % | 1.01 | 0.3134 | 0.9140 |
| ADDV | 20 | +9.4 % | 1.13 | 0.2591 | 0.9140 |
| ADDV | 60 | +3.1 % | 0.59 | 0.5522 | 0.9140 |

Actividad del portafolio:

| Pesos | H | Eventos con posición | Días con ≥ 1 posición | Días con ≥ 5 | Posiciones promedio |
|---|---|---|---|---|---|
| EW | 20 | 1,079 | 1,722 | 1,280 | 12.5 |
| EW | 60 | 1,079 | 1,753 | 1,742 | 36.2 |
| ADDV | 20 | 1,079 | 1,722 | 1,280 | 12.5 |
| ADDV | 60 | 1,079 | 1,753 | 1,742 | 36.2 |

Costos *round-trip* (mitad al entrar, mitad al salir de cada posición; sin costos de rebalanceo). Retorno anual = media diaria × 252; DSR con N = 26 y V[SR] = 2.65e-03 entre portafolios brutos.

| Pesos | H | Costo (bps) | Retorno anual | Retorno acumulado (días activos) | Sharpe anual | α 7F anual neto | t α | DSR |
|---|---|---|---|---|---|---|---|---|
| EW | 20 | 0 | +22.8 % | +209.9 % | 0.61 | +9.9 % | 1.20 | 0.00 |
| EW | 20 | 20 | +19.8 % | +152.4 % | 0.53 | +6.9 % | 0.84 | 0.00 |
| EW | 20 | 50 | +15.3 % | +85.4 % | 0.40 | +2.3 % | 0.29 | 0.00 |
| EW | 20 | 100 | +7.8 % | +10.9 % | 0.19 | -5.2 % | -0.64 | 0.00 |
| EW | 60 | 0 | +20.1 % | +193.0 % | 0.63 | +5.0 % | 1.01 | 0.00 |
| EW | 60 | 20 | +19.2 % | +174.1 % | 0.60 | +4.1 % | 0.82 | 0.00 |
| EW | 60 | 50 | +17.7 % | +148.1 % | 0.55 | +2.6 % | 0.53 | 0.00 |
| EW | 60 | 100 | +15.3 % | +110.0 % | 0.47 | +0.2 % | 0.05 | 0.00 |
| ADDV | 20 | 0 | +22.7 % | +203.3 % | 0.60 | +9.4 % | 1.13 | 0.00 |
| ADDV | 20 | 20 | +19.7 % | +147.0 % | 0.52 | +6.3 % | 0.77 | 0.00 |
| ADDV | 20 | 50 | +15.2 % | +81.4 % | 0.39 | +1.8 % | 0.22 | 0.00 |
| ADDV | 20 | 100 | +7.7 % | +8.5 % | 0.18 | -5.7 % | -0.70 | 0.00 |
| ADDV | 60 | 0 | +18.7 % | +158.9 % | 0.56 | +3.1 % | 0.59 | 0.00 |
| ADDV | 60 | 20 | +17.8 % | +142.1 % | 0.53 | +2.1 % | 0.41 | 0.00 |
| ADDV | 60 | 50 | +16.3 % | +118.9 % | 0.48 | +0.7 % | 0.13 | 0.00 |
| ADDV | 60 | 100 | +13.9 % | +85.0 % | 0.41 | -1.8 % | -0.34 | 0.00 |

## 5. Información incremental: $M_1$ (clusters) vs. $M_2$ (compras individuales)

- Controles `individual_control` invertibles: 9650. Excluidos por ventana con ≥ 2 unidades económicas a ±30 sesiones: 2895. **$M_2$ limpio: 6755.**
- Emisores con alguna ventana de 7 días con ≥ 2 unidades (filas elegibles, estado final post-4/A): 3035.
- Emparejamiento óptimo sin reemplazo dentro del trimestre de `entry_date`, caliper 0,25 DE por variable: **1:1 → 943 de 1082** clusters emparejados; 1:3 → 444 con 3 controles y 835 con al menos 1.

Balance de covariables (diferencia de medias estandarizada; |SMD| < 0,1 se considera balanceado):

| Variable | Media clusters (todos) | Media $M_2$ (todos) | SMD antes | Media clusters (emparejados) | Media controles (emparejados) | SMD después (1:1) |
|---|---|---|---|---|---|---|
| log_total_usd | 12.908 | 11.836 | 0.752 | 12.709 | 12.665 | 0.043 |
| log_addv | 16.153 | 16.600 | -0.238 | 16.116 | 16.136 | -0.011 |
| prior_ret_20d | -0.119 | 0.009 | -0.058 | -0.117 | -0.056 | -0.279 |
| prior_ret_60d | -0.167 | -0.023 | -0.269 | -0.165 | -0.081 | -0.297 |
| vol_60d | 0.037 | 0.034 | 0.011 | 0.037 | 0.031 | 0.276 |

Diferencial emparejado de BHAR (cluster − media de sus controles):

| Matching | H | Pares | BHAR cluster | BHAR control | Diferencia media | Diferencia mediana | t (dos vías) | p | p Wilcoxon | p permutación |
|---|---|---|---|---|---|---|---|---|---|---|
| 1:1 | 1 | 939 | +0.71 % | +0.70 % | +0.01 % | -0.04 % | 0.04 | 0.9691 | 0.7987 | 0.9724 |
| 1:1 | 5 | 938 | +0.81 % | +0.75 % | +0.06 % | -0.54 % | 0.13 | 0.8991 | 0.3181 | 0.9045 |
| 1:1 | 20 | 916 | +0.81 % | +0.71 % | +0.09 % | +0.16 % | 0.11 | 0.9100 | 0.8430 | 0.8938 |
| 1:1 | 60 | 900 | +3.54 % | +2.90 % | +0.64 % | -0.93 % | 0.34 | 0.7351 | 0.8777 | 0.6224 |
| 1:3 | 1 | 832 | +0.73 % | +0.55 % | +0.18 % | +0.04 % | 0.98 | 0.3282 | 0.6185 | 0.3591 |
| 1:3 | 5 | 832 | +0.60 % | +0.59 % | +0.01 % | -0.53 % | 0.03 | 0.9733 | 0.2801 | 0.9741 |
| 1:3 | 20 | 819 | +0.57 % | +0.43 % | +0.14 % | +0.55 % | 0.21 | 0.8346 | 0.8727 | 0.8220 |
| 1:3 | 60 | 799 | +2.49 % | +2.27 % | +0.22 % | -0.03 % | 0.17 | 0.8627 | 0.4255 | 0.8505 |

Regresión de sección cruzada sobre clusters + $M_2$ limpio (`bhar_mkt_H ~ is_cluster + log(total_usd) + log(addv_60d) + prior_ret_20d + prior_ret_60d + vol_60d + year_2017 + year_2018 + year_2019 + year_2020 + year_2021 + year_2022`), errores agrupados emisor × año-mes:

| Variable dependiente | Especificación | n | Emisores | Meses | β is_cluster | EE dos vías | EE MCO ingenuo | t | p |
|---|---|---|---|---|---|---|---|---|---|
| bhar_mkt_20 | dummies de año | 7,742 | 2,210 | 84 | -0.43 % | +0.84 % | +0.47 % | -0.52 | 0.6054 |
| bhar_mkt_20 | efectos fijos de mes | 7,742 | 2,210 | 84 | -0.00 % | +0.71 % | +0.46 % | -0.01 | 0.9960 |
| bhar_mkt_60 | dummies de año | 7,550 | 2,181 | 82 | +1.26 % | +1.27 % | +0.86 % | 0.99 | 0.3233 |
| bhar_mkt_60 | efectos fijos de mes | 7,550 | 2,181 | 82 | +1.28 % | +1.25 % | +0.86 % | 1.02 | 0.3119 |

## 6. Sensibilidades pre-registradas y multiple testing

Familia secundaria (§5.3, 10 tests) con Benjamini-Hochberg. Precio ≥ US$ 5 y estabilidad por año quedan **fuera de la familia** (03c.5): se muestran con p crudo y un q de familia extendida sólo informativo.

| Test | Familia | Método | n | Estimación | t | p crudo | q BH (familia) | q BH extendida |
|---|---|---|---|---|---|---|---|---|
| H2_is_cluster_H20 | secondary | BHAR regression, 2-way clustered | 7,742 | -0.43 % | -0.52 | 0.6054 | 0.6054 | 0.6054 |
| H3_c_level_vs_directors_H20 | secondary | BHAR regression within M1, 2-way | 984 | -2.17 % | -1.78 | 0.0783 | 0.3357 | 0.2426 |
| H2_is_cluster_H60 | secondary | BHAR regression, 2-way clustered | 7,550 | +1.26 % | 0.99 | 0.3233 | 0.4618 | 0.4083 |
| H3_c_level_vs_directors_H60 | secondary | BHAR regression within M1, 2-way | 957 | -2.32 % | -1.23 | 0.2211 | 0.3685 | 0.2948 |
| s1_mat_b_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 1,181 | +11.74 % | 1.42 | 0.1549 | 0.3357 | 0.2478 |
| s1_mat_b_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 1,181 | +3.36 % | 0.71 | 0.4783 | 0.5314 | 0.4991 |
| s2_with_identical_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 1,134 | +10.32 % | 1.38 | 0.1678 | 0.3357 | 0.2517 |
| s2_with_identical_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 1,134 | +3.74 % | 0.78 | 0.4366 | 0.5314 | 0.4991 |
| s3_2plus_alpha7f_EW_H20 | secondary | CTPR EW 7F, NW(5) | 2,652 | +8.48 % | 1.57 | 0.1159 | 0.3357 | 0.2426 |
| s3_2plus_alpha7f_EW_H60 | secondary | CTPR EW 7F, NW(5) | 2,652 | +4.78 % | 1.56 | 0.1195 | 0.3357 | 0.2426 |
| price_ge_5_alpha7f_EW_H20 | outside | CTPR EW 7F, NW(5) | 929 | +10.98 % | 1.47 | 0.1406 | — | 0.2426 |
| price_ge_5_alpha7f_EW_H60 | outside | CTPR EW 7F, NW(5) | 929 | +3.06 % | 0.73 | 0.4678 | — | 0.4991 |
| year_2017_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -3.25 % | -1.48 | 0.1415 | — | 0.2426 |
| year_2018_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -3.88 % | -1.79 | 0.0774 | — | 0.2426 |
| year_2019_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -4.18 % | -1.74 | 0.0848 | — | 0.2426 |
| year_2020_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -4.78 % | -1.65 | 0.1030 | — | 0.2426 |
| year_2021_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -3.73 % | -1.35 | 0.1817 | — | 0.2565 |
| year_2022_minus_2016_BHAR_H20 | outside | BHAR on year dummy, 2-way clustered | 1,067 | -7.09 % | -3.68 | 0.0004 | — | 0.0100 |
| year_2017_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | -7.32 % | -2.02 | 0.0467 | — | 0.2241 |
| year_2018_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | -5.83 % | -1.50 | 0.1380 | — | 0.2426 |
| year_2019_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | -13.02 % | -3.18 | 0.0021 | — | 0.0255 |
| year_2020_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | +4.10 % | 0.76 | 0.4467 | — | 0.4991 |
| year_2021_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | -10.09 % | -2.37 | 0.0201 | — | 0.1208 |
| year_2022_minus_2016_BHAR_H60 | outside | BHAR on year dummy, 2-way clustered | 1,038 | -8.70 % | -2.40 | 0.0189 | — | 0.1208 |

Estimación: β de la regresión (H2, H3, año) o α anual de 7 factores (CTPR).


BHAR descriptivo y α CTPR EW (7 factores) por conjunto:

| Conjunto | Eventos | BHAR H=20 | t | α 7F EW H=20 | t α | BHAR H=60 | t | α 7F EW H=60 | t α |
|---|---|---|---|---|---|---|---|---|---|
| Primario | 1,082 | +0.61 % | 0.74 | +9.9 % | 1.20 | +3.56 % | 1.43 | +5.0 % | 1.01 |
| ≥ 1 C-level | 800 | +0.32 % | 0.37 | — | — | +3.05 % | 0.99 | — | — |
| Sólo directores | 199 | +2.20 % | 2.10 | — | — | +5.01 % | 2.71 | — | — |
| Precio ≥ US$ 5 | 930 | -0.09 % | -0.10 | +11.0 % | 1.47 | +2.21 % | 1.45 | +3.1 % | 0.73 |
| S1 Mat. B | 1,184 | +0.74 % | 0.88 | +11.7 % | 1.42 | +3.15 % | 1.34 | +3.4 % | 0.71 |
| S2 con idéntico | 1,137 | +0.63 % | 0.80 | +10.3 % | 1.38 | +3.31 % | 1.40 | +3.7 % | 0.78 |
| S3 ≥ 2 unidades | 2,656 | +0.40 % | 0.53 | +8.5 % | 1.57 | +1.78 % | 1.48 | +4.8 % | 1.56 |
| 2016 | 101 | +4.91 % | 2.84 | +1.7 % | 0.07 | +8.46 % | 2.54 | -6.8 % | -0.39 |
| 2017 | 96 | +1.66 % | 1.12 | +26.7 % | 1.45 | +1.14 % | 0.68 | +21.9 % | 2.36 |
| 2018 | 140 | +1.03 % | 0.72 | +2.2 % | 0.12 | +2.63 % | 1.18 | -4.3 % | -0.46 |
| 2019 | 153 | +0.73 % | 0.44 | +25.1 % | 1.22 | -4.56 % | -1.74 | -2.5 % | -0.25 |
| 2020 | 263 | +0.13 % | 0.05 | +18.8 % | 0.80 | +12.56 % | 2.80 | +22.0 % | 1.49 |
| 2021 | 120 | +1.18 % | 0.52 | +22.1 % | 0.68 | -1.63 % | -0.56 | +10.4 % | 0.36 |
| 2022 | 209 | -2.18 % | -2.14 | -37.5 % | -1.80 | -0.23 % | -0.14 | -17.6 % | -1.08 |

## 7. Cotas de sesgo de supervivencia (Shumway refinado)

Eventos primarios sin precio ejecutable: **868**. Con precio promedio declarado en el Form 4 ≥ US$ 2: **759**. Tasa empírica de aprobación de ADDV entre admisibles con precio ≥ US$ 2: 1082 / 1210 = 0.894.

| Grupo (distancia entrada → `terminal_event_date`) | Eventos | Precio Form 4 ≥ US$ 2 | Invertibles estimados |
|---|---|---|---|
| near_non_ma | 2 | 0 | 0.0 |
| near_ma | 8 | 6 | 5.4 |
| late_non_ma | 248 | 194 | 173.5 |
| late_ma | 601 | 553 | 494.5 |
| unknown_timing | 9 | 6 | 5.4 |

`near` = salida ≤ 180 días después de `entry_date`; `late` = > 180 días (fuera de la ventana de 60 sesiones); `unknown_timing` = sin fecha terminal o anterior a la entrada. M&A = formularios de fusión/OPA en [−180, +60] días de la salida; no-M&A = salida sin esos formularios (no es quiebra confirmada).

**Lectura de la tabla:** 849 de 868 eventos faltantes salen del mercado más de 180 días después de la entrada. Durante su ventana de 60 sesiones cotizaban normalmente: faltan porque `yfinance` sólo cubre tickers vigentes, no por un deslistado dentro de la ventana. Imputarles −30 % (S2, S3) es por eso una cota de estrés, no una estimación del retorno de deslistado.

| H | Escenario | Observados | Imputados (efectivos) | BHAR medio | Cambio vs. observados |
|---|---|---|---|---|---|
| 20 | s0_observed_only | 1,067 | 0.0 | +0.61 % | +0.00 % |
| 20 | s1_conservative | 1,067 | 678.7 | -1.55 % | -2.17 % |
| 20 | s1b_conservative_late0 | 1,067 | 678.7 | +0.37 % | -0.24 % |
| 20 | s2_shumway_all_non_ma | 1,067 | 678.7 | -2.70 % | -3.31 % |
| 20 | s3_extreme_lower | 1,067 | 678.7 | -2.70 % | -3.31 % |
| 60 | s0_observed_only | 1,038 | 0.0 | +3.56 % | +0.00 % |
| 60 | s1_conservative | 1,038 | 678.7 | +0.19 % | -3.37 % |
| 60 | s1b_conservative_late0 | 1,038 | 678.7 | +2.15 % | -1.41 % |
| 60 | s2_shumway_all_non_ma | 1,038 | 678.7 | -0.97 % | -4.53 % |
| 60 | s3_extreme_lower | 1,038 | 678.7 | -0.97 % | -4.53 % |

Imputaciones: S1 cercanos sin M&A −30 %, M&A 0 %, tardíos −5 % (S1b: tardíos 0 %); S2 todo no-M&A −30 %, M&A 0 %; S3 cercanos sin M&A −100 %, tardíos no-M&A −30 %, M&A 0 %. `unknown_timing` sigue a los tardíos.


## 8. Eventos con serie truncada antes de H (posible deslistado intra-ventana)

Ninguno.


## 9. Archivos

- Código: `src/insider_intel/quant/{returns,ctpr,incremental,sensitivities,survival_bounds,inference,evaluate}.py`.
- Tests: `tests/test_quant_t4b.py`.
- Tablas: `data/processed/quant/is_2016_2022/results/` (`event_returns`, `price_quality_log`, `ctpr_regressions`, `ctpr_costs`, `ctpr_daily_portfolios`, `controls_m2`, `matches_1to1`, `matches_1to3`, `balance_1to1`, `matched_differential_1to1`, `incremental_regressions`, `sensitivities_bh`, `survival_missing_events`, `survival_bounds`, `truncated_events` `.parquet`, y `run.json`).
