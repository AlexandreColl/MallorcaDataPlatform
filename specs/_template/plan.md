# NNN · Plan

## Enfoque

Cómo se va a hacer, en pocas frases: qué piezas se tocan y por qué así.

## Contratos

Qué interfaces cambian y si el cambio es compatible:

| Contrato | Cambio | ¿Compatible? |
|---|---|---|
| `connectors/<fuente>/connector.yaml` | … | … |
| Marts de dbt (contrato) | … | … |
| `api/openapi.json` | … | Si no lo es, el título del PR lleva `!` |

## Constitución

Los principios de [docs/constitution.md](../../docs/constitution.md) que toca el plan y cómo los respeta. Si rompe
alguno, por qué, y el ADR que lo cambia.

| Principio | Cómo se respeta |
|---|---|
| … | … |

## Despliegue

Lo que hay que hacer al desplegar, en orden: un `make dbt-full-refresh`, imágenes que reconstruir (api, web, Airflow
si cambian los paquetes de dbt), secretos nuevos en `.env`.

## Riesgos

- **Riesgo.** Cómo se mitiga o cómo se detecta.

## Alternativas descartadas

- **Alternativa.** Por qué no.
