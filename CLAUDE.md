# CLAUDE.md — Insider Intelligence

Este archivo define las reglas de gobierno, restricciones regulatorias y estándares técnicos del repositorio **Insider Intelligence**. Leé estas instrucciones completas antes de proponer arquitectura, crear archivos o escribir código.

---

## 1. Propósito y Regla Epistemológica

**Insider Intelligence** es una plataforma *research-first* de investigación cuantitativa e inteligencia financiera sobre operaciones colectivas de insiders corporativos a partir de filings públicos de SEC EDGAR (Forms 3, 4, 4/A y 5).

- **Principio rector:** No construimos un sistema para forzar resultados positivos; construimos un laboratorio reproducible para comprobar si existe información predictiva y bajo qué condiciones. Los resultados nulos o negativos son válidos y deseables si reflejan la realidad empírica.
- **Separación de evidencia:** Nunca confundir significancia estadística, capacidad predictiva fuera de muestra y rentabilidad económica neta de costos.

---

## 2. Fase Actual y Restricciones de Alcance (Anti-Overengineering)

**Fase activa:** `Fase 7 (T7) — Deploy Automatizado y Alertas`. Sin nuevo alcance hasta orden explícita.

*Fase 7 (T7) — Deploy automatizado y alertas (2026-12-02, USD 0/mes; guía operativa en `docs/t7_deploy_guide.md`):*
- `live/export_static.py` (100 % offline): `python -m insider_intel.live.export_static --serving-dir data/live/serving --web-dir web --out-dir dist` genera un sitio estático autocontenido: `index.html` con `<meta name="insider-data-mode" content="static">` y assets relativos (`static/`), `data/health.json`, `funnel.json`, `clusters.json` (todos los tiers), `singles.json`, `companies/{cik}.json`, `insiders/{cik}.json`, `manifest.json` (listas de CIK) y `vercel.json` (no-cache en `/`, `/index.html`, `/data/**`; `max-age=300` en `/static/**`; `nosniff`, `no-referrer`, `DENY`). Los payloads salen de los mismos builders de `api/app.py` (`health_payload`, `funnel_payload`, `company_payload`, `insider_payload`) serializados como FastAPI (pydantic JSON mode): un solo contrato.
- `web/app.js`: capa de datos dual (`api` con FastAPI en local / `static` si existe el meta de `dist/`). En modo estático replica en el navegador `_cluster_filters`, `_search`, `_days`, `_sorted` y la paginación; un CIK ausente del `manifest.json` muestra el estado vacío sin pedir el archivo (0 errores 404 en consola).
- `live/alerts.py` (opt-in): sólo `primary_cluster` (`--exclude-fpi` opcional), deduplicado en `data/live/state/sent_alerts.json` por `cluster_id` **y** `issuer_cik:trigger_accession`, más ventana de frescura `--max-age-hours` (36 h) sobre `trigger_acceptance_utc`. Canales por entorno: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, `ALERT_WEBHOOK_URL` (https), `PUBLIC_APP_URL`; un canal se marca enviado sólo con HTTP 2xx; sin canales → `No alert channels configured; skipping delivery` y exit 0; `--dry-run` no toca el estado. Nunca loguea tokens ni URLs de webhook.
- `.github/workflows/live_sync_deploy.yml`: `workflow_dispatch` (`days`, `send_alerts`) + cron hábil `45 12`/`45 13` UTC (08:45 ET pre-market, EDT/EST) y `30 2 * * 2-6` (post-cierre); `concurrency` sin cancelación; caché de `data/live/{raw,indexes,submissions,state}` con restore por prefijo y save `always()`; `SEC_USER_AGENT` obligatorio; sync → export → deploy Vercel (sólo si existen `VERCEL_TOKEN`/`VERCEL_ORG_ID`/`VERCEL_PROJECT_ID`; si no, `dist/` como artifact) → alertas.
- `data/live/` y `dist/` nunca se versionan; cero secrets en el repo.
- **Watchlist Argentina (orden del 2026-12-03):** `live/argentina.py` (último paso de `live.sync`, `--ar-days 270`; standalone `python -m insider_intel.live.argentina --days 270`) monitorea 19 emisores argentinos listados en EE. UU. (tabla estática `WATCHLIST`, CIKs verificados contra `company_tickers.json` + `submissions`; 18 FPI y MELI US-domiciled) leyendo sólo `submissions/CIK{cik}.json` y sus Form 4 / 4/A. Filtrado mínimo: compra abierta = `P` con acciones > 0 y precio > 0, sin cluster, sin piso USD y sin excluir FPIs; 4/A deduplicado con `quant/bitemporal`; `10b5-1`, `4/A`, 10 % only, C-level, director y pre-market son etiquetas, nunca filtros. Colección independiente `serving/argentina.json` (no toca `rules.py`, el embudo L0–L5 ni las tablas del Radar), filings en `data/live/raw/argentina/` (poda propia en el workflow), `GET /api/argentina` (`no_data` con 200 antes del primer run) == `dist/data/argentina.json`, vista `#/argentina`.
- **Superinvestors 13F-HR + cruce 13F × Form 4 + feed (orden del 2026-12-05):** `live/superinvestors.py` (paso final de `live.sync`, `--no-superinvestors` / `--si-submissions-max-age-hours 24` / `--si-figi-max-requests 150`; standalone `python -m insider_intel.live.superinvestors`) sigue una lista curada y verificada (`REGISTRY`, 50 gestores con 13F-HR 2026, 5 LatAm/EM) leyendo `submissions/CIK{cik}.json` (TTL 24 h) y, por accession, `index.json` → `primary_doc.xml` + infotable, cacheados as-filed en `data/live/13f/raw/` (nunca se podan). Sólo los 2 últimos períodos con 13F-HR original; 13F-HR/A: `RESTATEMENT` reemplaza, `NEW HOLDINGS` suma salvo que repita ≥ 50 % de los CUSIPs (se trata como reexpresión, con evento). Opciones (`putCall`) y montos `PRN` sólo se cuentan; CUSIPs duplicados se consolidan; value en dólares y un filer en miles sólo se reescala ×1000 con confirmación cruzada contra otros 13F (evento publicado). Acciones Q-o-Q: NEW / ADD (> +0,5 % acciones) / HOLD / REDUCE / SOLD_OUT. CUSIP → ticker por OpenFIGI (lotes de 10, ≤ 25 req/min sin `OPENFIGI_API_KEY`, UA genérico, presupuesto por corrida, bisección ante errores de lote) y ticker → `issuer_cik` por `company_tickers.json`; mapa persistente `data/live/13f/cusip_map.json` (sin seed versionado). Salidas `serving/superinvestors.json` + `serving/managers/{cik}.json`; `GET /api/superinvestors[/{cik}]` == `dist/data/superinvestors.json` / `managers/{cik}.json` con el cruce contra el Radar activo calculado al servir (no toca `rules.py` ni el embudo L0–L5); filtro de Radar `superinvestors_only`; `GET /feed.xml` == `dist/feed.xml` (Atom 1.0: clusters primarios + 13F recientes, enlaces sólo a `PUBLIC_APP_URL` https y sec.gov). Vistas `#/superinvestors` (cruce, consenso, gestores) y `#/superinvestors/{cik}`; bloque 13F en el dossier.
- **Cierre v1 (orden del 2026-12-07):** `.github/workflows/ci.yml` (push / pull_request a `main`): `python -m insider_intel.frozen_guard` (SHA-256 de cada archivo listado en este §2 con su hash; el último hash listado de una ruta es el vigente; LF y CRLF del mismo contenido equivalen porque `golden_manifest.json` se hasheó en un checkout Windows con CRLF y git lo guarda en LF, blob `4552fe42…`), `ruff check .` y `pytest` offline. Acciones en majors Node 24 verificadas en GitHub: `checkout@v7`, `setup-python@v7`, `cache@v6` (restore/save), `upload-artifact@v7`. Simulador de Shumway en `#/research` (`web/shumway.js`, misma fórmula que `quant/survival_bounds.bounds()`; r único para todo faltante no-M&A, M&A en 0 %: 0 % = S1b, −30 % = S2 = S3; `tests/test_research_shumway.py` ejecuta el módulo con Node). Tarjeta Open Graph `web/og-card.png` (fuente `tools/og_card.html`, render con Chromium headless) → `dist/static/og-card.png`. README de portafolio en `README.md`.
- **Visualizaciones (orden del 2026-12-08):**
  - `web/charts.js` es un módulo puro, testeado con Node en `tests/test_web_charts.py`. Calcula el donut Top 8 + Resto sobre `value_usd` exacto: activas = no `SOLD_OUT` y valor > 0, incluidas las de `weight_pct` redondeado a 0; Resto = total − Top 8; el redondeo de mayor resto hace que la leyenda sume 100,0 %. También calcula Top 10, la barra NEW/ADD/HOLD/REDUCE sobre el valor actual (+ conteo SOLD_OUT), los arcos SVG y la validación de ticker `^[A-Z0-9.-]{1,10}$`. La paleta de 8 tokens `--pf-1…8` por tema pasó el validador de daltonismo.
  - `web/tradingview.js` es la única excepción a «enlaces sólo a sec.gov». Contiene el widget oficial Advanced Chart (`s3.tradingview.com` → iframe `www.tradingview-widget.com`), que se carga sólo con el botón «Ver gráfico de precio» del dossier, se reconstruye al cambiar el tema y se desmonta al navegar (`onLeave` / `runCleanups` en `route()`).
  - Prefijo de bolsa: sólo `NASDAQ:`. El «NYSE» de EDGAR incluye NYSE American y Arca (EONR = AMEX:EONR), así que esos tickers van sin prefijo; las clases `BRK-B` pasan a `BRK.B`. `app.js` sigue sin hosts externos (test_live_t5). No hay CSP; `vercel.json` no cambió.

