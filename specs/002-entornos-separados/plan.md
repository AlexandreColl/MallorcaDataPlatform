# 002 · Plan

## Enfoque

1. **Dónde se trabaja.** El checkout de Debian (`~/projects/MallorcaDataPlatform`) sigue siendo el de la pila, con
   su `.env` y sus volúmenes, siempre en `develop`, y se actualiza con `git pull` después de cada merge. Una rama se
   desarrolla en otro checkout: el de Windows, como hasta ahora, o un segundo clon en Debian. Los comandos
   `make dev-*` se lanzan desde ese otro checkout. Usan el servicio `toolbox`
   (`docker compose --profile tools run --rm --no-deps`), que monta el checkout desde el que se lanza y llega a los
   mismos Postgres y MinIO por la red de la pila: el proyecto de compose se llama igual desde cualquier checkout.
2. **El entorno de desarrollo** son tres nombres en los mismos contenedores: la base de datos `warehouse_dev` y los
   buckets `bronze-dev` y `silver-dev`. `core.config` ya lee `WAREHOUSE_DB`, `BRONZE_BUCKET` y `SILVER_BUCKET` del
   entorno, así que el código del pipeline no cambia. Los tres nombres están en un solo fichero, `config/dev.env`, y
   los comandos `make dev-*` se los pasan al `toolbox`.
3. **dbt** tiene dos salidas en `profiles.yml`: `prod` lee `WAREHOUSE_DB` y `dev` lee `WAREHOUSE_DEV_DB` (por defecto
   `warehouse_dev`), con `target: dev` por defecto. Olvidar el target lleva a desarrollo, nunca a la plataforma. El
   DAG y `make dbt` pasan `--target prod`. En el CI no hay plataforma: los jobs que construyen sobre un warehouse
   vacío fijan `DBT_TARGET=prod` sobre su base de datos de usar y tirar. `generate_schema_name` no cambia: los dos
   targets usan los mismos esquemas, cada uno en su base de datos.
4. **`make dev-db`** hace tres cosas:
   1. crea `warehouse_dev` si no existe, con `psql` como `postgres` (el rol `warehouse` no puede crear bases de
      datos);
   2. ejecuta `python -m core.cli dev-db`, que se niega si la base de datos no acaba en `_dev` (C4), borra sus
      esquemas, crea las tablas con el DDL del warehouse y carga la muestra con `core.dbt_sample`;
   3. deja los buckets como estaban: la muestra solo llena Postgres, que es lo que lee dbt. Los crea la primera
      ejecución de un conector, como en la plataforma.

   `make dev-dbt [SELECT=…]` construye con el target `dev`, y `make dev-run CONNECTORS=x DAYS=n` ejecuta
   `core.cli run` con los nombres de `config/dev.env`. Lleva `--no-catch-up`: la muestra trae ejecuciones de hace
   semanas, y recuperar desde ellas descargaría todos los días que han pasado.

   El job `dbt build (sample)` del CI pasa a ser un entorno de desarrollo: carga la muestra con `core.cli dev-db` y
   construye con el target `dev`. Así cada PR comprueba C3 sin un segundo build, y `python -m core.dbt_sample` sobra.
5. **La comprobación del checkout** (C6) es `python -m core.cli check-checkout`. Lee `/opt/project/.git/HEAD` y
   falla si la rama no es `MDP_DEPLOY_BRANCH`. Sin esa variable no comprueba nada: un clon nuevo, que está en
   `main`, y el E2E del CI, que está en un commit suelto, funcionan como hoy. Los comandos del Makefile que escriben
   en la plataforma la ejecutan antes que su orden. `live_poll` y `make poll` no la llaman.

   En el DAG diario es la primera tarea, `check_checkout`, de tipo *setup*. La detección, las correcciones y dbt se
   ejecutan aunque falle algo antes (`all_done`), así que una tarea normal no las pararía. Airflow, en cambio, no
   ejecuta nada que dependa de un *setup* que ha fallado, y la ejecución acaba en rojo.
6. **El E2E no cambia.** `make e2e` y `e2e.yml` prueban la pila, que en local ejecuta `develop`. Una rama del
   pipeline se prueba con `make dev-run`.

## Contratos

