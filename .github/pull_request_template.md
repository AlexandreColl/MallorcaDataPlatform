## Qué cambia

<!-- Resumen en 1-3 frases. Título: gitmoji + Conventional Commits, p. ej. "✨ feat(connector): add REData";
     con `!` antes de los dos puntos si rompe la API. Si es una funcionalidad, enlaza su specs/NNN-…/spec.md -->

## Cómo se ha probado

<!-- Qué se ejecutó y qué queda sin probar -->

<!-- Tabla de emojis en docs/git-workflow.md -->

## Tipo

- [ ] Nuevo conector
- [ ] Núcleo (core / quality / pipeline)
- [ ] Infra (Docker, Airflow, CI)
- [ ] dbt / Grafana
- [ ] Docs

## Checklist

- [ ] Si es una funcionalidad: su especificación en `specs/`, y tests que citan sus criterios
- [ ] Si cambia la API o un `connector.yaml`: `make contracts` y el diff de los contratos revisado
- [ ] Tests unitarios añadidos o actualizados (`make test`)
- [ ] `make lint` sin errores
- [ ] Si es un conector: `connector.yaml`, fixtures grabadas en `tests/fixtures`, sección en el README
- [ ] Sin secretos en el código (van en `.env`)
- [ ] `CHANGELOG.md` actualizado en la sección *Unreleased*
