# 001 · Plan

## Enfoque

1. **La muestra** vive en `dbt/sample/`, con un CSV comprimido (`.csv.gz`) por cada tabla que lee dbt:
   `silver.observations`, `silver.entities`, `silver.routes`, `silver.corrections`, `quality.check_results`,
   `quality.anomaly_evaluations` y `ops.ingestion_runs`. Lo que se graba está en `dbt/sample/selection.yml`.
   `python -m core.cli record-dbt-sample` (`make dbt-sample`) lee el warehouse local según esa selección, ordena por
   la clave y escribe gzip sin fecha de cabecera, así que grabar dos veces da los mismos bytes. Es lo mismo que hace
   `make record-fixtures` con las respuestas de las APIs, pero un nivel más arriba.
2. **La selección** es lo mínimo para que cada mart tenga filas y los casos difíciles queden dentro:
   - los dos cambios de hora de 2026 (29 de marzo y 25 de octubre);
   - una estación de AEMET y otra de SOCIB con su punto de Open-Meteo a menos de 25 km, y la boya de SOCIB con su
     punto de Open-Meteo Marine;
   - un punto de la NOAA con 1991-2020, que es la base de la climatología, y un verano con alguna ola de calor;
   - tres años de las fuentes mensuales y anuales: Dataestur, reservas de agua, SEPE, INE, Ibestat y Náyade;
   - unos días de BiciPalma, EMT, CTM, REData, la EEA, avisos, IGN y correcciones.

   T1 mide cuánto ocupa y la ajusta para quedar por debajo de 5 MB.
3. **Un job nuevo, `dbt build (sample)`**, corre en paralelo con el del warehouse vacío. Ese job no desaparece:
   prueba una instalación nueva, con la API y las alertas sobre tablas vacías. El nuevo hace esto:
   1. aplica el DDL y carga la muestra con `\copy`;
   2. ejecuta `dbt build`: en `develop` todo, y en un PR la misma selección del slim CI;
   3. ejecuta `pytest` con `SAMPLE_BUILD=1` para comprobar los marts vacíos (C2), las dos tandas (C5) y el snapshot
      (C6).
4. **Un mart que puede quedar vacío** lo declara en su YAML con `meta: {may_be_empty: "<motivo>"}`. El test de C2
   solo mira los marts que se han construido, según `target/run_results.json`, así que funciona también con el slim
   CI.
5. **Las dos tandas** (C5 y C6) las monta el test:
   1. carga la muestra hasta una fecha de corte de `updated_at` y construye;
   2. añade el resto, con tres cambios sintéticos y deterministas: una fila que cambia de valor (la primera tanda
      lleva otro valor con un `updated_at` anterior), un valor que pasa a `is_missing` y una parada que se mueve;
   3. vuelve a construir y copia los tres incrementales a un esquema aparte;
   4. los reconstruye con `--full-refresh` y compara las dos versiones con `EXCEPT` en ambos sentidos.
6. **Los unit tests** (C7 a C13) van en el YAML de su dominio y citan su criterio con
   `config: {meta: {spec: "001/Cn"}}`. `tests/test_specs.py` busca también en `dbt/snapshots/**/*.yml`, donde va el
   test de una sola versión vigente.

## Contratos

| Contrato | Cambio | ¿Compatible? |
|---|---|---|
| Marts de dbt (contrato) | Ninguno. Solo se añaden tests y `meta` | Sí |
| Tablas del warehouse | La muestra sigue `core/sql/warehouse.sql`, y un test falla si dejan de coincidir (C4) | Sí |
| `api/openapi.json` y `connector.yaml` | Sin cambios | — |

## Constitución

| Principio | Cómo se respeta |
|---|---|
| 2 · Medallion | La muestra es de las tablas que lee dbt (silver, quality y ops). Gold sale de ellas, como en producción |
| 3 · Idempotencia | C5 prueba que el camino incremental da lo mismo que reconstruir desde cero. El job del warehouse vacío sigue construyendo dos veces |
| 6 · Contratos | Los contratos de los marts no cambian y, con la muestra, se comprueban también con filas reales |
| 7 · Local primero | La muestra se graba del stack local, y el job usa el mismo Postgres de servicio que el CI actual |
| 9 · Gobierno del dato | Solo fuentes del catálogo y sin datos personales (C4). Sus licencias permiten redistribuirlas citando la fuente, como ya se hace con las respuestas grabadas de los conectores. `dbt/sample/README.md` lleva las atribuciones |
| 10 · Calidad de ingeniería | Tests deterministas con datos reales grabados, igual que los conectores |
| 11 · Primero la especificación | Esta especificación |

## Despliegue

- En el stack, nada: no cambia ningún modelo ni ninguna imagen.
- Hacer obligatorio el check `dbt build (sample)` en `protect-develop` (`scripts/github-setup.sh`), con tu visto
  bueno. Puede ir junto con el del contrato de la API.

## Riesgos

- **La muestra se queda vieja.** Pasa si cambia el esquema de silver o si aparece un mart sin filas en la muestra.
  C4 compara las columnas con el DDL y C2 falla con un mart vacío. Se arregla regrabando con `make dbt-sample`.
- **Son datos de fechas pasadas.** `source_health` usa `now()` y el test `recency` de `fct_observations` lo nota.
  Con la muestra, las fuentes salen fuera de SLA y ese test avisa, pero ninguno de los dos hace fallar el build:
  `source_health` no tiene test que dependa de la fecha y `recency` tiene severidad `warn`.
- **Slim CI.** En un PR solo se construye lo modificado, con sus padres y sus hijos. C2 mira solo los marts
  construidos.
- **El tiempo del job.** Si pasa de 10 minutos, se recorta la muestra.
- **Grabar un warehouse con un dato malo.** Si un test falla con la muestra, puede ser un error real del mart, que es
  justo lo que se busca, o un dato malo de la fuente. Se investiga antes de quitarlo de la muestra.

## Alternativas descartadas

- **Datos sintéticos.** No tendrían los casos raros de las fuentes reales (horas que faltan, valores sospechosos,
  revisiones), que son los que rompen los marts. Los cambios sintéticos se limitan a las dos tandas de C5.
- **Seeds de dbt para la muestra.** Las seeds crean sus propias tablas en un esquema de dbt, y los modelos leen
  `source('silver', ...)`. Habría que redirigir las fuentes solo en el CI. Cargar las tablas reales con `\copy` no
  cambia nada de dbt.
- **El E2E en cada PR.** Descarga de las APIs reales, lo que es lento e inestable (la NOAA da 403 en GitHub y REE da
  502), y tarda más de 30 minutos.
- **Ficheros de resultados esperados.** Habría que regenerarlos con cada cambio intencionado de un mart. Los unit
  tests fijan la lógica con menos mantenimiento.
- **Sustituir el job del warehouse vacío.** Ese job prueba lo que ve una instalación nueva, con la API y las alertas
  sobre tablas vacías, y eso también importa.
