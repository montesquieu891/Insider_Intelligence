# Insider Intelligence

Laboratorio de investigación reproducible sobre las compras de insiders que se declaran en
**SEC EDGAR** (Form 4), extendido a un producto web en vivo. Usa sólo datos oficiales de la SEC,
reglas publicadas y ningún score de caja negra. No promete rendimientos.

- **En vivo:** <https://insider-intelligence-gules.vercel.app>
- **Feed Atom** (clusters primarios y movimientos 13F): <https://insider-intelligence-gules.vercel.app/feed.xml>
- **Costo de operación:** USD 0 / mes (GitHub Actions + plan gratuito de Vercel + APIs públicas).

> El estudio 2016–2022 **no encontró alfa** capturable después de abrir la posición. El producto
> se diseñó a partir de ese resultado: muestra *cuándo* se hizo pública una compra y por qué
> regla pasa o no pasa, y deja la decisión al lector.

---

## Hallazgos del estudio 2016–2022 (in-sample, pre-registrado)

Fuente literal: [`docs/t4b_empirical_results_2016_2022.md`](docs/t4b_empirical_results_2016_2022.md)
(protocolo `03` + enmiendas `03a`–`03c` + `03d`, todas escritas **antes** de calcular retornos).
Muestra: 1.082 eventos primarios invertibles, 28 trimestres.

| Medida | Valor | Lectura |
|---|---|---|
| Salto de apertura (cierre previo → apertura de la entrada) | **+1,10 %**, t = 4,25 (p = 5,7×10⁻⁵, n = 1.079) | El componente robusto, pero **no capturable**: se produce antes de la primera apertura en la que se puede comprar. |
| BHAR ejecutable vs. mercado, H = 20 | +0,61 %, t = 0,74 (p = 0,4585) | Indistinguible de cero. |
| BHAR ejecutable vs. mercado, H = 60 | +3,56 %, t = 1,43 (p = 0,1562) | No significativo. |
| Alfas CTPR de 7 factores (EW/ADDV × H = 20/60) | **p_Holm = 0,9140** en los 4 | Ningún alfa primario es distinto de cero a FWER 5 %. |
| Deflated Sharpe (N = 26 ensayos registrados) | 0,00 | El mejor Sharpe bruto no sobrevive a la deflación. |
| Cota de supervivencia (Shumway, S3) | BHAR H = 20: +0,61 % → −2,70 %; H = 60: +3,56 % → −0,97 % | Con deslistados imputados, el BHAR medio se vuelve negativo. |
| Holdout 2023–2026 | **muralla intacta**: última barra leída 2022-12-30, 0 intentos de red | Ningún dato posterior a 2022 entró al estudio. |

En `#/research` está el estudio completo: la anatomía del retorno en tres tramos, H1/H2, la erosión
del Sharpe por costos y los coeficientes por año. Incluye también un **simulador de la cota de
Shumway**: el retorno imputado de deslistado se mueve de 0 % a −100 % y el BHAR ajustado de H = 20 y
H = 60 se recalcula al instante. Usa la misma fórmula que `quant/survival_bounds.py`, y un test
verifica que reproduce al centésimo los valores publicados.

## Los cinco módulos

| Módulo | Ruta | Qué hace |
|---|---|---|
| **Market Radar L0–L5** | `#/radar` | Compras abiertas (`P`) de los últimos 14 días, clasificadas por reglas publicadas: cluster primario, cluster de 2 insiders, precio idéntico marcado y compra individual grande. Hora de aceptación de EDGAR en hora de Nueva York; los filings *pre-market* se marcan en ámbar. Dossier por emisor (`#/company/{cik}`, con gráfico de precio de TradingView opcional, cargado sólo a pedido) y por insider. |
| **Embudo auditable** | `#/funnel` | De las filas `P` crudas (L0) a las compras limpias (L5), con el conteo y el motivo de exclusión de cada nivel. Nada se borra: el ruido queda visible y con la evidencia literal del filing. |
| **Estudio 2016–2022** | `#/research` | Los resultados del estudio pre-registrado, copiados literalmente del reporte congelado, con el simulador de Shumway. |
| **Argentina HFIAA 2026** | `#/argentina` | 19 emisores argentinos listados en EE. UU. Desde marzo de 2026, la regla HFIAA obliga a los insiders de *foreign private issuers* a presentar Form 4. Todo Form 4, con filtrado mínimo: 10b5-1, 4/A, C-level o pre-market son etiquetas, nunca filtros. |
| **Superinvestors** | `#/superinvestors` | 50 gestores curados con 13F-HR (5 LatAm/EM): posiciones de los dos últimos trimestres, acciones Q-o-Q (NEW / ADD / HOLD / REDUCE / SOLD_OUT) el **cruce 13F × Form 4** con el Radar activo y, por gestor, un donut de composición (Top 8 + Resto) con la rotación del trimestre. |

## Arquitectura (USD 0 / mes)

