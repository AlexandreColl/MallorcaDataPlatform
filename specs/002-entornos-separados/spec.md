# 002 · Lo que se desarrolla no toca los datos de la plataforma

- **Estado:** Hecha
- **Fecha:** 2026-12-20
- **PR:** [#212](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/212) (T1), [#213](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/213) (T2), [#214](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/214) (T3), [#215](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/215) (T4)

## Problema

La plataforma tiene un solo entorno. El código en desarrollo y el que alimenta Grafana, la API y la web comparten
todo:

- **El checkout.** La pila monta el checkout de Debian entero (`./:/opt/project:ro` en `docker-compose.yml`). La rama
  que esté sacada ahí es la que Airflow ejecuta a las 6:00, con sus DAGs, sus conectores y sus seeds de dbt. El 4 de
  diciembre de 2026 ese checkout estaba en `docs/source-counts`, una rama ya borrada.
- **Los datos.** Hay una sola base de datos, `warehouse`, con silver, quality, ops y gold, y un solo par de buckets,
  `bronze` y `silver`. `make run-local`, `make backfill`, `make dbt` y `make e2e` escriben ahí con el código de la
  rama que haya.
- **El target de dbt.** `dbt/profiles.yml` tiene un único target. Se llama `dev`, pero escribe en el warehouse de la
  plataforma, y `generate_schema_name` usa el nombre del esquema tal cual, sin mirar el target. Un `dbt build`
  lanzado desde una rama reescribe `gold`.

A finales de noviembre de 2026 se notó. Cuatro de los últimos cinco días, silver tenía una fuente que `dim_sources`
no conocía. El día 29 era `nayade`, cuyo conector se fusionó el 30
([#189](https://github.com/AlexandreColl/MallorcaDataPlatform/pull/189)): sus filas llegaron desde la rama del
conector. Fallaron dos tests de relaciones y dbt se saltó entre 38 y 43 modelos, entre ellos `source_health`. Esos
dos tests ya solo avisan (`severity: warn`), así que hoy no se pierden los marts. Pero nada impide que un dato que
solo existe en una rama vuelva a entrar en la plataforma.

## Objetivo

Una rama se desarrolla y se prueba en un entorno de desarrollo con sus propios datos, en los mismos contenedores. La
plataforma solo ejecuta `develop`, y nada de lo que se hace en desarrollo cambia sus datos.

## Criterios de aceptación

- **C1.** dbt tiene dos targets: `prod` escribe en el warehouse de la plataforma y `dev`, en una base de datos de
  desarrollo aparte (`warehouse_dev`). Sin `--target`, dbt usa `dev`.
- **C2.** El DAG diario, `make dbt` y `make dbt-full-refresh` construyen con el target `prod`.
- **C3.** Un comando (`make dev-db`) deja la base de datos de desarrollo con las tablas del warehouse y la muestra de
  la [especificación 001](../001-tests-de-dbt-con-datos/spec.md) cargada. Si ya tenía datos, los borra antes, así
  que repetirlo da el mismo resultado. Sobre esa base, `dbt build` con el target `dev` pasa.
- **C4.** `make dev-db` solo vacía bases de datos cuyo nombre acaba en `_dev`: nunca puede borrar el warehouse de la
  plataforma.
- **C5.** Un conector se ejecuta contra el entorno de desarrollo (`make dev-run CONNECTORS=x DAYS=n`), con sus
  APIs reales. Escribe en los buckets `bronze-dev` y `silver-dev` y en la base de datos de desarrollo, y no en los de
  la plataforma.
- **C6.** Con `MDP_DEPLOY_BRANCH` fijado en `.env`, lo que escribe en la plataforma (el DAG diario, `make run-local`,
  `make backfill`, `make detect`, `make correct`, `make evaluate`, `make silver-maintain`, `make dbt` y
  `make dbt-full-refresh`) se niega a empezar si el checkout que monta la pila está en otra rama. El error dice en
  qué rama está.

## Fuera de alcance

- Grafana, la API y la web del entorno de desarrollo. Siguen leyendo solo la plataforma. Los marts de una rama se
  miran con `psql` o con dbt.
- Una segunda pila con su propio Airflow, Postgres y MinIO.
- Copiar los datos de la plataforma al entorno de desarrollo. Se desarrolla con la muestra y, si hace falta, con unos
  días reales cargados con `make dev-run`.
- El sondeo de BiciPalma (`live_poll` y `make poll`). Sigue sondeando aunque el checkout esté en otra rama, porque
  cada sondeo perdido es un dato que no se puede recuperar
  ([ADR 0026](../../docs/adr/0026-fuentes-en-vivo-sin-historico.md)).
- Los entornos de AWS, que ya tienen nombres propios en Terraform (`infra/terraform`).
- El E2E de una rama. `make e2e` dispara el DAG de la pila, y con C6 la pila solo ejecuta `develop`. Una rama del
  pipeline se prueba con `make dev-run`, y el E2E sigue donde está: en los PR a `main` y cada semana (`e2e.yml`).
  Llevarlo también a los PR a `develop` costaría dos ejecuciones del DAG, unos 30 minutos más por PR, y la NOAA da
  403 a los runners de GitHub.

## Preguntas abiertas

Ninguna.
