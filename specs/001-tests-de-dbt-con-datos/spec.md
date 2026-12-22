# 001 · Los tests de dbt prueban datos reales en cada PR

- **Estado:** Hecha
- **Fecha:** 2026-12-12
- **PR:** [#205](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/205) (T1), [#206](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/206) (T2), [#207](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/207) (T3), [#208](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/208) (T4), [#209](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/209) (T5), [#210](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/210) (T6)

## Problema

El job `dbt build (empty warehouse)` del CI construye los 85 modelos sobre tablas vacías. Sin filas, los 108 tests
de datos pasan siempre. En un PR solo comprueban algo los contratos de los marts (columnas y tipos) y los 21 unit
tests. Los tests de datos solo ven filas reales en producción, dentro del DAG de cada noche, en el E2E semanal y en
los PR a `main`. Un error de lógica en un mart puede llegar a `develop` sin que nada lo vea, y aparece después en
`ops.dbt_runs` o en la web.

Además:

- La parte incremental de `fct_observations`, `agg_daily_metrics` y `fct_bike_stations_hourly` no tiene ningún test
  con datos. El segundo `dbt build` del CI ejecuta su SQL, pero sin filas.
- 38 de los 57 modelos intermedios y marts no tienen unit tests. Entre ellos están los de más lógica: el valor
  definitivo o provisional de la NOAA, los días de 23 y 25 horas, las olas de calor marinas, el SLA de las fuentes,
  las anomalías frente al mismo mes y los valores corregidos.
- El snapshot `snap_locations` no tiene tests.

## Objetivo

Un PR que cambia dbt construye y prueba sus modelos sobre una muestra pequeña del warehouse real. Así, un error de
lógica hace fallar el PR en lugar de la ejecución de la noche. La parte incremental, el snapshot y los modelos con
más lógica quedan probados.

## Criterios de aceptación

- **C1.** En cada PR que cambia dbt, el CI construye los modelos sobre una muestra grabada del warehouse real (las
  tablas de silver, quality y ops que lee dbt) y ejecuta sus tests de datos. Un test que falla con la muestra hace
  fallar el PR.
- **C2.** Después de construir sobre la muestra, cada mart construido tiene al menos una fila. Un mart vacío hace
  fallar el job, salvo que su YAML diga por qué puede estarlo.
- **C3.** La muestra se graba con un comando (`make dbt-sample`) desde el warehouse local, según una selección
  versionada de fuentes, entidades y días. Grabar dos veces los mismos datos da ficheros idénticos.
- **C4.** La muestra ocupa menos de 5 MB, sus columnas coinciden con las tablas del warehouse
  (`core/sql/warehouse.sql`) y solo contiene fuentes del catálogo sin datos personales.
- **C5.** Construir la muestra en dos tandas deja `fct_observations`, `agg_daily_metrics` y
  `fct_bike_stations_hourly` iguales que construirlos de una vez desde cero. La segunda tanda trae filas que llegan
  tarde, filas que cambian y un valor que pasa a faltar.
- **C6.** En el snapshot de ubicaciones, cada fuente y entidad tiene una sola versión vigente. Una ubicación que
  cambia entre las dos tandas abre una versión nueva y cierra la anterior.
- **C7.** En la temperatura del mar de la NOAA, un día con valor definitivo usa el definitivo aunque también tenga
  el provisional, y un día que solo tiene el provisional usa el provisional.
- **C8.** En el tiempo diario, un día de cambio de hora cuenta 23 o 25 horas, y su media usa todas.
- **C9.** Una ola de calor marina necesita al menos 5 días seguidos por encima del percentil 90. Dos olas separadas
  por 2 días o menos cuentan como una.
- **C10.** `source_health` marca que una fuente incumple su SLA cuando su último dato es más antiguo de lo que
  acuerda el catálogo, y que lo cumple cuando no lo es.
- **C11.** Las anomalías mensuales comparan cada mes con el mismo mes de los otros años, nunca con el mes anterior.
- **C12.** Una observación corregida conserva su valor original junto al corregido. Una hora sin corrección sale
  con su valor original.
- **C13.** La completitud diaria es la proporción de filas con valor. Los valores sospechosos no cuentan para el
  mínimo, la media ni el máximo.
- **C14.** (manual) El job con la muestra tarda menos de 10 minutos. Se comprueba así: el job tiene
  `timeout-minutes: 10`, y se mira la duración de sus ejecuciones en GitHub.

## Fuera de alcance

- El resto del bloque D (entornos separados, copia de BiciPalma, puertos, `execution_timeout` y ajuste de Postgres).
  Cada uno va en su propio PR.
- Fijar el valor exacto de cada fila de los marts con ficheros de resultados esperados. Los valores exactos los
  fijan los unit tests. La muestra comprueba que los tests de datos se cumplen y que ningún mart sale vacío.
- Las pruebas de la API y de las alertas. Siguen en el job del warehouse vacío, que prueba también lo que ve una
  instalación nueva.
- Los unit tests del resto de modelos que no los tienen.

## Preguntas abiertas

Ninguna.