*Fase 6 (T6) cerrada (tag anotado `t6-mvp-v1`; rediseño editorial `8bf2297`).*

*Fase 6 (T6) — MVP Web (2026-12-02):* SPA sin build (`web/index.html`, `web/styles.css`, `web/app.js` como ES module, sin frameworks ni dependencias JS) servida por la misma FastAPI: `GET /` → `web/index.html` y `/static/*` → `web/` (override `INSIDER_INTEL_WEB_DIR`). La SPA sólo consume `/health` y `/api/*` (base configurable en `<meta name="api-base">`), así que puede desacoplarse a otro host (p. ej. Vercel) sin tocar la API. Vistas por hash: `#/radar` (4 niveles + filtros `q`, `c_level_only`, `exclude_fpi`, `min_usd`), `#/company/{issuer_cik}` (dossier: clusters, compras limpias L5 y ruido filtrado con `exclusion_reasons` + evidencia literal), `#/insider/{owner_cik}` y `#/funnel` (embudo en barras CSS + nota metodológica honesta). Todo texto de EDGAR se escapa; sólo se enlaza a `www.sec.gov` / `data.sec.gov`. Levantar: `uvicorn insider_intel.api.app:app --port 8000` → `http://localhost:8000`.

**Reglas sólo de producto (T6, viven exclusivamente en `src/insider_intel/live/`; no tocan el parser `v3`, `market/edgar_master.py`, `lakehouse/`, `quant/` ni el protocolo, y nunca alimentan la investigación 2016–2022):**
- `live_public_offering_override` (`live/rules.py`): motivo `public_offering_live` (nivel L4) si una footnote de transacción **o** de tenencia posterior contiene `price to the public`, `public offering`, `underwriting agreement` o `underwritten offering` (caso `KYMR`, USD 625M de fondos Baker Bros. en una oferta suscrita).
- `LIVE_MAJOR_US_EXCHANGES` (`live/rules.py`) = `MAJOR_US_EXCHANGES` de investigación (2016–2022, congelado) + `TXSE` (Texas Stock Exchange, caso `ET`). `issuer_metadata` recalcula `is_major_us_exchange_current` con esta lista.
- Frescura de `submissions` (`live/sync.py --submissions-max-age-days`, default 30): un JSON cacheado (`data/raw/submissions/` o `data/live/submissions/`) más viejo que el TTL por `mtime` se refresca **sólo** en `data/live/submissions/`; `data/raw/submissions/` nunca se sobrescribe. Si el refresh falla se usa la copia vieja etiquetada `stale_*`.
- API: `exclude_fpi` (default `false`) en `/api/radar/clusters` y `/api/radar/singles`; `is_fpi` siempre viaja en la respuesta (FPI desconocido no se oculta).

