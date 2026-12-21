# Cómo trabajar en este repositorio

Esta guía vale para cualquier agente de código y para cualquier persona. Lo que la plataforma hace está en el
[README](README.md); cómo está hecha, en [docs/architecture.md](docs/architecture.md); y los principios que no se
negocian, en la [constitución](docs/constitution.md). Léelos antes de proponer un cambio de diseño.

## Primero la especificación

- **Una funcionalidad** (fuente, endpoint, mart, dashboard, bloque de trabajo) empieza en `specs/NNN-nombre/`, con
  `spec.md`, `plan.md` y `tasks.md` ([specs/README.md](specs/README.md)). No escribas código hasta que la
  especificación esté **Aceptada**. Cada criterio de aceptación acaba con un test que lo cita
  (`@pytest.mark.spec("NNN/C1")`).
- **Un arreglo o un refactor** no necesita especificación: basta un test que falle antes del cambio y pase después.
- **Una decisión** que dura más que la funcionalidad va en un [ADR](docs/adr/README.md).

## Contratos

Las interfaces se cambian a propósito y se revisan como diff. Tres ficheros se generan y nunca se editan a mano;
`make contracts` los reescribe todos:

| Contrato | Se cambia en | Fichero generado |
|---|---|---|
| API REST | `api/routes.py`, `api/schemas.py` | `api/openapi.json` y `web/src/api.gen.ts` |
| `connector.yaml` | `ConnectorConfig` y `MetricSpec` en `core/connectors/base.py` | `connectors/connector.schema.json` |
| Marts de dbt | El `_<dominio>.yml` de su carpeta (`contract: enforced`) | — |

Un test falla si un fichero generado no está al día. Si un cambio de la API es incompatible, el título del PR lo
declara con `!` ([docs/git-workflow.md](docs/git-workflow.md)).

## Convenciones

- La documentación, en castellano; el código, los comentarios y los mensajes de commit, en inglés.
- Commits y títulos de PR con gitmoji y Conventional Commits. Ramas `feature/…` o `fix/…` desde `develop`, PR con
  squash. Nunca se reescribe el historial publicado.
- ruff con todas las reglas y mypy en `core/` y `api/` ([CONTRIBUTING.md](CONTRIBUTING.md)).
- Una fuente nueva sigue [docs/adding-a-connector.md](docs/adding-a-connector.md) (`make new-connector NAME=x`), y
  sus tests usan respuestas reales grabadas, sin red.
- Lo que se desarrolla no toca los datos de la plataforma. El checkout que monta la pila está siempre en `develop`, y
  una rama se trabaja en otro. Nunca lances `make up` ni `docker compose up` desde el checkout de una rama.
- Las claves van en `.env` y nunca en el repositorio. La configuración local de los agentes (`.claude/` y similares)
  tampoco se versiona.
- Un cambio va con su test, su línea en `CHANGELOG.md` (sección *Unreleased*) y la documentación que deja de ser
  verdad.

## Antes de abrir un PR

```bash
make lint && make typecheck && make test
make contracts                                             # si cambió la API o un connector.yaml: revisa el diff
make dev-db && make dev-run CONNECTORS=x && make dev-dbt   # si cambió un conector, el pipeline o dbt
```

Los comandos `make dev-*` prueban la rama en una base de datos y unos buckets de desarrollo. `make e2e` no la prueba:
ejecuta el DAG de la plataforma, que solo corre `develop`
([dónde se ejecuta cada rama](docs/git-workflow.md#dónde-se-ejecuta-cada-rama)).

El PR dice qué cambia, cómo se ha probado y qué queda **sin probar**, y enlaza su especificación si la tiene.
