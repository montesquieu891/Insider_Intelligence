# 03 — Pre-Registro Econométrico (protocolo congelado)

**Estado:** CONGELADO al cierre de la Fase 2 (T2), 2026-12-01, **antes de observar un solo precio de mercado o retorno**. Línea base: parser con reglas de footnotes `v3` (`src/insider_intel/parsers/footnote_flags.py`) y embudo de `src/insider_intel/lakehouse/audit_pilot.py`. Los hashes SHA-256 de esta línea base están en `CLAUDE.md` §2.

**Regla de enmienda:** cualquier cambio a una definición de este documento (señal, reloj, universo, inferencia, sensibilidades) se hace sólo como **enmienda versionada** (`03a_…`, `03b_…`), fechada, con motivo, y **antes** de calcular el resultado afectado. Toda configuración evaluada, incluida la que se descarte, se registra en el log de ensayos (§5.3).

---

## Índice

1. [Especificación primaria de la señal (H1)](#1-especificación-primaria-de-la-señal-h1)
2. [Reloj de observabilidad (τ = 0) y descomposición de retornos](#2-reloj-de-observabilidad-τ--0-y-descomposición-de-retornos)
3. [Universo invertible (ex-ante a τ)](#3-universo-invertible-ex-ante-a-τ)
4. [Hipótesis](#4-hipótesis)
5. [Inferencia estadística y control de multiple testing](#5-inferencia-estadística-y-control-de-multiple-testing)
6. [Protocolo Opción A (USD 0): ticker reuse y sesgo de supervivencia](#6-protocolo-opción-a-usd-0-ticker-reuse-y-sesgo-de-supervivencia)
7. [Muestras y política de holdout](#7-muestras-y-política-de-holdout)
8. [Conteos de línea base post-v3 (sin precios)](#8-conteos-de-línea-base-post-v3-sin-precios)

---

## 1. Especificación primaria de la señal (H1)

### 1.1 Transacciones elegibles

Fila $r$ de `nonderiv_transactions` (código `P`) elegible si y sólo si:

- $r \in$ **Nivel 5** con reglas `v3`: L1 (`is_acquisition`, precio > 0, acciones > 0, $0 \le$ `filing_lag_days` $\le 365$) ∧ L2 (no BDC/fondo por `811-`/`814-`) ∧ L3 (`filing_role_bucket` ∈ {`officer_director`, `ten_percent_and_insider`}) ∧ L4 (ninguno de `tx_fn_mentions_10b5_1`, `filing_aff_10b5_one = true`, `fn_mentions_automated_plan`, `fn_mentions_no_discretion`, `fn_mentions_private_placement_or_offering`, `fn_mentions_units_or_nav`) ∧ L5 (`is_fractional_shares = false`).
- **Frescura:** $0 \le$ `filing_lag_days`$_r \le 15$.

Monto declarado de la fila: $v_r = \text{shares}_r \times \text{price\_per\_share}_r$ (valores *as-filed* exactos, `Decimal`; nunca precios de mercado).

### 1.2 Unidades económicas (deduplicación)

Sea $\mathcal{A}$ el conjunto de `accession_number` con filas elegibles de un emisor $i$. Grafo $G$ sobre reporting owners (`owner_cik`):

1. **Componentes por filing:** todos los owners de un mismo `accession_number` quedan unidos (un *joint filing* = 1 unidad; una persona que reporta sola y dentro de un *joint filing* colapsa a la misma unidad).
2. **Salvaguarda cross-filing (T4, compras indirectas):** si dos filas con `direct_or_indirect = 'I'` en filings distintos comparten exactamente $(\text{issuer\_cik}, \text{transaction\_date}, \text{shares}, \text{price\_per\_share})$, sus componentes se unen: es el mismo vehículo reportado por varios insiders (Eidos/BridgeBio Pharma LLC; NGM/The Column Group, Ponoi). La fila cuenta **una sola vez** en volumen.
3. **Enmiendas 4/A:** una fila de un 4/A idéntica en $(\text{componente}, \text{transaction\_date}, \text{shares}, \text{price})$ a una fila del filing original cuenta una sola vez; se usa la versión vigente al instante de evaluación (modelo bitemporal, `as_of` ≤ `acceptance_datetime_utc`).

Unidad económica $u$ = componente conexa de $G$. Volumen de la unidad en el episodio: $V_u = \sum_{r \in u} v_r$ (tras deduplicar 2–3).

### 1.3 Episodios, activación y refractario

- **Ventana:** por emisor, episodios greedy no solapados sobre `transaction_date` con $w = 7$ días calendario: el episodio arranca en la fecha no asignada más temprana $d_0$ y toma toda compra con $d \le d_0 + 6$.
- **Construcción point-in-time:** en cada instante $t$ la partición se calcula sólo con filings con `acceptance_datetime_utc` $\le t$. Nada aceptado después de $t$ puede alterar una activación ya ocurrida; una activación nunca se revoca.
- **Umbral primario — Materialidad A:** el episodio $E$ se activa cuando por primera vez
  $$\#\{u \in E : V_u \ge \$10{,}000\} \ge 3$$
  y **no** se cumple `all_buyers_identical_price` (todas las filas de $E$ conocidas en $t$ con el mismo precio exacto `Decimal` normalizado).
- **Gatillo:** $\tau_E$ = `acceptance_datetime_utc` del filing cuya aceptación hace cumplir por primera vez la condición anterior.
- **Refractario:** tras activar $E$ en el emisor $i$, ningún otro episodio de $i$ puede activarse hasta transcurridos **30 días hábiles de NYSE** contados desde el día de entrada de $E$ (§2.1). Los filings de ese lapso se ingieren pero no generan eventos.

### 1.4 Sensibilidades pre-registradas (máximo 4)

Cada una cambia **un solo** elemento de la especificación primaria; todo lo demás queda fijo.

| ID | Cambio | Motivo |
|---|---|---|
| S1 | Materialidad B: $\sum_{u \in E} V_u \ge \$50{,}000$ en lugar de A | umbral de monto agregado vs. por comprador |
| S2 | Incluye episodios con `all_buyers_identical_price = True` | ¿el filtro elimina señal o sólo ruido de planes/IPOs? |
| S3 | Umbral $\ge 2$ unidades económicas (cada una $V_u \ge \$10{,}000$) | tamaño mínimo del cluster |
| S4 (= H3) | Partición de los eventos primarios: $\ge 1$ C-level vs. sólo directores | composición de roles |

**C-level:** `officer_title` crudo de algún owner del episodio con `CEO`, `CFO`, `COO`, `Chief` o `President` (palabra completa, sin distinguir mayúsculas), **excluyendo** *Vice President*/`VP` (`audit_pilot.is_c_level`). **Sólo directores:** ningún owner con `is_officer = true`.

---

## 2. Reloj de observabilidad (τ = 0) y descomposición de retornos

### 2.1 Entrada ejecutable

Sea $d$ la fecha calendario ET de $\tau_E$ y $h$ su hora ET.

| Aceptación | Entrada ejecutable |
|---|---|
| $h < 09{:}00$ ET y $d$ es día hábil NYSE | **apertura de $d$** ($T$) |
| $h \ge 09{:}00$ ET (incluye intradía y post-cierre 16:00–22:00 ET), o $d$ no hábil | **apertura del siguiente día hábil NYSE** ($T+1$) |

Regla primaria conservadora: no se asume ninguna ejecución intradiaria. Jamás se usa `filingDate` ni `transactionDate` como instante de observabilidad.

### 2.2 Descomposición obligatoria en tres tramos

Precios sin ajuste por dividendos (ajustados sólo por splits). $D_{\text{ent}}$ = día de entrada; $P^{\text{acc}}$ = cierre del último día hábil cuyo cierre (16:00 ET) es $\le \tau_E$.

| Tramo | Definición | Lectura |
|---|---|---|
| (a) pre-filing | $R_a = P^{\text{acc}} / P^{\text{close}}(d_0) - 1$ | lo que ya ocurrió antes de que el mercado pudiera ver el cluster ($d_0$ = primera `transaction_date` del episodio; si no es hábil, último cierre $\le d_0$) |
| (b) salto de publicación | $R_b = P^{\text{open}}(D_{\text{ent}}) / P^{\text{acc}} - 1$ | movimiento entre publicación y primera ejecución posible. Para filings intradía incluye también la parte de la sesión previa a la aceptación (no separable con datos diarios; sesgo documentado, conservador para la estrategia) |
| (c) deriva ejecutable | $R_c(H) = P^{\text{close}}(D_{\text{ent}} + H - 1) / P^{\text{open}}(D_{\text{ent}}) - 1$, $H \in \{20, 60\}$ días hábiles | **único tramo con interpretación de inversión** |

Sólo (c) entra en la inferencia de H1; (a) y (b) se reportan siempre, por evento y agregados, para no atribuir a la señal un retorno que no era capturable.

---

## 3. Universo invertible (ex-ante a τ)

Todas las condiciones se evalúan con información disponible al cierre de $P^{\text{acc}}$ (nunca posterior a $\tau_E$). Un evento fuera del universo se descarta y se contabiliza por motivo.

| Condición | Regla | Fuente (Opción A) |
|---|---|---|
| Tipo de título | acción ordinaria doméstica de EE. UU. (`quoteType = EQUITY`) | `yfinance` |
| Mercado | NYSE, Nasdaq (todos los tiers) o NYSE American | `yfinance` (`exchange`) |
| Exclusiones | FPIs (emisor que presenta 20-F/40-F), OTC/Pink, ETFs, SPACs (SIC 6770), BDCs (file number `814-`, o Form N-54A), fondos (`811-`) | SEC EDGAR |
| Historia | $\ge 60$ días hábiles cotizados antes de $D_{\text{ent}}$ (elimina IPOs) | `yfinance` |
| Precio | $P^{\text{acc}} \ge \$2.00$ (primario) | `yfinance` |
| Liquidez | ADDV 60 días $= \frac{1}{60}\sum_{k=1}^{60} P^{\text{close}}_{-k} \cdot \text{Vol}_{-k} \ge \$500{,}000$ | `yfinance` |

Precio $\ge \$5.00$ es un **chequeo de robustez del universo**, reportado sin corrección por multiplicidad y nunca como hipótesis. Capitalización (para VW y controles) = $P^{\text{acc}} \times$ última `dei:EntityCommonStockSharesOutstanding` de XBRL con fecha de filing $\le \tau_E$ (EDGAR, point-in-time).

---

## 4. Hipótesis

| ID | Hipótesis (bilateral) | Test |
|---|---|---|
| **H1** (primaria) | La deriva ejecutable de los eventos primarios tiene alfa $\neq 0$ | CTPR §5.1 |
| H2 (secundaria) | Los clusters contienen información incremental sobre compras individuales comparables ($M_1$ vs. $M_2$) | §5.2 |
| H3 (secundaria, = S4) | La deriva difiere entre clusters con $\ge 1$ C-level y clusters sólo de directores | §5.2 (dummy C-level) |
| S1–S3 (secundarias) | H1 bajo cada sensibilidad de §1.4 | CTPR §5.1 |

Un resultado nulo o negativo se reporta con el mismo detalle que uno positivo.

---

## 5. Inferencia estadística y control de multiple testing

### 5.1 Test principal: Calendar-Time Portfolio Regressions (CTPR)

Para cada horizonte $H$, el día hábil $t$ el portafolio $p$ contiene todo evento con $t \in [D_{\text{ent}}, D_{\text{ent}} + H - 1]$, con pesos iguales (EW) o por capitalización en $P^{\text{acc}}$ (VW). Días sin posiciones se omiten (se reporta la distribución de $n_t$).

$$R_{p,t} - R_{f,t} = \alpha + \beta\,\text{MKT}_t + s\,\text{SMB}_t + h\,\text{HML}_t + r\,\text{RMW}_t + c\,\text{CMA}_t + m\,\text{UMD}_t + q\,\text{STREV}_t + \varepsilon_t$$

- Factores diarios FF5 + Momentum + Short-Term Reversal y $R_f$ de la **Kenneth French Data Library**.
- Errores estándar **Newey-West** con rezagos $L = \lfloor 4\,(T/100)^{2/9} \rfloor$.
- **Familia primaria:** $\alpha$ en {EW, VW} × $H \in \{20, 60\}$ = 4 tests, control **Holm-Bonferroni** a FWER 5%.

**Alcance de la muestra:** `2019 + 2022` (dos años no contiguos) sirve **sólo para validar el pipeline de T3/T4** (reloj, universo, deduplicación, CTPR de punta a punta) y no se usa para inferencia. La inferencia CTPR final exige una serie in-sample **contigua multi-año** (p. ej. `2016–2022`), ingerida con el parser `v3` congelado y las reglas de este documento sin cambios.

### 5.2 Información incremental ($M_1$ vs. $M_2$) y H3

- **$M_1$:** eventos primarios. **$M_2$:** compras individuales Nivel 5 frescas ($\le 15$ días) de un emisor sin ningún episodio con $\ge 2$ unidades en $\pm 30$ días hábiles, que cumplen el mismo universo §3.
- **Emparejamiento:** a cada evento de $M_1$ se le asigna, sin reemplazo y dentro del mismo trimestre calendario, el evento de $M_2$ más cercano en distancia de Mahalanobis sobre ($\log$ volumen declarado total, $\log$ capitalización, $\log$ ADDV), caliper 0,25 DE por variable; los no emparejados se reportan.
- **Regresión por evento:** $R_{c,j}(H) = a + b\,\mathbb{1}[j \in M_1] + \gamma' X_j + \mu_{\text{mes}(j)} + e_j$, con $X_j$ = las tres variables de emparejamiento y efectos fijos de mes calendario $\mu$. H2: $b \neq 0$.
- **H3:** misma regresión sólo sobre $M_1$ con $\mathbb{1}[\ge 1\ \text{C-level}]$ en lugar de $\mathbb{1}[j \in M_1]$.
- Errores estándar **agrupados en dos dimensiones** (emisor × mes calendario; Petersen 2009; Cameron, Gelbach y Miller 2011).

### 5.3 Multiple testing y backtesting

- **Familia secundaria** (H2, H3 y S1–S3, cada una en $H \in \{20, 60\}$, EW): **Benjamini-Hochberg**, FDR < 5%.
- **Backtesting:** todo Sharpe reportado se acompaña del **Deflated Sharpe Ratio** (Bailey y López de Prado 2014), con $N$ = número total de configuraciones evaluadas según el **log de ensayos** (`docs/trials_log.md`, append-only, creado en T4 al primer ensayo).
- Evaluación neta de costos: fuera de este protocolo; se pre-registra como enmienda antes de calcularse.

---

## 6. Protocolo Opción A (USD 0): ticker reuse y sesgo de supervivencia

Fuentes: SEC EDGAR + Kenneth French Data Library + `yfinance` con caché local inmutable (`CLAUDE.md` §5.1). Ambos controles se ejecutan **antes** de cualquier estimación y sus resultados se reportan íntegros.

### 6.1 Validación cruzada precio Form 4 vs. mercado (ticker reuse)

Para cada fila elegible, comparar `price_per_share` declarado con el rango del día de `transaction_date` **sin ajuste de splits** ($\text{Low}, \text{High}$ de `yfinance` multiplicados por el factor acumulado de splits posteriores a la fecha):

| Clase | Regla |
|---|---|
| `ok` | precio $\in [0{,}98\,\text{Low},\ 1{,}02\,\text{High}]$ |
| `drift` | fuera del rango pero $\le 25\%$ de desvío respecto del cierre |
| `anomalous` | desvío $> 25\%$ y no explicado por un split dentro de ±5 días hábiles |

Un emisor con $\ge 50\%$ de sus filas `anomalous` se marca `ticker_reuse_suspect` y sus eventos se excluyen por regla (nunca a mano). Se reportan conteos por clase y la lista de emisores marcados.

### 6.2 Atrición, deslistados y cotas de Shumway

- Todo emisor con eventos sin cobertura en `yfinance` en $[D_{\text{ent}}, D_{\text{ent}} + 59]$ se audita en EDGAR: **Form 25 / 25-NSE** (deslistado) y **Form 15** (15-12B/15-12G/15-15D, baja de registro), con su fecha.
- Clasificación de causa: **M&A / buyout** (filings de fusión o tender offer —`DEFM14A`, `SC TO-T`, `425`, 8-K Item 2.01— en los 12 meses previos) vs. **distress** (8-K Item 1.03, 25-NSE iniciado por el mercado por incumplimiento, o Form 15 sin evento de fusión) vs. **no clasificable**.
- Retorno de deslistado imputado (Shumway 1997): M&A = 0% sobre el último precio; distress = **−30%** (primario) con cotas **0%** y **−100%**; no clasificable = −30%. Se reporta la atrición por año y causa, y H1 bajo las tres cotas.

---

## 7. Muestras y política de holdout

- **Holdout bloqueado:** todo dato con fecha $\ge$ **2023-01-01** queda vedado para retornos, umbrales o selección de features hasta **etiquetar en Git el cierre de R4**. Hasta entonces sólo se permite ingerir 2023+ con `--allow-holdout-structure-only` para validar estructura.
- La evaluación out-of-sample corre **una sola vez**, con este protocolo (y sus enmiendas previas) sin cambios.
- **Prerrequisito:** el directorio del proyecto todavía **no es un repositorio Git**; debe inicializarse y etiquetarse esta línea base antes de T3.

---

## 8. Conteos de línea base post-v3 (sin precios)

Fuente: `docs/pilot_01_descriptive.md` regenerado el 2026-12-01 tras el re-parseo offline (`--reparse-cached`, 34.969 filings desde caché, 0 intentos de red) de `2019q1–2019q4` y `2022q1–2022q4`. Sólo montos declarados en los Form 4; ningún dato de mercado. Estos conteos **no** son eventos del protocolo: no aplican la construcción point-in-time, la deduplicación cross-filing/4-A, el refractario ni el universo invertible (§1–§3), que recién se implementan en T3/T4.

### 8.1 Embudo de filas P (parser v3)

| Nivel | Filas P | Filings | Emisores | Δ filas vs v2 |
|---|---|---|---|---|
| L0 crudas | 73.405 | 34.969 | 4.343 | 0 |
| L1 higiene ($0 \le$ lag $\le 365$) | 71.769 | 34.188 | 4.261 | 0 |
| L2 sin BDC/fondos | 66.383 | 30.878 | 3.813 | 0 |
| L3 roles corporativos | 45.282 | 24.845 | 3.595 | 0 |
| L4 discrecionales limpias | 36.105 | 21.416 | 3.490 | −539 |
| **L5 acciones enteras** | **34.642** | **20.211** | **3.458** | **−281** |

Motivos L3→L4 que cambian con v3: `fn_mentions_automated_plan` 1.616 → 2.210; `fn_mentions_private_placement_or_offering` 536 → 581 (no excluyentes).

### 8.2 Clusters L5 (≥ 3 unidades económicas, ventana 7 días)

| Conteo | v2 | **v3** |
|---|---|---|
| Clusters L5 ≥ 2 unidades | 3.219 | **3.181** |
| Clusters L5 ≥ 3 unidades (base) | 1.336 | **1.301** (838 emisores) |
| de ellos `all_buyers_identical_price` | 260 | **229** |
| Episodios L5 con algún Form 4/A | 382 | **376** |

### 8.3 Embudo de la especificación primaria y sensibilidades (clusters, entre paréntesis emisores)

| Paso acumulativo | lag ≤ 15 · Mat. A (**primaria**) | lag ≤ 15 · Mat. B (S1) |
|---|---|---|
| Base L5 ≥ 3 unidades | 1.301 (838) | 1.301 (838) |
| + Frescura (re-clusterizado) | 1.277 (822) | 1.277 (822) |
| + Materialidad | 879 (666) | 1.027 (745) |
| + Excluye precio idéntico | **750 (571)** | 892 (650) |
| de ellos ≥ 1 C-level (H3) | 589 (465) | 699 (532) |
| sin C-level, con otro officer | 44 (44) | 51 (50) |
| sólo directores (H3) | 117 (102) | 142 (121) |

La especificación primaria queda en **750 clusters / 571 emisores, igual que con v2**: los 35 clusters base que v3 elimina ya caían antes por frescura, materialidad o precio idéntico (los clusters de precio idéntico bajan 260 → 229). La inspección regenerada confirma que 6 de los emisores auditados (Beyond Meat, Summit, Lyra, Farmers National, Mid Penn, Simon Property) ya no tienen clusters de precio idéntico. Volumen total del cluster L5 ≥ 3 (montos declarados): mediana $225.200, p10 $22.154, p90 $2.440.000.

### 8.4 Reloj y frescura (filas L4)

- Filings L4: 9,4 % pre-mercado (< 09:30 ET), 31,1 % intradía, 59,5 % post-cierre (≥ 16:00 ET); 0 sin `ACCEPTANCE-DATETIME`.
- `filing_lag_days` L4: mediana 2, p90 5, p99 147; 4,7 % > 15 días.

---

## Enmienda 03a (Pre-T4, sin observar retornos)

**Fecha:** 2026-12-01.

**Origen:** auditoría del smoke de T3b (`docs/t3b_prices_smoke.md`). Para fijar estas precisiones sólo se compararon **niveles de precio** del Form 4 contra el rango diario de mercado. No se calculó ningún retorno, alfa ni event study, y no se usó ningún evento del holdout.

**Forma:** la enmienda se registra dentro de este documento por decisión del investigador. La versión original queda congelada en el tag `t2-prereg-baseline` (SHA-256 `826ece4e…`). `CLAUDE.md` §2 lista ambos hashes.

**Alcance:** las reglas de abajo **se agregan** a §1.1 (elegibilidad de filas) y **reemplazan la clasificación de §6.1**. Todo lo demás queda sin cambios.

### 03a.1 Sólo acción común (`is_common_equity_title`)

Una fila es elegible sólo si `is_common_equity_title(security_title) = True`. La función es determinística (`src/insider_intel/market/security_class.py`) y se evalúa sobre el título en minúsculas:

1. **Nunca es común** si el título contiene alguna de estas palabras:
   - preferidas y depositarias: `preferred`, `preference`, `pref`, `pfd`, `depositary`, `depository`, `ads`, `adss`;
   - deuda: `note(s)`, `debenture(s)`, `bond(s)`;
   - derivados: `warrant(s)`, `right(s)`, `option(s)`, `phantom`.
2. **`series <letra>` y `unit(s)`** no son comunes salvo que el título diga también `common`. Así se conservan "Series A Common Stock" y las "Common Units" de MLPs.
3. **Cualquier otro título no vacío** es común: "Common Stock", "Class A Common Stock", "Ordinary Shares", "Common Shares of Beneficial Interest".
4. **Título vacío** → no elegible.

Efecto sobre el piloto: excluye **442 de 34.642** filas L5 (1,3 %), por ejemplo "Series A Preferred Stock" de Flagstar/NYCB, ADS, unidades LLC/LP y acciones depositarias. Las filas se conservan marcadas; nunca se borran.

### 03a.2 Exclusión primaria de compras fuera de mercado (`off_market_price_flag`)

**Regla.** Para cada fila elegible emparejada con un día de mercado (el mismo día o ±1 día hábil, §6.1 de `validate_prices.py`):

$$\text{off\_market\_price\_flag} = \lnot\,\big(0{,}85 \cdot \text{nominal\_low} \le \text{price\_per\_share} \le 1{,}15 \cdot \text{nominal\_high}\big)$$

Los precios nominales se reconstruyen deshaciendo **todos** los splits del ticker hasta la fecha de descarga: $\text{nominal} = x \cdot \prod_{\text{splits posteriores}} r$, verificado con AAPL 4:1 y 27 emisores reales.

**Aplicación:**
- Las filas con `off_market_price_flag = True` **se excluyen de la especificación primaria** antes de calcular unidades económicas, materialidad y gatillo (§1.2–§1.3).
- Capturan compras al precio de IPO u oferta, o colocaciones, que no traen footnote (Castle Biosciences, Peloton, Gossamer, BioCryst, Datadog).
- Una fila sin día de mercado emparejado tiene el flag nulo: esta regla no la excluye y queda sujeta a §3 y a 03a.3.

**Efecto en el smoke de T3b:** 87 de las 2.839 filas comunes emparejadas (3,1 %).

### 03a.3 *Ticker reuse* post-deslistado, cobertura mínima y validación a nivel evento

Cada emisor recibe exactamente un `validation_status` (`src/insider_intel/market/validate_prices.py`). Las reglas se evalúan en este orden:

1. **Sin serie de precios:** `no_price_data_delisted` o `no_price_data_other`. No hay precio ejecutable; esos eventos se tratan sólo por atrición (§6.2).
2. **`post_delisting_activity_flag`:**
   - Se activa si `is_terminal_delisted = True` y la serie o el historial de splits del ticker tienen fechas posteriores a `terminal_event_date + 30` días corridos.
   - Resultado: el símbolo pertenece hoy a otro emisor y el emisor queda `ticker_reuse_suspected`, **sea cual sea el error de precio**.
   - Ejemplos: RPT Realty (split de 2025 de otra compañía), Watford (serie posterior a su absorción en 2021), Dime/DCOM.
3. **`missing_dates_partial`** si ninguna fila común emparejó, **o** si el emisor calificaría como `verified_match` pero cubre menos del 50 % de las fechas (`pct_tx_dates_covered < 0,50`, sobre filas comunes). Caso típico: California Resources, que cotiza nueva tras su reestructuración de 2020 con 1 de 14 fechas cubiertas.
4. **`verified_match`** si (al menos 80 % de las filas en el rango nominal ±10 % **o** error mediano contra el cierre ≤ 10 %) y la cobertura es ≥ 50 %.
5. **`ticker_reuse_suspected`** si el error mediano es > 35 % y menos del 40 % de las filas está en rango.
6. **`split_or_minor_mismatch`** en cualquier otro caso.

**Admisión de eventos (reemplaza la regla de "≥ 50 % de filas `anomalous`" de §6.1):**

| `validation_status` del emisor | Eventos |
|---|---|
| `verified_match` | admisibles (sujetos a 03a.1, 03a.2 y §3) |
| `missing_dates_partial`, `split_or_minor_mismatch` | **validación a nivel evento:** el evento es admisible sólo si **todas** sus filas comunes elegibles emparejan con un día de mercado y caen en el rango nominal ±10 % |
| `ticker_reuse_suspected` | excluidos |
| `no_price_data_*` | sin precio ejecutable; entran sólo al reporte de atrición y a las cotas de Shumway (§6.2) |

### 03a.4 Precisiones de implementación del universo (§3), sin cambio de regla

- **Mercados mayores:** el conjunto queda fijado en {NYSE, Nasdaq, NYSE American, Cboe BZX, ARCA}, con coincidencia exacta del nombre de EDGAR sin distinguir mayúsculas. `TXSE` (inoperativa en 2019–2022), `OTC` y la etiqueta genérica `CBOE` quedan fuera. Como `exchanges` de EDGAR es el estado vigente, la condición de mercado a τ se verifica con la serie de precios y no con este campo.
- **FPI a τ:** el último reporte anual presentado antes de τ (`annual_report_forms`: `10-K`/`10-K/A` vs. `20-F`/`20-F/A`) determina el régimen. Haber presentado alguna vez un 6-K no alcanza (Adams Resources, Teva desde 2018).
- **BDC a τ:**
  - Es BDC si tiene un N-54A presentado antes de τ sin un N-54C posterior a ese N-54A y también anterior a τ. El N-54C **retira** la elección de BDC.
  - Fondo cerrado a τ: tiene algún formulario de fondo activo (N-2, N-2/A, N-CSR, N-CSRS, N-PORT, 497) presentado en los **15 meses** previos a τ.
  - En todos los casos se suma `811-`/`814-` en el Form 4.

---

## Enmienda 03b (Pre-T4, sin observar retornos)

**Fecha:** 2026-12-01.

**Origen:** auditoría del backfill completo (`docs/t3b_prices_full_audit.md` §4–§5). Para fijar estas reglas sólo se compararon niveles de precio del Form 4 contra el mercado; no se calculó ningún retorno ni se usó ningún evento del holdout.

**Alcance:** modifica 03a.3 (paso 2) y precisa el orden de aplicación de 03a.2. Todo lo demás queda sin cambios.

### 03b.1 Guard post-deslistado condicionado

Ahora el guard exige dos condiciones simultáneas:

1. **Actividad post-deslistado:** `post_delisting_activity_flag = True`, es decir, `is_terminal_delisted = True` y la serie o el historial de splits del ticker tienen fechas posteriores a `terminal_event_date + 30` días.
2. **Al menos una evidencia adicional:**
   - (a) hay un **split** de Yahoo con fecha posterior a `terminal_event_date + 30` días (RPT Realty: split de 2025 de otra compañía);
   - (b) los precios **no coinciden**: `pct_in_range < 0,80` **o** `median_rel_error > 0,10`;
   - (c) **ninguna** fecha de compra emparejó con la serie (Biohaven: la serie empieza con el spin-off de otro CIK).

Si se cumplen las dos, el emisor es `ticker_reuse_suspected`. Si sólo se cumple la primera, el flag queda **informativo** y el emisor sigue la clasificación regular de 03a.3 (pasos 3–6). Así, las empresas que siguieron cotizando en OTC con precios coherentes, como LMP Automotive (`LMPX`), quedan como `verified_match` con `post_delisting_activity_flag = True`.

**Efecto sobre el universo L5:**
- 25 emisores pasan de `ticker_reuse_suspected` a `verified_match`.
- `ticker_reuse_suspected` baja de 131 a 106; `verified_match` sube de 2.170 a 2.195.
- De los 61 emisores con actividad post-deslistado, 36 siguen bloqueados.
- Siguen bloqueados RPT, BHVN, DCOM y CTM (Castellum, por error de precio); CRC y GPOR siguen en `missing_dates_partial`.

### 03b.2 Orden de aplicación de `off_market_price_flag` en T4

En el motor de eventos de T4, las filas con `off_market_price_flag = True` se excluyen **antes** de identificar unidades económicas, calcular volúmenes y materialidad, evaluar `all_buyers_identical_price` y determinar el gatillo τ:

- Incluye errores de carga del Form 4: Castellum (`CTM`) reporta un precio de 10.499 contra ~0,7 de mercado.
- Una fila sin día de mercado emparejado (flag nulo) no se excluye por esta regla.