*Fase 5 (T5) cerrada (2026-12-02, tag anotado `t5-live-api-baseline`):* monitor incremental EDGAR (`live/`) + API REST de sólo lectura (`api/app.py`).

*Fase 4 (T4) cerrada (2026-12-02, tag anotado `t4-insample-complete` sobre `25143df`):* motor de eventos point-in-time (T4a, `docs/t4a_events_audit.md`), piloto 2019 + 2022 (`docs/t4b_empirical_results_pilot.md`) y serie in-sample contigua 2016–2022 con la Enmienda 03d (`docs/t4b_empirical_results_2016_2022.md`: ninguno de los 4 alfas primarios distinto de cero a FWER 5 %). El holdout `>= 2023q1` sigue cerrado para investigación: la evaluación out-of-sample corre una sola vez y con el protocolo sin cambios (§7 del protocolo).

**Aislamiento estricto de T5 (`data/live/`) respecto de la investigación:**
- T5 (`src/insider_intel/live/`, `src/insider_intel/api/`) descarga filings **actuales** de EDGAR (índices diarios `daily-index/` + feed Atom `getcurrent`) y escribe **sólo** bajo `data/live/` (ignorado por Git): `indexes/`, `raw/filings/`, `submissions/`, `serving/`. Nunca escribe en `data/raw/`, `data/processed/lakehouse/` ni `data/processed/quant/`.
- El pipeline de investigación (`lakehouse/`, `quant/`, `market/`) **nunca** lee `data/live/`, y su muralla del holdout (`HOLDOUT_START = 2023q1`, `--allow-holdout-structure-only`, censura 03c.2) no se modifica. Los filings de `data/live/` son holdout por fecha: no se usan para retornos, umbrales, selección de features ni enmiendas del protocolo.
- T5 reutiliza sin modificarlos el parser `v3` congelado (`form4.py` + `footnote_flags.py`), `is_common_equity_title`, la resolución bitemporal de 4/A (`quant/bitemporal.py`) y la deduplicación económica (`quant/events.window_metrics`). Lectura de `data/raw/submissions/` sólo como caché de metadatos del emisor (read-only).
- Capa de producto **sin precios de mercado**: cero redistribución de `yfinance`; sólo montos y precios declarados en los propios Form 4. Por eso `off_market_price_flag` (03a.2) no se aplica en T5 y se informa como no disponible.
- **Cero scores de caja negra:** los niveles (`primary_cluster`, `watch_cluster_2`, `flagged_identical_price`, `large_single_buy`) son reglas determinísticas publicadas; toda compra descartada expone `exclusion_reasons` y su evidencia literal (texto de footnote, flag o campo del Form 4) y toda fila lleva su URL oficial de la SEC.
- Fair Access en vivo: `--rate` ≤ 6 req/s, caché inmutable en `data/live/` (los índices diarios publicados son definitivos; el feed Atom es volátil y se guarda como *snapshot* por ejecución).

*Fase 3 (T3) cerrada (2026-12-01, tag `t3-market-baseline`):* Security Master EDGAR, factores Kenneth French, precios `yfinance` cacheados y validación anti *ticker reuse* (`docs/t3a_security_master_smoke.md`, `docs/t3b_prices_smoke.md`, `docs/t3b_prices_full_audit.md`). En T4 los precios de `data/raw/prices/` sólo pueden usarse con datos estrictamente anteriores a la entrada para filtros *ex-ante* hasta que se habilite explícitamente el cálculo de retornos.

*Fase 1 (T1) cerrada:* spike EDGAR (`docs/spike_01_report.md`), parser Form 4/4A + Golden Set de 32 filings (`docs/parser_01_audit.md`).

*Fase 2 (T2) cerrada (2026-12-01):* lakehouse in-sample 2019 + 2022 (`docs/pilot_01_descriptive.md`), inspección de precio idéntico (`docs/pilot_identical_price_inspection.md`) y **Pre-Registro Econométrico** (`docs/03_preregistered_protocol.md`). Los trimestres `>= 2023q1` (holdout) sólo pueden ingerirse con `--allow-holdout-structure-only` y únicamente para validar estructura.

