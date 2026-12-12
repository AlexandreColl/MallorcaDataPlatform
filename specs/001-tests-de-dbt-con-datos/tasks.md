# 001 · Tareas

Cada tarea es un cambio que se puede revisar solo, en el orden en que se hace. Dice qué criterios cubre y se marca
cuando se fusiona.

- [x] **T1.** Medir el warehouse local y escribir `dbt/sample/selection.yml`. Añadir `core.cli record-dbt-sample` y
  `make dbt-sample`, y grabar la muestra con su README de atribuciones. Tests de que la grabación es determinista,
  del tamaño, de las columnas frente al DDL y de las fuentes del catálogo. (C3, C4)
- [ ] **T2.** Job `dbt build (sample)` con `timeout-minutes: 10`, que carga la muestra, ejecuta `dbt build` y pasa el
  test de que ningún mart sale vacío. Añadir `may_be_empty` donde haga falta, con su motivo. (C1, C2, C14)
- [ ] **T3.** Las dos tandas: el test de los incrementales y del snapshot, y el test de una sola versión vigente en
  `snap_locations`. `tests/test_specs.py` busca también en `dbt/snapshots`. (C5, C6)
- [ ] **T4.** Unit tests de la NOAA, del cambio de hora y de las olas de calor marinas. (C7, C8, C9)
- [ ] **T5.** Unit tests de `source_health`, de las anomalías mensuales, de las correcciones y de la completitud.
  (C10, C11, C12, C13)
- [ ] **T6.** `dbt/README.md`, CHANGELOG y el bloque D del roadmap. Proponer el check obligatorio en
  `scripts/github-setup.sh`.
