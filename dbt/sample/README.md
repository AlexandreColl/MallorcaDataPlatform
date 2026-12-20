# Muestra del warehouse para los tests de dbt

Esta muestra es una parte pequeña de las tablas que lee dbt (silver, quality y ops), grabada del warehouse local. En
cada PR, el CI construye y prueba los modelos de dbt sobre ella
([especificación 001](../../specs/001-tests-de-dbt-con-datos/spec.md)).

- **Qué filas se graban.** Lo dice `selection.yml`. Selecciona trozos de `silver.observations` por fuente y días y,
  si hace falta, por entidades o métricas. Las filas de las demás tablas salen de esos trozos.
- **Cómo se guardan.** Hay un fichero `.csv.gz` por tabla, con las columnas de `core/sql/warehouse.sql`, las filas
  ordenadas por la clave primaria y las horas en UTC.
- **Grabar dos veces da lo mismo.** Las mismas filas dan los mismos bytes. Por eso el diff de una grabación nueva
  solo muestra los datos que han cambiado.

## Cómo la usa el CI

El job `dbt build (sample)` hace esto:

1. carga la muestra en una base de datos de desarrollo vacía con `python -m core.cli dev-db`;
2. ejecuta `dbt build`: todo en `develop`, y en un PR lo que cambia, con sus hijos y los padres de estos (el slim CI);
3. comprueba que cada mart que ha construido tiene filas;
4. vuelve a construir la muestra en dos tandas, en una base de datos aparte. La segunda tanda trae las filas que
   silver escribió desde el 30 de noviembre de 2026 (muchas, de horas anteriores a la última de la primera tanda), un
   valor corregido, un valor que pasa a faltar y una parada que se mueve. Los modelos incrementales tienen que acabar
   igual que si se construyen desde cero, y el snapshot de ubicaciones con una sola versión vigente por ubicación.

Un test de dbt que falla con la muestra hace fallar el PR. Un mart que puede quedar vacío con la muestra lo dice en su
YAML, con el motivo:

```yaml
config:
  meta:
    may_be_empty: "<motivo>"
```

En local, `make dev-db` y `make dev-dbt` hacen los dos primeros pasos en `warehouse_dev`
([Targets](../README.md#targets)).

## Grabarla de nuevo

Se graba con `make dbt-sample`, con el stack levantado. Hay que hacerlo en estos casos:

- cambia `selection.yml`;
- cambian las columnas de una tabla del warehouse;
- un mart nuevo sale vacío con la muestra.

`tests/test_dbt_sample.py` falla en estos casos:

- la muestra pasa de 5 MB;
- sus columnas no coinciden con el DDL;
- un trozo de la selección no tiene filas;
- lleva una fuente que no está en el catálogo o que tiene datos personales;
- tras grabarla de nuevo, la segunda tanda se queda sin filas tardías o sin BiciPalma. Se arregla moviendo la fecha de
  corte (`CUTOFF`).

## Atribución

Son datos reales de las fuentes del catálogo. Se redistribuyen aquí como datos de prueba, igual que las respuestas
grabadas de los conectores, y ninguna fuente tiene datos personales. El dueño y la licencia de cada fuente están en
[docs/data-governance.md](../../docs/data-governance.md#las-fuentes-hoy).

Las fuentes de esta muestra:

- Open-Meteo y Open-Meteo Marine (CC BY 4.0).
- SOCIB (Sistema de Observación y Predicción Costero de las Illes Balears).
- Puertos del Estado: REDMAR, y los puertos en Dataestur.
- NOAA NCEI: NOAA OISST v2.1 (Huang et al., 2021).
- Agencia Europea de Medio Ambiente, con datos del Govern de les Illes Balears.
- Red Eléctrica (REData).
- AEMET (estaciones y avisos).
- EMT Palma.
- Consorci de Transports de Mallorca.
- Segittur (Dataestur).
- Govern de les Illes Balears: reservas hídricas, y la red de calidad del aire hasta 2021.
- Ibestat.
- INE: padrón y viviendas turísticas.
- Ministerio de Sanidad (Náyade).
- SEPE. «Origen de los datos: Servicio Público de Empleo Estatal».
- BiciPalma: SMAP del Ajuntament de Palma, feed GBFS de Nextbike.
- Instituto Geográfico Nacional.