**Línea base CONGELADA:** reglas de footnotes `v3` (`src/insider_intel/parsers/footnote_flags.py`), embudo de `src/insider_intel/lakehouse/audit_pilot.py` y `docs/03_preregistered_protocol.md`. No se modifican; un cambio sólo entra como enmienda versionada del protocolo, fechada y previa al resultado que afecta. Hashes SHA-256 al congelar (tag Git `t2-prereg-baseline`):
  * `src/insider_intel/parsers/footnote_flags.py` — `61b800a50ca33d4f1e6da1402dfe3b9794967f05a8d5b76a8f36dec8bbb3af7a`
  * `src/insider_intel/parsers/form4.py` — `576571e35fc0567183a20fdb2dfd5a9eb6e36cb91abad64c3ed5911e0008b178`
  * `src/insider_intel/lakehouse/audit_pilot.py` — `976aa0ef95d405b8b974650f58032cfdce23648fbfb300c1673bf2c1081cc7a4`
  * `docs/03_preregistered_protocol.md` (original, `t2-prereg-baseline`) — `826ece4eecef5d7ce593ff691b1d275751cdaa1fff89cd09c261266b0be9c482`
  * `data/golden/golden_manifest.json` — `f8775acfb098e2ef30d2989b2b5b97204f06faf7b77c0fc5058643634a763565`

**Enmienda 03a (2026-12-01, pre-T4, sin observar retornos):** registrada al final de `docs/03_preregistered_protocol.md` (§ "Enmienda 03a"). Agrega a la elegibilidad el filtro de acción común (`is_common_equity_title`), la exclusión de compras fuera de mercado (`off_market_price_flag`, ±15 % del rango nominal) y reemplaza la clasificación de §6.1 por `validate_prices.py` (guard de *ticker reuse* post-deslistado, cobertura mínima 0,50 y validación a nivel evento). Hash del protocolo con 03a:
  * `docs/03_preregistered_protocol.md` (+ 03a) — `8da8dce6d3d0b54051af5487212937d9c07fc579ddb52b9d457df54f44f152eb`

**Enmienda 03b (2026-12-01, pre-T4, sin observar retornos):** § "Enmienda 03b" del protocolo. El guard post-deslistado sólo bloquea (`ticker_reuse_suspected`) con evidencia adicional: split posterior al corte, precios que no coinciden o ninguna fecha emparejada; si no, el flag queda informativo (OTC con precios coherentes, p. ej. `LMPX`). En T4, `off_market_price_flag` excluye filas antes de contar unidades y materialidad. Hash del protocolo con 03a + 03b:
  * `docs/03_preregistered_protocol.md` (+ 03a + 03b) — `15ed14565b6a58b475873a44a64b999c4f333612a534ccc5dcfc50949c24eb8e`

**Enmienda 03c (2026-12-01, pre-T4b, escrita antes de calcular cualquier retorno):** § "Enmienda 03c" del protocolo. Fija la especificación de T4b: retorno total (dividendos vía `Adj Close / Close`), tramos anclados al cierre previo a `entry_date`, muralla literal del holdout (ningún precio ni factor >= 2023-01-01; eventos censurados), CTPR diario EW + ADDV-weighted (tope 10 %) con costos 0/20/50/100 bps y Deflated Sharpe, $M_2$ limpio (±30 sesiones sin ventana de >= 2 unidades) y emparejamiento sin capitalización, familia BH de §5.3 y cotas de supervivencia refinadas. La muestra 2019 + 2022 sigue siendo piloto (p-valores diagnósticos, no confirmatorios). Hash del protocolo con 03a + 03b + 03c:
  * `docs/03_preregistered_protocol.md` (+ 03a + 03b + 03c) — `0532b6cb3fb8ed53b8d5c50ceac818e521114fce04f7466572f0fc9fff46739d`

**Enmienda 03d (2026-12-02, escrita antes de correr T4a/T4b sobre 2016–2022):** archivo aparte `docs/03d_amendment_insample_2016_2022.md` (el protocolo 03 + 03a + 03b + 03c no cambia). Amplía la muestra a la serie in-sample contigua `2016q1–2022q4` con la especificación 03c (eventos en `data/processed/quant/is_2016_2022/`, piloto congelado), generaliza `year_2022` a una dummy por año (base 2016), reemplaza la estabilidad 2019 vs. 2022 por coeficientes por año fuera de la familia y fija N = 26 para el Deflated Sharpe. Hash:
  * `docs/03d_amendment_insample_2016_2022.md` — `fd9592ddd3c5d587b9b46ab4833c40b683d42596670a2b9d7715a171972af84c`

### PROHIBIDO en la fase actual (no crear ni configurar hasta orden explícita):
- NO crear bases de datos PostgreSQL, ORM, migraciones ni contenedores Docker.
- NO crear dashboards ni frontends adicionales (sin Streamlit ni React). **Excepción T5 (orden del 2026-12-02):** una API REST mínima de **sólo lectura** en FastAPI (`src/insider_intel/api/app.py`) que sirve las tablas de `data/live/serving/`; sin escritura, sin autenticación de usuarios y sin base de datos. **Excepción T6 (orden del 2026-12-02):** el MVP web estático de `web/` (HTML + CSS + JS ES modules, sin build ni dependencias), servido por esa misma API; sin scores, sin precios de mercado y sin promesas de rendimiento. **Excepción T7 (orden del 2026-12-02):** exportación estática de esa misma SPA + datos (`dist/`, Vercel), workflow de GitHub Actions y alertas opt-in de clusters primarios (Telegram / webhook); sin servidor propio, sin base de datos y sin scores.
- NO escribir modelos de Machine Learning, scores heurísticos compuestos ni backtesters (la API de T5 tampoco expone scores: sólo niveles por reglas transparentes).
- Pre-registro cerrado (03 + 03a + 03b + 03c): en T4a el motor de eventos usa precios sólo para filtros *ex-ante*. T4b (orden explícita del 2026-12-01) habilita retornos, BHAR y CTPR **sólo** sobre eventos in-sample con datos de mercado < 2023-01-01: el piloto congelado 2019 + 2022 (`python -m insider_intel.quant.evaluate`) y, por orden del 2026-12-02 y la Enmienda 03d, la serie contigua 2016–2022 (`--quarters 2016q1 … 2022q4 --events-dir data/processed/quant/is_2016_2022`); NUNCA sobre el holdout, sin ajustar umbrales tras ver resultados y sin modelos de ML.
- NO crear carpetas vacías especulativas ni paquetes sin uso inmediato.