```
  SEC EDGAR (data.sec.gov / www.sec.gov)          OpenFIGI (CUSIP -> ticker, opcional)
  submissions, Form 4/4A, 13F-HR, índices         lotes de 10, UA genérico, presupuesto
            │  ≤ 8 req/s, SEC_USER_AGENT                       │
            └──────────────────────┬───────────────────────────┘
                                   ▼
  GitHub Actions · live-sync-deploy (cron hábil 08:45 ET + post-cierre)
  ┌────────────────────────────────────────────────────────────────────┐
  │ actions/cache: data/live/{raw,indexes,submissions,state,13f}       │
  │   → sync incremental (sólo filings nuevos) → reglas L0–L5          │
  │   → watchlist Argentina → Superinvestors 13F → export_static       │
  └────────────────────────────────────────────────────────────────────┘
                                   │  dist/ (HTML + JSON + feed.xml)
                                   ▼
  Vercel (sitio estático)                    FastAPI local (opcional)
  index.html · static/ · data/*.json         uvicorn insider_intel.api.app:app
  feed.xml · vercel.json (headers)           mismo contrato: GET /api/* == dist/data/*
```

- **Un solo contrato de datos:** la API y el export estático usan los mismos builders de payload,
  y los tests verifican que `GET /api/...` y `dist/data/...` son idénticos.
- **SPA sin build:** `web/` es HTML, CSS y ES modules sin frameworks ni dependencias JS. En
  modo estático replica en el navegador los filtros y la paginación de la API.
- **CI** (`.github/workflows/ci.yml`): `ruff`, la suite offline y el guard SHA-256 de la línea base
  congelada en cada push o pull request a `main`.

## Decisiones de rigor

- **Sin ML ni cajas negras.** Cada compra pasa o no pasa por reglas escritas, versionadas y visibles en
  la interfaz. No hay score, ranking opaco ni predicción.
- **Sin `yfinance` en producción.** Los precios cacheados de `yfinance` sólo alimentaron el estudio
  congelado (T3/T4). El producto en vivo lee sólo EDGAR y, para mapear CUSIP → ticker, OpenFIGI.
- **Pre-registro y holdout.** El protocolo y cada enmienda se escribieron y commitearon antes de los
  resultados que afectan. El período 2023–2026 queda cerrado, con hashes SHA-256 en `CLAUDE.md`
  verificados por `python -m insider_intel.frozen_guard` en CI.
- **Las anomalías reales de EDGAR se publican, no se esconden:**
  - Form 4/A deduplicados bitemporalmente.
  - Filas `P` con precio nulo o cero, *lag* negativo o más de 365 días tarde, marcadas con flags y nunca borradas.
  - 13F con `value` en miles reescalado sólo con confirmación cruzada.
  - 13F-HR/A `NEW HOLDINGS` que repite la cartera, tratado como reexpresión.
  - Lotes de OpenFIGI que fallan, resueltos por bisección.

  Cada caso deja un evento visible en la UI o en el JSON.
- **Seguridad:**
  - Todo texto de EDGAR se escapa contra XSS.
  - Los enlaces a datos apuntan sólo a `www.sec.gov` / `data.sec.gov`.
  - La única pieza de terceros es el gráfico de precio del dossier: el widget oficial de
    TradingView (`s3.tradingview.com`), aislado en `web/tradingview.js`. Se carga sólo si el
    visitante lo abre, recibe un ticker validado con regex estricta y no forma parte de los datos auditados.
  - Cero secrets en el repo; los headers `nosniff`, `no-referrer` y `DENY` se configuran en Vercel.

## Quickstart

Requisitos: Python ≥ 3.11 y Node (sólo para el test del simulador de Shumway).

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"

# Tests offline: cada test corre bajo un socket guard (cualquier conexión falla el test)
python -m pytest -q
ruff check .
python -m insider_intel.frozen_guard  # SHA-256 de la línea base congelada (CLAUDE.md)

# Servidor local (FastAPI + SPA). /api/research funciona sin sync previo.
uvicorn insider_intel.api.app:app --port 8000     # -> http://localhost:8000

# Sync en vivo contra EDGAR (requiere identificarse ante la SEC, ver .env.example)
export SEC_USER_AGENT="Nombre Apellido email@dominio.com"
python -m insider_intel.live.sync --days 14 --intraday

# Export estático (lo mismo que publica el workflow en Vercel)
python -m insider_intel.live.export_static --serving-dir data/live/serving --web-dir web --out-dir dist
python -m http.server 3000 -d dist                # -> http://localhost:3000
```

La guía operativa del deploy (secrets, Vercel, alertas) está en
[`docs/t7_deploy_guide.md`](docs/t7_deploy_guide.md).

## Estructura

```
src/insider_intel/
  edgar/        cliente SEC (rate limit, User-Agent obligatorio)
  quality/      construcción y conciliación del Golden Set
  parsers/      parser Form 4/4A + reglas de footnotes v3        (congelado)
  lakehouse/    ingesta DERA + embudo descriptivo L0–L5           (congelado)
  market/       security master, factores, precios del estudio    (congelado)
  quant/        motor de eventos, CTPR, Shumway, Deflated Sharpe  (congelado)
  live/         sync incremental, reglas, Argentina, 13F, export, alertas, feed
  api/          FastAPI de sólo lectura + research_2016_2022.json
  frozen_guard.py  verificación SHA-256 de la línea base
web/            SPA (index.html, app.js, charts.js, shumway.js, tradingview.js, styles.css, og-card.png)
tests/          suite offline con socket guard
docs/           protocolo pre-registrado, enmiendas, auditorías y reportes
tools/          fuente HTML de la tarjeta Open Graph
```
