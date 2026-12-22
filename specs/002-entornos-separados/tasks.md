# 002 · Tareas

Cada tarea es un cambio que se puede revisar solo, en el orden en que se hace. Dice qué criterios cubre y se marca
cuando se fusiona.

- [x] **T1.** Targets `prod` y `dev` en `dbt/profiles.yml`, con `dev` por defecto. `--target prod` en el DAG,
  `make dbt` y `make dbt-full-refresh`, y `DBT_TARGET=prod` en los jobs de dbt del CI y en `dbt-docs.yml`. Tests de
  los targets y de que la plataforma construye con `prod`. (C1, C2)
- [x] **T2.** El entorno de desarrollo: `config/dev.env`, `core.cli dev-db`, y `make dev-db`, `make dev-dbt` y
  `make dev-run`. Test de integración en el CI: `dev-db` sobre una base `_dev` deja las tablas y la muestra, y `dbt
  build` con el target `dev` pasa; con otro nombre se niega. (C3, C4, C5)
- [x] **T3.** `core.cli check-checkout` y `MDP_DEPLOY_BRANCH` en `.env.example`. Primera tarea del DAG diario y
  comprobación previa en los comandos del Makefile que escriben en la plataforma. Tests de la comprobación y de que
  el DAG empieza por ella. (C6)
- [x] **T4.** `AGENTS.md`, `CONTRIBUTING.md`, `docs/git-workflow.md`, `dbt/README.md` y los README: cómo se prueba
  una rama (dbt con `make dev-db` y `make dev-dbt`, el pipeline con `make dev-run`) y que `make e2e` prueba la pila,
  que ejecuta `develop`. CHANGELOG, roadmap y el despliegue en Debian.