---

## 3. Stack Tecnológico y Estructura Mínima

### Stack aprobado (Fase de Investigación / Lakehouse)
- **Lenguaje:** Python 3.11+ (con type hints estrictos).
- **HTTP / Parsing:** `httpx`, `lxml`.
- **Datos analíticos:** `duckdb`, `polars` (o `pyarrow`) sobre archivos `Parquet` locales.
- **Testing y calidad:** `pytest`, `ruff`.
- **Capa de servicio (T5):** `fastapi` + `uvicorn` (API de sólo lectura sobre Parquet de `data/live/serving/`).
- **Interfaz web (T6):** HTML semántico + CSS + JavaScript ES modules en `web/`, servidos por FastAPI (`/` y `/static`); sin bundler, sin framework y sin CDN de terceros.
- **Deploy (T7):** sitio estático en Vercel (`dist/`, generado por `live/export_static.py`), GitHub Actions como scheduler (`.github/workflows/live_sync_deploy.yml`) y `httpx` para las alertas; sin dependencias nuevas.

### Estructura de repositorio permitida
```text
insider-intelligence/
├── CLAUDE.md
├── pyproject.toml
├── .env.example
├── .github/workflows/     # T7: live_sync_deploy.yml (sync -> export -> Vercel -> alertas)
├── docs/                  # Especificaciones, pre-registro, auditorías y guía de deploy T7
├── data/                  # Ignorado por Git (excepto data/golden/)
│   ├── raw/               # Cache inmutable de archivos SEC (.txt, .xml, .zip)
│   ├── processed/         # Tablas Parquet particionadas (investigación)
│   ├── live/              # T5: EDGAR actual aislado (índices, filings, submissions, serving/, state/ de alertas T7)
│   └── golden/            # Fixtures XML reales + JSON de ground truth versionados
├── src/
│   └── insider_intel/
│       ├── edgar/         # Cliente Fair Access, cache y descarga
│       ├── parsers/       # Parser Form 4 / 4A y extractor SGML
│       ├── quality/       # Validaciones, Golden Set y reportes de anomalías
│       ├── lakehouse/     # Descubrimiento (DERA índice), ingesta Parquet y auditoría descriptiva
│       ├── market/        # T3: factores Kenneth French, Security Master EDGAR, precios y validación
│       ├── quant/         # T4: motor de eventos point-in-time, universo ex-ante, auditoría de deslistados
│       ├── live/          # T5: monitor incremental EDGAR -> data/live/serving/; T7: export_static.py, alerts.py, argentina.py, superinvestors.py, feed.py
│       └── api/           # T5: API REST de sólo lectura (FastAPI) sobre data/live/serving/ (+ sirve web/)
├── web/                   # T6: SPA estática del MVP (index.html, styles.css, app.js)
└── tests/

```

---

## 4. Reglas Regulatorias de SEC EDGAR (No Negociables)

Cualquier violación a estas reglas invalida el dataset.

### 4.1. SEC Fair Access Policy

* **User-Agent obligatorio:** Todo request a `sec.gov` o `data.sec.gov` debe leer la variable de entorno `SEC_USER_AGENT` con formato `"Nombre Apellido email@dominio.com"`. Si la variable no existe, el cliente debe fallar rápido (*fail fast*) sin emitir requests. Nunca hardcodear datos personales en el código.
* **Rate limit estricto:** Máximo **8 requests/segundo** (margen de seguridad bajo el límite oficial de 10 req/s), con *exponential backoff* ante códigos `429` o `503`.
* **Caché local obligatoria:** Todo archivo descargado de EDGAR debe guardarse tal cual (*as-filed*) en `data/raw/`. Nunca volver a descargar un recurso que ya exista en caché local.
* **Endpoint correcto:** No iterar `data.sec.gov/submissions/` sobre miles de CIKs para monitoreo en vivo; usar índices diarios/trimestrales o feeds específicos según la fase.
* **URL de filings (observado en el backfill):** primaria = ruta plana canónica de `master.idx` (`/Archives/edgar/data/{cik}/{accession}.txt`); fallbacks = ruta anidada (`/{cik}/{acc_sin_guiones}/{accession}.txt`, que devolvió 504 instantáneos del borde CDN) y la ruta plana bajo el CIK del primer reporting owner. Política rápida: ≤ 2 reintentos cortos (0,5 s / 1,5 s) ante 500/502/504, 0 ante 404, y backoff largo sólo al final si alguna falla fue transitoria. **429/503 siempre conservan el backoff exponencial largo** (son señales de throttling de Fair Access). La ingesta corre por defecto a `--rate 6.0` req/s globales (tope duro 8.0).

### 4.2. Reloj de Observabilidad ($\tau = 0$) — Regla de las 10:00 PM ET

* Bajo **Rule 13(a)(4) de Regulation S-T**, los Forms 3/4/5 enviados hasta las **22:00 ET** reciben la `filingDate` de ese mismo día, aunque el mercado cerró a las 16:00 ET.
* **Regla estricta:** Jamás usar `filingDate` ni `transactionDate` como timestamp de disponibilidad pública en el mercado.
* Extraer siempre `ACCEPTANCE-DATETIME` desde el encabezado SGML (`.txt` / `.hdr.sgml`) o metadatos oficiales, convirtiéndolo explícitamente a UTC y `America/New_York`.
* Mantener siempre separados:
* `transaction_date`: fecha económica de ejecución (para medir concentración temporal real).
* `acceptance_datetime_utc`: instante exacto de observabilidad pública ($\tau = 0$).



