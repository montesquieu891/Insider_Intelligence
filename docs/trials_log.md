# Log de ensayos (append-only, protocolo §5.3)

Cada corrida de evaluación agrega una línea. La lista de configuraciones se escribe la primera vez que aparece su hash. $N$ del Deflated Sharpe = número de portafolios brutos distintos evaluados.

## Conjunto de configuraciones `78fe2d32e4bc2aa3` (T4b)

- CTPR price_ge_5 ew H=20
- CTPR price_ge_5 ew H=60
- CTPR primary addv H=20
- CTPR primary addv H=60
- CTPR primary ew H=20
- CTPR primary ew H=60
- CTPR s1_mat_b ew H=20
- CTPR s1_mat_b ew H=60
- CTPR s2_with_identical ew H=20
- CTPR s2_with_identical ew H=60
- CTPR s3_2plus ew H=20
- CTPR s3_2plus ew H=60
- CTPR year_2019 ew H=20
- CTPR year_2019 ew H=60
- CTPR year_2022 ew H=20
- CTPR year_2022 ew H=60

- 2026-12-01T17:26:10-03:00 · T4b `evaluate` · config `78fe2d32e4bc2aa3` · N portafolios brutos = 16 · commit `4a90aeed3f79` · protocolo `0532b6cb3fb8ed53`
- Nota (2026-12-01): antes de esta línea hubo 2 corridas de depuración del mismo conjunto `78fe2d32e4bc2aa3` (17:20, abortada por una aserción de holdout mal formulada; 17:21, completa, salidas fuera del repo). Mismas 16 configuraciones: N no cambia. Entre esa corrida y la oficial sólo cambiaron textos del reporte, estilo (`ruff`) y tests; ningún umbral ni especificación.
