# Enmienda 03d — Muestra in-sample contigua 2016–2022 (pre-T4a/T4b ampliados)

**Fecha:** 2026-12-02. Escrita y commiteada **antes** de correr el motor de eventos T4a sobre `2016q1–2022q4` y antes de calcular cualquier retorno, BHAR o alfa de los años 2016, 2017, 2018, 2020 y 2021. Al escribirla sólo se conocían los resultados del piloto `2019 + 2022` (`docs/t4b_empirical_results_pilot.md`).

**Origen:** orden explícita del investigador (2026-12-02) de parametrizar T4a/T4b y correrlos sobre 2016–2022, una vez terminado el backfill.

**Forma:** archivo aparte, como prevé la regla de enmienda (`03a_…`, `03b_…`). `docs/03_preregistered_protocol.md` (+ 03a + 03b + 03c) no se modifica. Ambos hashes figuran en `CLAUDE.md` §2.

## 03d.1 Muestra y estatus inferencial

- **Trimestres:** los 28 de `2016q1` a `2022q4`.
  - Ingeridos con el parser congelado (`form4-0.1.0`, reglas de footnotes `v3`) y sin cambios de reglas.
  - `2019` y `2022` son los mismos trimestres del piloto, ya ingeridos.
- **Eventos:** el motor T4a corre sin cambios (protocolo 03 + 03a + 03b) sobre los 28 trimestres.
  - Escribe en `data/processed/quant/is_2016_2022/`.
  - Los eventos del piloto en `data/processed/quant/` quedan congelados y no se sobrescriben.
  - El refractario y la deduplicación ahora cruzan los límites de año; en el piloto no podían hacerlo porque los años no eran contiguos.
- **Precios:** la misma caché de `yfinance`, extendida desde `2015-06-01` (`prices --extend-cached`). `validate_prices` se corrió sobre los 28 trimestres. La muralla del holdout de 03c.2 no cambia: ningún precio ni factor con fecha ≥ 2023-01-01 se lee.
- **Estatus:** es la serie in-sample contigua multi-año que exige §5.1. La especificación sigue siendo la de 03c, con ponderación ADDV en lugar de VW y emparejamiento sin capitalización. Los resultados son la inferencia in-sample **con la especificación 03c**, no la especificación completa de §5.2.

## 03d.2 Controles de año

- `year_2022` (03c.4) se generaliza a **una dummy por año de la muestra salvo el primero** (`year_2017 … year_2022`, base 2016), en la regresión de H2 y en la de H3.
- En la robustez con efectos fijos de mes se eliminan **todas** las dummies de año, porque son colineales con esos efectos.
- En el piloto esta regla se reduce exactamente a `year_2022`.

## 03d.3 Estabilidad temporal (fuera de la familia)

- Reemplaza "estabilidad 2019 vs. 2022" (03c.5).
- **Prueba:** regresión de `bhar_mkt_H` sobre las dummies de 03d.2 (base 2016), con errores agrupados emisor × año-mes. Da un coeficiente por año 2017–2022 en $H \in \{20, 60\}$.
- **Reporte:** cada coeficiente va con su p crudo y un q de familia extendida sólo informativo. Ninguno entra en la familia secundaria.
- **CTPR por año:** se estima un α CTPR EW de 7 factores por año (`year_2016 … year_2022`), como descriptivo fuera de la familia.

## 03d.4 Deflated Sharpe y log de ensayos

- $N$ = portafolios brutos evaluados = (2 primarios + S1–S3 + precio ≥ US$ 5 + 7 años) × 2 horizontes = **26**.
- `docs/trials_log.md` registra la corrida con la muestra (`sample 2016q1..2022q4`) y su propio hash de configuración.
- La evaluación corre **una vez**. Cualquier re-corrida queda en el log de ensayos.

## 03d.5 Sin cambios

Sigue igual todo lo demás de 03 + 03a + 03b + 03c:

- **Familias de tests:**
  - familia primaria de Holm: α de 7 factores en {EW, ADDV} × {20, 60};
  - familia secundaria BH: los 10 tests de §5.3.
- **Retornos y portafolios:**
  - horizontes;
  - costos 0/20/50/100 bps;
  - Newey-West con 5 rezagos;
  - tope ADDV del 10 %.
- **$M_2$ y emparejamiento:**
  - limpieza de $M_2$ a ±30 sesiones;
  - emparejamiento óptimo dentro del trimestre con caliper 0,25 DE.
- **Supervivencia:** escenarios de 03c.6, aplicados a los eventos faltantes de la muestra ampliada.
- **Universo y umbrales:** sin cambios de umbrales.

## 03d.6 Limitaciones conocidas antes del resultado

- **Precios de deslistados:** `yfinance` no tiene historia de los tickers deslistados.
  - En `price_validation_summary` (28 trimestres), 1.894 emisores quedan como `no_price_data_delisted`; 748 de ellos tienen algún cluster de ≥ 3 unidades.
  - Reintentar desde 2015 recuperó sólo 11 emisores.
  - Se espera más pérdida por supervivencia en 2016–2018 que en el piloto. Se reporta con las cotas de 03c.6, sin otra imputación.
- **Re-corrida del piloto con la caché extendida:** con el código parametrizado, el piloto reproduce los mismos 4.984 retornos de eventos con los mismos estados.
  - Las cifras se mueven ≤ 0,04 pp por el re-download de `Adj Close`.
  - La única diferencia de conteo es 1 emisor en las ventanas multi-unidad (1.475 → 1.474).
  - Los resultados congelados del piloto no se reemplazan.