### 4.3. Trampas Estructurales de Form 4

* **Joint Filings (falsos clusters):** Un único Form 4 puede declarar hasta 10 `<reportingOwner>` (ej. un fondo, su General Partner y un socio). Nunca contar múltiples `owner_cik` dentro del mismo `accession_number` o compartiendo la misma titularidad indirecta como compradores independientes de un cluster.
* **Roles:** Conservar los flags originales (`isDirector`, `isOfficer`, `isTenPercentOwner`, `isOther`) y `officerTitle` crudo. Separar explícitamente a los **10% Owners** institucionales de los **Officers & Directors**.
* **Form 4/A (Enmiendas — Modelo Bitemporal):** Un Form 4/A no contiene punteros relacionales exactos a las filas que corrige. Nunca sobrescribir ni borrar registros originales en almacenamiento. Conservar cada presentación *as-filed* con su `accession_number` y `acceptance_datetime_utc` para permitir consultas *point-in-time* (`as_of`).
* **Códigos de transacción y Derivados:** Soportar los 20 códigos oficiales de la SEC (`P, S, V, A, D, F, I, M, C, E, H, O, X, G, L, W, Z, J, K, U`). Mantener estrictamente separadas las tablas `<nonDerivativeTransaction>` y `<derivativeTransaction>`. Nunca sumar cantidades ni importes entre acciones comunes y derivados.
* **Footnotes obligatorios:** Preservar el texto completo de todos los `<footnote>` y su mapeo (`footnoteId`) a cada campo/transacción. Son críticos para distinguir compras privadas/PIPEs dentro del código `P`, precios promedio ponderados y planes 10b5-1 pre-2023.
* **Decisión arquitectónica — DERA sólo como índice de descubrimiento (probada en `docs/parser_01_audit.md`):** Los TSV de SEC DERA sufren compactación de columnas dispersas (`NATURE_OF_OWNERSHIP`, `*_FN` desplazados a filas de otras transacciones), corrupción de roles en *joint filings* (flags de varios owners fusionados en uno y NULL en el resto) y redondeo a 2 decimales (`0.001 -> 0.0`), y además omiten `ACCEPTANCE-DATETIME` y `SEC FILE NUMBER`. Por lo tanto, **DERA se usa únicamente como índice de descubrimiento de `ACCESSION_NUMBER`** (y del `ISSUERCIK` necesario para construir la URL), y el archivo crudo `.txt` (SGML + XML) cacheado en `data/raw/filings/` es la **única fuente de verdad** de todas las tablas Parquet del lakehouse.
* **Footnotes de transacción vs. tenencia posterior:** Las referencias dentro de `<postTransactionAmounts>` describen la tenencia resultante (DRIP, RSUs, cuentas agregadas), no la compra. Los flags de naturaleza de la compra (`10b5_1`, `weighted_avg`, `private_placement_or_offering`, `automated_plan`, `units_or_nav`) se evalúan sólo sobre footnotes de transacción. Los flags que describen al reportante o al filing (`no_discretion`, `amendment_reason`) se evalúan sobre transacción + tenencia posterior + `<remarks>`.
* **10b5-1 a nivel filing vs. transacción:** `filing_aff_10b5_one` (checkbox XML, tri-estado, tabla `filings`) y `tx_fn_mentions_10b5_1` (mención en footnotes de transacción, tabla `nonderiv_transactions`) son señales distintas y nunca se fusionan en una sola columna.
* **Rule 10b5-1 (`<aff10b5One>`):** El checkbox XML es obligatorio recién desde el **1 de abril de 2023**. Almacenar el campo como tri-estado (`true`, `false`, `null / pre_regime`); nunca interpretar su ausencia antes de abril 2023 como "operación discrecional confirmada".

### 4.4. Reglas empíricas confirmadas (Spike 01 — `docs/spike_01_report.md`)

* **Normalización booleana universal:** El XML y DERA mezclan codificaciones (`AFF10B5ONE` en 2024Q2: `'0'`, `'false'`, `'1'`, `'true'`, NULL; flags de rol `1/0` vs `true/false`). Todo booleano de Form 4 / DERA (`aff10b5One`, `isDirector`, `isOfficer`, `isTenPercentOwner`, `isOther`, `equitySwapInvolved`, `notSubjectToSection16`) se normaliza estrictamente: `{'1', 'true'} -> True`, `{'0', 'false'} -> False`, vacío/ausente `-> None`. Cualquier otro valor -> `None` + evento de calidad `unexpected_boolean` (nunca adivinar).
* **Bug histórico de `RPTOWNER_RELATIONSHIP` en DERA:** Nunca hacer `.split(",")` ingenuo. En 2019Q2 existen 761 filas sin coma (`'DirectorOther'`, `'TenPercentOwnerOther'`, `'Director,OfficerOther'`, ...). En DERA, detectar flags por subcadena canónica (`Director`, `Officer`, `TenPercentOwner`, `Other`); en el parser, la fuente de verdad son siempre los 4 tags booleanos explícitos del XML.
* **Contexto completo por transacción:** Cada transacción lleva la unión ordenada y sin duplicados de **todos** los `footnoteId` referenciados en cualquier sub-elemento (`securityTitle`, `transactionDate`, `deemedExecutionDate`, `transactionCoding`, `transactionTimeliness`, `transactionShares`, `transactionPricePerShare`, `transactionAcquiredDisposedCode`, `sharesOwnedFollowingTransaction`, `directOrIndirectOwnership`, `natureOfOwnership`, y equivalentes de derivados), con su texto pasado por `html.unescape()` (DERA y algunos XML traen entidades doblemente escapadas como `&quot;`), más el texto de `<remarks>` del filing.
* **Filtros de higiene como flags analíticos (nunca borrar datos crudos):** Toda transacción `P` se conserva *as-filed* y se acompaña de flags explícitos: `is_acquisition` (`A`), `has_valid_positive_price`, `has_valid_positive_shares`, `filing_lag_days`, `is_late_filing_gt_365d`, `is_investment_company_or_bdc` (prefijo `811-` o `814-` en `SEC FILE NUMBER` del encabezado SGML) y clasificación de rol que separa `Other only` y `10% Owner only` de `Officer/Director`. Conteos observados de filas `P` problemáticas (2019Q2 / 2024Q2): precio NULL 40 / 47 (todas con footnote de precio), precio 0 155 / 46, no-adquisición 26 / 17, `TRANS_DATE` > 2 años antes del filing 46 / 51.
* **Concentración extrema por emisor:** Un solo emisor puede dominar un trimestre (Hyster-Yale `0001173514`: 32,95 % de las filas `P` de 2019Q2, 740 filings, todos con footnote 10b5-1 y rol mayoritario `Other`, compras de un grupo familiar bajo plan). Todo conteo agregado debe reportarse también por emisor y con/sin los emisores dominantes.