| Contrato | Cambio | ¿Compatible? |
|---|---|---|
| Marts de dbt (contrato) | Ninguno | Sí |
| `dbt/profiles.yml` | Un target nuevo, `prod`, y `dev` pasa a ser desarrollo | No para quien lance dbt a mano contra la plataforma: tiene que añadir `--target prod`. Lo dicen el CHANGELOG y `dbt/README.md` |
| Tablas del warehouse | Ninguno: `warehouse_dev` usa el mismo DDL | Sí |
| `api/openapi.json` y `connector.yaml` | Sin cambios | — |

## Constitución

| Principio | Cómo se respeta |
|---|---|
| 2 · Medallion | El entorno de desarrollo tiene las mismas capas: bronze y silver en sus buckets, y silver, quality, ops y gold en su base de datos |
| 3 · Idempotencia | Repetir `make dev-db` da el mismo resultado (C3). La plataforma no cambia |
| 4 · Una fuente caída no es un fallo | La comprobación del checkout es un fallo nuestro y deja la ejecución en rojo, que pide una acción. `live_poll` no se detiene |
| 7 · Local primero | Ningún servicio nuevo: todo vive en los mismos Postgres y MinIO del `docker compose` |
| 8 · Observable | Las ejecuciones de desarrollo dejan su estado en las tablas `ops` de `warehouse_dev`, que las alertas no leen. Si la comprobación del checkout para el DAG, salta la alerta *Gold sin reconstruir* a las 36 h |
| 10 · Calidad de ingeniería | Tests unitarios de la comprobación y de los targets, y un test de integración de `make dev-db` en el CI |
| 11 · Primero la especificación | Esta especificación |

## Despliegue

1. Añadir `MDP_DEPLOY_BRANCH=develop` al `.env` de Debian y recrear los servicios de Airflow
   (`docker compose up -d airflow-apiserver airflow-scheduler airflow-dag-processor`), sin ninguna ejecución en
   curso. No hace falta reconstruir la imagen.
2. `make dev-db` una vez, para crear `warehouse_dev`.
3. Nada en gold: el target `prod` escribe en los mismos esquemas que hoy.

## Riesgos

- **`docker compose up` desde el checkout de desarrollo** recrearía la pila montando ese checkout, porque el
  proyecto de compose se llama igual. Los comandos `make dev-*` solo usan `run --rm --no-deps`, y la documentación
  lo advierte. Si pasa igualmente, C6 detiene la siguiente ejecución diaria, pero solo si el `.env` de ese checkout
  tiene `MDP_DEPLOY_BRANCH`. Por eso la documentación pide copiar el de la pila.
- **El `toolbox` hereda el entorno de la plataforma** (`<<: *airflow-common`). `make test` y `make dbt-sample`
  siguen viendo `warehouse`, como hoy, porque lo necesitan. Solo los comandos `make dev-*` cambian los nombres. Un
  `docker compose run toolbox` lanzado a mano sigue apuntando a la plataforma.
- **Sin `MDP_DEPLOY_BRANCH` no hay comprobación.** Es lo que se quiere en un clon nuevo y en el CI. En la plataforma
  se fija en el despliegue.
- **La comprobación está en el checkout que comprueba.** Una rama anterior a ella no la tiene: ni su DAG ni
  su Makefile comprobarían nada.
- **Un `dbt build` de desarrollo a la vez que el de las 6:00** comparte Postgres y lo hace ir más lento, pero no lo
  rompe.

## Alternativas descartadas

- **Esquemas `dev_*` en la misma base de datos**, lo que hace dbt por defecto con `generate_schema_name`. Aísla gold
  pero no silver, y fue silver lo que se contaminó en noviembre.
- **Una segunda pila** con otro nombre de proyecto. Duplica Airflow, Postgres y MinIO, y la memoria que gastan.
- **Copiar el warehouse de la plataforma** (`pg_dump`, unos 10 GB). Es lento, y la muestra ya cubre los casos
  difíciles de dbt.
- **Mover la pila a un checkout nuevo.** El de Debian ya hace ese papel y tiene el `.env` con la clave de AEMET. Es
  más sencillo desarrollar en otro sitio.
- **La pila en `main`.** Los cambios fusionados no llegarían a los datos hasta la siguiente versión.
- **Solo disciplina** ("no cambies de rama en el checkout de la pila"). Es lo que había, y falló.
