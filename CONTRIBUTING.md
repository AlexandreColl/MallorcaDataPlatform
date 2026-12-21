# Contribuir

- Cómo se trabaja (especificación, contratos, convenciones): [AGENTS.md](AGENTS.md)
- Principios que no se negocian: [docs/constitution.md](docs/constitution.md)
- Especificar una funcionalidad antes de construirla: [specs/README.md](specs/README.md)
- Flujo de ramas, commits y releases: [docs/git-workflow.md](docs/git-workflow.md)
- Probar una rama sin tocar los datos de la plataforma:
  [docs/git-workflow.md](docs/git-workflow.md#dónde-se-ejecuta-cada-rama)
- Añadir una fuente de datos: [docs/adding-a-connector.md](docs/adding-a-connector.md)

Una vez por clon, instala los hooks para que ruff arregle y formatee en cada commit:

```bash
pre-commit install
```

Antes de abrir un PR:

```bash
make lint       # solo informa, igual que la CI
make typecheck  # mypy sobre core y api
make test
make contracts  # si cambió la API o un connector.yaml, y revisa el diff
```

Si cambia un conector, el pipeline o un modelo de dbt, prueba además la rama en el entorno de desarrollo, con Postgres y
MinIO levantados:

```bash
make dev-db                              # base de datos de desarrollo con la muestra
make dev-run CONNECTORS=redata DAYS=1    # el conector, con su API real
make dev-dbt                             # los modelos y sus tests
```

`make e2e` prueba la plataforma, que ejecuta `develop`, y no la rama.

## Estilo de código

Ruff con **todas** las reglas activadas (`select = ["ALL"]`), líneas de 120 caracteres, arreglos
*unsafe* habilitados y Python 3.14. Las pocas excepciones están justificadas una a una en
`pyproject.toml`. `make format` (o el hook de pre-commit) aplica los arreglos y el formato; lo que
ruff no puede arreglar solo (docstrings, tipos, diseño de funciones) hay que corregirlo a mano.
mypy comprueba además que esos tipos se cumplen en `core/` y `api/` (`make typecheck`, también en la CI).

Reglas del proyecto:

1. El dato crudo (bronze) nunca se modifica ni se borra.
2. Marcar un dato como sospechoso y corregirlo son pasos distintos.
3. Relanzar cualquier ventana no duplica filas.
4. Las claves van en `.env`, nunca en el repositorio.