* **Compras por plan sin footnote (`docs/smoke_l4_inspection.md`):** Hay compras `P` de planes (directores, DRIP, payroll) que no traen ninguna footnote que lo diga (York Water: 16 insiders con cantidades de 0,005 a 271 acciones al mismo precio exacto). Dos señales estructurales, ambas como flags y nunca como borrado de filas:
  * `is_fractional_shares` (tabla `nonderiv_transactions`): `True` si `shares` tiene parte decimal no nula (comparación exacta en `Decimal`: `4.519 -> True`, `100.0 -> False`), `None` si `shares` es nulo. El embudo descriptivo lo usa en el **Nivel 5** (L4 + acciones enteras).
  * **Rule 16a-3(g)** (`16a-3\s*\(\s*g\s*\)`, tolerante a espacios) alimenta `fn_mentions_automated_plan`: la fecha de ejecución la fija el plan, no el insider (ACNB). Reglas de footnotes `v2`.
  * **Reglas `v3` (congeladas, `docs/pilot_identical_price_inspection.md`):** `rights offering` y `securities purchase agreement` → `fn_mentions_private_placement_or_offering`; `share ownership plan`, `stock purchase plan` y `reinvestment of dividends` → `fn_mentions_automated_plan` (todas sólo sobre footnotes de transacción). Única excepción al aislamiento de §4.3: `directed share program` e `initial public offering` también se leen de footnotes de tenencia posterior para `private_placement_or_offering` (Beyond Meat); DRIP / 10b5-1 / RSU en tenencia posterior siguen sin disparar flags de naturaleza de la compra.
  * Diagnósticos pendientes para el pre-registro, no reglas todavía: clusters con precio idéntico exacto entre todos los compradores (DNB Financial; inspección literal en `docs/pilot_identical_price_inspection.md`, generada por `inspect_identical_price.py`) y enmiendas 4/A que duplican al Form 4 original dentro del mismo episodio (Ambac, Isabella).
* **Embudo descriptivo (`audit_pilot.py`):** el **Nivel 1** exige `0 <= filing_lag_days <= 365` además de los flags de higiene: excluye tanto filings > 365 días tarde como filas con `filing_lag_days < 0` (`transaction_date` posterior a la fecha del filing). La Sección 4 compara el Top 10 de emisores en **Nivel 0 vs. Nivel 5** (resultado final del embudo), y la Sección 2.1 incluye la tabla de sensibilidad de clusters L5 ≥ 3 a filtros **candidatos** (frescura ≤ 15 / ≤ 30 días, materialidad, exclusión de precio idéntico, composición C-level), que no son reglas pre-registradas.

### 4.4.1. DERA nunca es fuente de verdad (Parser 01 — `docs/parser_01_audit.md`)

La reconciliación campo por campo del Golden Set (32 filings, 1948 comparaciones) contra los TSV de DERA confirmó defectos sistemáticos de DERA. Regla: **el XML as-filed es la única fuente de verdad**; DERA sólo se usa para descubrir/seleccionar `accession_number` y como control cruzado, nunca como valor final de:

* **Montos (`TRANS_SHARES`, `TRANS_PRICEPERSHARE`, `SHRS_OWND_FOLWNG_TRANS`, etc.):** DERA redondea a 2 decimales half-up (30 casos en el Golden Set; ej. `8.2992 -> 8.3`). Un precio `0.001` aparece como `0.0` en DERA, fabricando falsos "precio cero". Además serializa enteros como float (`25000.0`).
* **`NATURE_OF_OWNERSHIP` y sus footnotes:** cuando una transacción no trae `<natureOfOwnership>` (típicamente tenencia directa `D`), DERA compacta hacia arriba los valores de las filas siguientes, asignando a transacciones la naturaleza de tenencia y el `NATURE_OF_OWNERSHIP_FN` de otras (observado en 2019Q2 y 2024Q2).
* **Roles en joint filings (`RPTOWNER_RELATIONSHIP`):** cuando los owners de un mismo filing declaran tags de relación distintos/parciales, DERA puede fusionar los flags en el primer owner y dejar NULL al resto (ej. `0001437749-24-011739`: XML `Director` / `TenPercentOwner` -> DERA `Director,TenPercentOwner` / NULL). Los roles se toman siempre de los 4 tags booleanos por `<reportingOwner>` del XML.
* **Texto de footnotes:** DERA envuelve algunos campos con comillas estilo CSV (`"..."` con `""` internas) dentro de un TSV; desescapar antes de comparar y preferir el texto del XML.

