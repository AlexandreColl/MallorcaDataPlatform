# Constitución

Los principios que no se negocian en este repositorio. Cada uno resume decisiones que ya están en los
[ADR](adr/README.md) y dice qué lo comprueba, para que no dependa de que alguien se acuerde.

Cada `plan.md` de una especificación ([specs/](../specs/README.md)) los repasa. Si un cambio tiene que romper
alguno, el plan lo dice y por qué, y el mismo PR trae un ADR que cambia la decisión y este documento.

| # | Principio | Por qué | Lo comprueba |
|---|---|---|---|
| 1 | **Núcleo fijo, fuentes declarativas.** El núcleo solo conoce `extract()` y `normalize()`. Todo lo propio de una fuente vive en su carpeta, y lo declarable en su `connector.yaml`. | Añadir una fuente no toca el núcleo y cuesta como mucho un día. [0001](adr/0001-nucleo-fijo-y-conectores.md) | `tests/test_registry.py`; `connectors/connector.schema.json` y `tests/test_connector_schema.py`: una clave desconocida es un error |
| 2 | **Medallion.** Bronze guarda la respuesta tal cual, silver es el esquema común con la calidad marcada y gold lo construye dbt. Las capas de dbt solo leen hacia abajo. | Se puede reconstruir cualquier capa desde la anterior, y cada una tiene un solo dueño. [0002](adr/0002-medallion.md), [0006](adr/0006-postgres-y-dbt.md), [0016](adr/0016-silver-en-delta.md) | `tests/test_dbt_layers.py` |
| 3 | **Idempotencia.** Ventanas de días completos, claves deterministas y escrituras por clave: relanzar no duplica ni cambia nada, y una ejecución solo pide los días que faltan. | Reintentar es siempre seguro, y la recuperación es automática. [0003](adr/0003-idempotencia.md), [0021](adr/0021-solo-los-dias-que-faltan.md) | `tests/test_pipeline_offline.py`, `tests/test_warehouse.py`; el CI ejecuta `dbt build` dos veces |
| 4 | **Una fuente no tumba a las demás, y una fuente caída no es un fallo.** Cada conector es una tarea aislada; gold se construye con lo que cargó. `failed` es solo para errores nuestros. | Una ejecución en rojo siempre pide una acción. [0010](adr/0010-aislar-fallos-por-fuente.md), [0022](adr/0022-fuente-caida-no-es-un-fallo.md) | `tests/test_http.py`, `tests/test_dag_integrity.py` |
| 5 | **Marcar no es corregir.** Reglas, anomalías y correcciones van en tablas propias. El valor original nunca se modifica. | Toda corrección se puede auditar y deshacer. [0011](adr/0011-marcar-no-es-corregir.md) | `tests/test_quality.py`, `tests/test_corrections.py` |
| 6 | **Las interfaces son contratos versionados.** La API tiene su OpenAPI en `api/openapi.json`, los marts tienen contrato de dbt y los conectores, su esquema. Un cambio incompatible se declara (`!` en el título del PR). | Quien consume (la web, Grafana, un analista) no se rompe sin aviso, y cada cambio de interfaz se revisa como diff. [0006](adr/0006-postgres-y-dbt.md), [0014](adr/0014-servir-gold.md) | `api/tests/test_contract.py`, el job *API contract* del CI (oasdiff), `tests/test_data_model_docs.py`, `tests/test_connector_schema.py` |
| 7 | **Local primero, nube descrita.** Todo corre con `docker compose`; la nube se describe en Terraform y se prueba con mocks. | Cualquiera lo levanta sin cuenta ni coste. [0015](adr/0015-local-primero-nube-descrita.md), [0025](adr/0025-variante-en-databricks-free-edition.md) | El job *Docker compose* y el *Terraform (mocked AWS)* del CI; el E2E |
| 8 | **Observable.** Cada ejecución deja su estado: `ops.ingestion_runs`, `quality.check_results` y `ops.dbt_runs`. Las alertas leen esas tablas. | Un fallo se ve sin abrir logs. [0017](adr/0017-observabilidad-y-linaje.md) | `tests/test_run_statuses.py`, `tests/test_alerting.py` |
| 9 | **Gobierno del dato.** Cada fuente está en el catálogo con dominio, dueño, licencia y acceso. | Se sabe de dónde viene cada dato y qué se puede hacer con él. [0020](adr/0020-gobierno-del-dato-en-el-catalogo-de-fuentes.md) | `tests/test_freshness_sla.py` |
| 10 | **Calidad de ingeniería.** ruff con todas las reglas, mypy, al menos un 80 % de cobertura del núcleo contando ramas, y conectores probados con respuestas reales grabadas. | Los tests son deterministas y rápidos, y el estilo no se discute en las revisiones. [0007](adr/0007-calidad-de-ingenieria.md) | El CI de cada PR |
| 11 | **Primero la especificación.** Una funcionalidad empieza con su `spec.md`, y cada criterio de aceptación tiene un test que lo cita. | Lo que se construye es lo que se acordó, y queda probado. [specs/](../specs/README.md) | `tests/test_specs.py` |

Además, la documentación está en castellano y el código y sus comentarios, en inglés. Los commits siguen gitmoji y
Conventional Commits ([git-workflow.md](git-workflow.md)).
