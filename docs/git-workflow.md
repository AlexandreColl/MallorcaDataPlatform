# Flujo de trabajo con Git

## Ramas

| Rama | Uso | Protección |
|---|---|---|
| `main` | Solo versiones publicadas. Cada merge lleva un tag `vX.Y.Z` | PR obligatorio, CI + E2E en verde, sin push directo |
| `develop` | Integración. Aquí se mergean las features | PR obligatorio, CI en verde |
| `feature/<tema>` | Una funcionalidad o conector (`feature/connector-redata`) | — |
| `fix/<tema>` | Corrección | — |
| `release/vX.Y.Z` | Preparar versión: bump de versión y CHANGELOG | — |
| `hotfix/vX.Y.Z` | Corrección urgente desde `main` | — |

```
feature/connector-redata ──PR(squash)──► develop ──PR(release/v0.2.0)──► main ──tag v0.2.0──► Release
```

## Dónde se ejecuta cada rama

La plataforma, la pila que levanta `make up`, ejecuta el código del checkout que monta, esté en la rama que esté. Para
que una rama a medias no escriba en sus datos, se trabaja con dos checkouts:

| Checkout | Rama | Para qué |
|---|---|---|
| El de la pila | Siempre `develop`, con `git pull` después de cada merge | Airflow, Grafana, la API y la web, con los datos de la plataforma |
| El de desarrollo, otro clon | La rama en la que se trabaja | Editar, pasar los tests y probar la rama en el entorno de desarrollo |

Para ejecutar la plataforma sin cambiar su código basta con un clon.

`MDP_DEPLOY_BRANCH=develop` en el `.env` de la pila hace que se cumpla. El DAG diario y los comandos de `make` que
escriben en la plataforma (`run-local`, `backfill`, `detect`, `correct`, `evaluate`, `silver-maintain`, `dbt` y
`dbt-full-refresh`) se niegan a empezar desde otra rama, y el error dice en cuál está el checkout. Sin la variable no se
comprueba nada. Al cambiarla hay que recrear los servicios de Airflow:

```bash
docker compose up -d airflow-apiserver airflow-scheduler airflow-dag-processor
make check-checkout   # dice en qué rama está el checkout de la pila
```

### Probar una rama

El entorno de desarrollo son una base de datos (`warehouse_dev`) y dos buckets (`bronze-dev` y `silver-dev`) en los
mismos Postgres y MinIO, que tienen que estar levantados desde el checkout de la pila. Estos comandos se lanzan desde el
checkout de desarrollo, ejecutan el código de su rama y no tocan los datos de la plataforma:

```bash
make dev-db                              # crea warehouse_dev, o la vacía, y carga la muestra de dbt/sample
make dev-run CONNECTORS=redata DAYS=1    # si cambia un conector o el pipeline: lo ejecuta con su API real
make dev-dbt                             # construye y prueba los modelos de la rama (SELECT=… para unos pocos)
docker compose exec postgres psql -U postgres -d warehouse_dev   # para mirar el resultado
```