Cualquier dataset derivado debe construirse parseando el XML; toda diferencia XML vs DERA se registra (clasificada como `normalized`, `dera_rounded` o `mismatch`), nunca se "corrige" silenciosamente en ninguna de las dos direcciones.

### 4.5. Brecha de DERA en $\tau = 0$

* Los Form 3/4/5 Data Sets de DERA (`https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/<YYYY>q<N>_form345.zip`; la ruta antigua `form-345-data-sets/` devuelve 404) **no contienen `ACCEPTANCE-DATETIME`**: `SUBMISSION.tsv` sólo trae `FILING_DATE` (= `FILED AS OF DATE`). DERA nunca puede usarse sola como reloj de observabilidad. En la Fase T2 deberá enriquecerse cada `accession_number` con `ACCEPTANCE-DATETIME` desde los encabezados SGML (`.txt` / `.hdr.sgml`) o desde `data.sec.gov/submissions/` (respetando §4.1).

---

## 5. Integridad de Datos y Guardrails Econométricos

* **Identificadores primarios:** Usar `issuer_cik` (10 dígitos con ceros a la izquierda) y `accession_number` como claves regulatorias primarias. Nunca usar `ticker` como llave primaria.
* **Cero Look-Ahead Bias:** Toda transformación histórica (enmiendas, mappings de tickers, fundamentales XBRL, métricas de rareza) debe respetar estrictamente el timestamp `as_of <= acceptance_datetime_utc`.
* **Holdout bloqueado (2023–2026):** El período **2023-01-01 en adelante** está reservado como muestra *out-of-sample* final. Queda prohibido calcular retornos, ajustar umbrales o seleccionar features usando datos de 2023–2026 hasta que el protocolo pre-registrado esté formalmente congelado. (Sí se permite inspeccionar estructura XML de 2024+ únicamente para validar el parser y el esquema `<aff10b5One>`).
* **Métricas bien definidas:** No usar `shares_bought / shares_before` sin acotar (división por cero en compras iniciales); usar `shares_bought / shares_after` junto con un flag booleano `is_initial_position`. El ratio sólo se calcula cuando `shares_owned_following >= shares > 0`; en el resto de los casos queda `None` con evento de calidad (en datos reales existen filas `P` con `shares_after < shares_bought`: 6 en 2019Q2, 3 en 2024Q2).
* **Hygiene flags, no filtros:** Las condiciones de §4.4 (precio nulo/cero, no-adquisición, filing tardío, BDC/fondo, rol `Other only` / `10% Owner only`) se materializan como columnas booleanas. Excluir filas es una decisión del protocolo pre-registrado, nunca del parser ni de la ingesta.

### 5.1. Decisión P0 — Fuentes de datos de mercado para T3 (Opción A: USD 0)

Fijado al cierre de T2 (no ejecutar todavía: sigue prohibido descargar precios hasta congelar el pre-registro). La Fase 3 (T3) usará **sólo fuentes gratuitas**: SEC EDGAR (identidad del emisor, eventos corporativos), **Kenneth French Data Library** (factores y portafolios de referencia) y **`yfinance`** con caché local inmutable (mismas reglas que `data/raw/`: nunca re-descargar lo cacheado). Por la debilidad conocida de estas fuentes, T3 tiene dos guardrails **obligatorios** antes de cualquier estimación:

* **Validación cruzada precio Form 4 vs. mercado (*ticker reuse*):** para cada `issuer_cik` mapeado a un ticker, comparar el `transactionPricePerShare` declarado contra el rango de mercado del mismo día (± tolerancia pre-registrada). Discrepancias sistemáticas indican que el ticker fue reutilizado por otra empresa o que el mapeo CIK → ticker es incorrecto; esos emisores se marcan y se excluyen por regla pre-registrada, nunca a mano.
* **Auditoría explícita de atrición / deslistados:** identificar vía EDGAR los Form 25 (deslistado) y Form 15 (baja de registro) de cada emisor de la muestra y reportar la atrición por año y causa. Los retornos faltantes por deslistado se tratan con cotas de sensibilidad tipo **Shumway (1997)** (retorno de deslistado imputado, p. ej. −30 % para deslistados por performance, con escenarios alternativos) frente al sesgo de supervivencia de `yfinance`, que sólo cubre tickers vigentes.

---

## 6. Estándares de Ingeniería y Calidad

* **Cero errores silenciosos:** Ante un campo malformado, precio faltante, fecha incoherente o XML inesperado, nunca descartar la fila en silencio ni rellenar con `0`. Registrar el incidente en una estructura de eventos de calidad (`data_quality_events`) con `accession_number`, severidad y detalle.
* **Trazabilidad total:** Cada fila procesada debe conservar `accession_number` y ruta/URL al documento original de EDGAR para auditoría manual inmediata.
* **TDD basado en Golden Set:** Toda modificación al parser debe acompañarse de fixtures reales en `data/golden/` y pasar `pytest` sin regresiones.
* **Higiene de Git:** Nunca commitear `.env`, archivos en `data/raw/` ni archivos `Parquet` grandes.

---

## 7. Protocolo de Trabajo para Claude Code

1. **Un objetivo por tarea:** Implementá únicamente el alcance pedido en el prompt activo. Si detectás dependencias nuevas o cambios estructurales, preguntá antes de modificar la arquitectura.
2. **Validación antes de cerrar:** Ejecutá `pytest` y `ruff check` al finalizar cada cambio y mostrá la salida real.
3. **Reporte para auditoría:** Al terminar cada tarea de datos o parsing, entregá siempre:
* Archivos creados o modificados.
* Resultado de tests.
* Conteo real de anomalías, nulos y casos borde encontrados en los datos descargados (sin maquillar ni omitir fallos).



```