Los detalles y los límites están en [dbt/README.md](../dbt/README.md#targets).

- **`make e2e` no prueba la rama.** Dispara el DAG de la pila, que ejecuta `develop`. El E2E de un cambio corre en el PR
  de la versión a `main`. El workflow también se puede lanzar a mano sobre una rama subida:
  `gh workflow run e2e.yml --ref feature/<tema>`.
- **El DAG, los dashboards, la API y la web** no tienen entorno de desarrollo. Antes del merge los cubren sus tests, y
  funcionando se ven en la pila después del merge.
- **Copia el `.env` de la pila al checkout de desarrollo.** Lleva las contraseñas, las claves de las APIs y
  `MDP_DEPLOY_BRANCH`.
- **No lances `make up` ni `docker compose up` desde el checkout de desarrollo.** El proyecto de Compose se llama igual
  en los dos, así que recrearía la pila montando la rama. Con el `.env` copiado, la siguiente ejecución diaria se
  negaría a empezar.
- **Reconstruye la imagen de desarrollo** cuando cambien `requirements/`, `dbt/packages.yml` o el Dockerfile:
  `docker compose --profile tools build toolbox`.

## Commits: gitmoji + Conventional Commits

`<emoji> tipo(ámbito): descripción` — el emoji en Unicode (✨, no `:sparkles:`) para que se vea igual en
GitHub, en la terminal y en el IDE. Ámbitos: `core`, `connector`, `anomaly`, `airflow`, `api`, `web`, `dbt`, `grafana`,
`infra`, `databricks`, `deps`, `release`.

| Emoji | Tipo | Cuándo |
|---|---|---|
| ✨ | `feat` | nueva funcionalidad o conector |
| 🐛 | `fix` | corrección de un error |
| 📝 | `docs` | documentación |
| ♻️ | `refactor` | refactorización sin cambio de comportamiento |
| ✅ | `test` | añadir o arreglar tests |
| 👷 | `ci` | workflows de CI/CD |
| ⬆️ | `build(deps)` | actualizar dependencias |
| 🐳 | `build` | Docker, imágenes |
| ⚡️ | `perf` | rendimiento |
| 🔥 | `chore` | borrar código o ficheros |
| 🔧 | `chore` | configuración |
| 🔖 | `chore(release)` | publicar versión |
| 🎉 | `chore` | primer commit |
| 🔀 | — | merges (`🔀 Merge branch '...' into develop`) |

```
✨ feat(connector): add REData electricity demand for Balearic Islands
🐛 fix(core): keep non-null value when collapsing duplicates
```

El workflow `pr-title.yml` exige este formato en el título del PR (que es el mensaje del squash).

Un cambio incompatible se declara con `!` antes de los dos puntos: `✨ feat(api)!: page the observations by cursor`.
El job *API contract (breaking changes)* compara `api/openapi.json` con el de la rama base (oasdiff) y falla si
encuentra un cambio incompatible que el título no declara. Declararlo no lo oculta: el informe sale igualmente en el
resumen del job.

## Publicar una versión

```bash
git switch develop && git pull
git switch -c release/v0.2.0
# 1. sube la versión en pyproject.toml, core/__init__.py y api/__init__.py
# 2. make contracts: el contrato de la API (api/openapi.json) lleva la versión
# 3. mueve lo de [Unreleased] a [0.2.0] - AAAA-MM-DD en CHANGELOG.md
git commit -am "🔖 chore(release): v0.2.0"
git push -u origin release/v0.2.0      # PR a main; tras mergear:
git switch main && git pull
git tag -a v0.2.0 -m "v0.2.0" && git push origin v0.2.0
git switch develop && git merge --no-ff main && git push
```

El tag dispara `release.yml`: comprueba que coincide con `pyproject.toml`, crea la Release con las notas
del CHANGELOG y publica la imagen en `ghcr.io/<usuario>/mallorcadataplatform/airflow:<versión>`.

## Configuración inicial en GitHub (una vez)

Desde el clon de Debian:

```bash
sudo apt install gh
gh auth login                      # GitHub.com → HTTPS → login con el navegador
git remote rename origin windows   # el origin actual es la copia de Windows
gh repo create MallorcaDataPlatform --public --source . --remote origin \
  --description "Modular local data platform for Mallorca open data"
git push -u origin main develop
./scripts/github-setup.sh          # merge options + protección de ramas
```

### CI

No hay nada que activar: GitHub Actions ejecuta automáticamente los workflows de `.github/workflows/`
en cada push y PR. Cada job declara sus propios permisos (`permissions:`), así que no hace falta tocar
*Settings → Actions*. El primer push a `develop` lanza `CI`; los PR a `main`, además, `E2E`.

| Workflow | Jobs (nombre del check) | Cuándo |
|---|---|---|
| `ci.yml` | `Lint (ruff)`, `Web (types, tests, build)`, `Terraform (mocked AWS)`, `Unit tests (PySpark)`, `dbt build (empty warehouse)`, `dbt build (sample)`, `Docker compose config + image build`; en los PR, también `API contract (breaking changes)` | push a `main`/`develop`, todos los PR |
| `e2e.yml` | `e2e` | PR y push a `main`, lunes 05:00 UTC, manual |
| `pr-title.yml` | `conventional` | PR (título con gitmoji + Conventional Commits) |
| `release.yml` | `release` | tag `vX.Y.Z` |

### Protección de ramas

`scripts/github-setup.sh` la aplica con *rulesets* (configuración como código, se puede relanzar):

| Rama | Reglas |
|---|---|
| `develop` | PR obligatorio, los 6 checks de CI (todos los de `ci.yml` menos `Web` y `Terraform`) + título del PR, rama al día con la base, conversaciones resueltas, sin force-push ni borrado |
| `main` | lo mismo + `e2e` con las APIs reales |

No se exigen aprobaciones (0 reviewers) porque en un proyecto individual GitHub no deja aprobar tu
propio PR. Además fija `main` como rama por defecto, la que ve quien visita el repositorio: la última versión
publicada. También fija squash merge para features, merge commit para los PR de release y borrado automático de
ramas mergeadas. Como la rama por defecto es `main`, un PR de una feature se abre con `--base develop`.

Se puede ver y editar en *Settings → Rules → Rulesets*.
