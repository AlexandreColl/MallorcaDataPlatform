# dbt: de silver a gold

El pipeline de Python deja en PostgreSQL las observaciones limpias (`silver.observations`), los resultados de las
reglas de calidad (`quality.check_results`), el benchmark de los detectores de anomalías
(`quality.anomaly_evaluations`), la auditoría de ejecuciones (`ops.ingestion_runs`) y las correcciones propuestas
para las estaciones (`silver.corrections`). dbt construye encima, en tres capas, todo lo que leen Grafana, la
API REST y la web. La metodología (Kimball, dimensiones conformadas, claves naturales) y las convenciones de nombres
están en [docs/data-model.md](../docs/data-model.md).

```mermaid
flowchart LR
    subgraph sources[sources]
        S1[(silver.observations<br/>una tabla por conector)]
        S2[(quality.check_results<br/>quality.anomaly_evaluations)]
        S3[(ops.ingestion_runs)]
        S4[(silver.corrections)]
    end
    subgraph staging[staging · vistas]
        ST[stg_&lt;conector&gt;__observations]
        SQ[stg_quality__check_results<br/>stg_quality__anomaly_evaluations]
        SO[stg_ops__ingestion_runs]
        SC[stg_silver__corrections]
    end
    subgraph intermediate[intermediate · vistas y tablas]
        IW[int_weather__daily · int_weather_extremes__daily<br/>int_locations · int_station_model_pairs · int_buoy_wave_model_pairs<br/>int_sea_temperature__daily<br/>int_pollen_dust__daily · int_dust__daily]
    end
    subgraph marts[marts · gold, todos con contrato]
        C[core: fct_observations · agg_daily_metrics<br/>dim_locations · dim_metrics · dim_date · dim_sources]
        D[dominios: weather · marine · energy · mobility<br/>air_quality · seismic · population · climate<br/>water · tourism · labour]
        Q[quality: data_quality_summary · source_health<br/>fct_observations_corrected · fct_anomaly_evaluations]
    end
    S1 --> ST --> IW --> D
    IW --> C
    ST --> C --> D
    S2 --> SQ --> Q
    S3 --> SO --> Q
    S4 --> SC --> Q
    C --> Q
```

| Capa | Materialización | Esquema | Qué hace |
|---|---|---|---|
| `staging` | vista | `dbt_staging` | Un modelo por tabla de origen y conector: la misma proyección (macro `staging_observations`), día local y marcas de dato ausente o sospechoso. |
| `intermediate` | vista, o tabla si lee una tabla | `dbt_intermediate` | Lógica que reutilizan varios marts. `int_weather__daily` pone en las mismas columnas el tiempo diario de AEMET (diario de origen), SOCIB y Open-Meteo (horarios agregados al día local), e `int_weather_extremes__daily` saca los extremos de cada día. `int_locations` (tabla) deja cada estación, punto y parada con su última posición, y `int_station_model_pairs` e `int_buoy_wave_model_pairs` (tablas) emparejan con ella cada estación o boya con el punto del modelo más cercano. `int_sea_temperature__daily` deja un valor de NOAA OISST por punto y día: el definitivo si ya se publicó, el provisional mientras tanto. `int_pollen_dust__daily` da el polen, el polvo y el UV de cada punto del modelo por día, e `int_dust__daily` resume el polvo de la isla por día (la media de los puntos) y marca los días de polvo. |
| `marts` | tabla / incremental | `gold` | Lo que se consulta, por dominio. Cada carpeta de dominio documenta sus modelos en su `_<dominio>.yml`. |

Las capas solo leen hacia abajo: staging lee las fuentes, e intermediate lee staging, seeds y otros intermedios,
nunca un mart (`dim_locations` publica `int_locations`, no al revés). Un intermedio que lee una tabla es tabla
también: dbt reconstruye una tabla en otra y borra la vieja con `CASCADE`, que se lleva las vistas que la leen. Los
seeds se recargan vaciándolos, sin borrarlos, así que una vista sí puede leerlos. Lo comprueba
`tests/test_dbt_layers.py`.

## Marts

Todos con contrato (ver [Contratos](#contratos)).

| Dominio | Modelo | Grano |
|---|---|---|
| core | `fct_observations` (**incremental, merge**) | fuente, entidad, métrica, hora |
| core | `agg_daily_metrics` (**incremental, delete+insert**) | serie y día local |
| core | `dim_locations`, `dim_metrics`, `dim_date`, `dim_sources` y `dim_source_texts` (seeds); snapshot `snap_locations` (SCD2) | fuente y entidad / fuente y métrica / día / fuente / fuente e idioma. El modelo dimensional completo está en [docs/data-model.md](../docs/data-model.md) |
| weather | `fct_weather_daily` | estación o punto de modelo y día: observación real junto al modelo |
| weather | `fct_model_bias_daily`, `agg_model_bias_by_station` | estación y día / estación: error del modelo |
| weather | `fct_weather_episodes` | episodio de lluvia, viento o mar |
| weather | `fct_weather_warnings`, `dim_warning_zones` (seed) | aviso de AEMET: zona, fenómeno y periodo seguido al mismo nivel / zona de aviso |
| marine | `fct_sea_conditions_hourly` | punto de costa y hora |
| marine | `fct_wave_model_comparison_hourly`, `agg_wave_model_bias_by_buoy` | boya y hora / boya: la ola de las boyas de SOCIB frente a Open-Meteo Marine |
| marine | `dim_sea_temperature_climatology` | punto de costa y día del año: la temperatura habitual del mar en 1991-2020 y su percentil 90 (ventana de 11 días y media móvil de 31, Hobday et al., 2016) |
| marine | `fct_sea_temperature_daily`, `fct_marine_heatwaves` | punto de costa y día / ola de calor: la temperatura del mar por satélite desde 1981, su anomalía y las olas de calor marinas (5 días o más sobre el percentil 90) |
| marine | `fct_sea_temperature_monthly` | mes: temperatura media del mar, anomalía frente a 1991-2020 y días de ola de calor marina |
| marine | `fct_sst_model_comparison_daily`, `agg_sst_model_bias_by_point` | punto y día / punto: la temperatura del mar de Open-Meteo Marine frente al satélite |
| energy | `fct_electricity_daily` | día: demanda, mix, % renovable, CO₂ e importación por el enlace con la península |
| mobility | `fct_bus_network_daily` (EMT), `fct_island_transit_daily` (CTM) | día: paradas con servicio, pasos programados, parada con más servicio |
| mobility | `dim_routes` | línea de bus, tren o metro, con su recorrido |
| mobility | `fct_bike_stations_hourly` (incremental), `fct_bike_stations_daily` | estación de BiciPalma y hora o día: bicis, eléctricas y anclajes libres (media, mínimo y máximo), ocupación y horas en que se vació o se llenó |
| population | `fct_population_yearly`, `dim_municipalities` (seed) | municipio y año: padrón, densidad y cambio / municipio, con su límite |
| population | `fct_human_pressure_daily` | día: personas presentes en la isla frente a las empadronadas |
| core | `fct_resources_monthly` | mes: turismo, reservas, lluvia, temperatura, demanda eléctrica y paro registrado, cada una con su anomalía frente al mismo mes |
| climate | `fct_climate_monthly` | mes: lluvia y temperatura de las estaciones de AEMET, anomalía frente al mismo mes, días calurosos y lluvia acumulada del año hidrológico |
| water | `fct_water_reserves_monthly`, `dim_aquifers` (seed) | mes: reservas de la isla, variación y anomalía frente al mismo mes de otros años, acuíferos bajo el 30 % |
| water | `fct_bathing_water_seasons`, `fct_bathing_water_island_yearly` | agua de baño y temporada / temporada: muestras de Náyade, peores resultados, restricciones y clase de la directiva 2006/7/CE (percentiles de los logaritmos de cuatro temporadas), frente a la clase oficial, y el porcentaje de excelentes de la isla |
| water | `fct_bathing_water_official_classes` | punto de muestreo y temporada: clase oficial del informe anual de Sanidad desde 2012 y su cambio frente al informe anterior |
| tourism | `fct_tourism_monthly` | mes: turistas internacionales, gasto, ocupación hotelera, pasajeros del aeropuerto e interanual |
| tourism | `fct_tourist_dwellings` | municipio y mes de referencia: viviendas turísticas, plazas, por habitante y cambio frente al recuento anterior |
| labour | `fct_unemployment_monthly`, `fct_unemployment_island_monthly` | municipio y mes / mes: paro registrado del SEPE por sexo y edad y por sector, por 1.000 habitantes, interanual y anomalía frente al mismo mes; los «<5» quedan nulos y marcados |
| labour | `agg_unemployment_seasonality` | zona (Mallorca o municipio) y año: paro medio de invierno (noviembre-febrero) frente al de verano (junio-septiembre) |
| air_quality | `fct_air_quality_monthly` | estación, contaminante y mes: media, máximo y cobertura del histórico de la GOIB (2002-2021) y de la EEA, con los meses representativos (≥ 75 % de horas) |
| air_quality | `fct_air_quality_model_bias_daily` | estación, contaminante y día: media de la estación oficial (EEA) junto al modelo CAMS y su diferencia |
| air_quality | `air_quality_hourly` | localidad y hora, con la banda del índice europeo |
| air_quality | `fct_pollen_dust_daily` | punto del modelo y día: polen de olivo y gramíneas (media, máximo y nivel de la Red Española de Aerobiología), polvo sahariano y UV máximo de CAMS |
| air_quality | `fct_dust_episodes` | episodio de polvo sahariano: días seguidos con la media de polvo de la isla ≥ 25 µg/m³ (islas y huecos), con el PM10 de las estaciones de la EEA frente a los días sin polvo de alrededor y el sesgo del PM10 de CAMS |
| air_quality | `agg_dust_pm10_by_station` | estación de la EEA: PM10 los días con polvo y el resto, y el sesgo de CAMS en cada caso |
| seismic | `fct_earthquakes` | sismo |
| quality | `data_quality_summary`, `source_health` | regla / fuente |
| quality | `fct_anomaly_evaluations` | ejecución, fuente, detector y tipo de fallo del benchmark de anomalías (`make evaluate`): fallos inyectados, detectados y precisión, con la ejecución más reciente de cada fuente marcada |
| quality | `fct_observations_corrected` | serie y hora de las estaciones desde la primera corrección: valor original, corregido y `value` (el corregido donde lo hay), con método, apoyo, sesgo y confianza |

## Targets

`profiles.yml` tiene dos targets en el mismo servidor, con los mismos esquemas y cada uno en su base de datos:

| Target | Base de datos | Quién lo usa |
|---|---|---|
| `prod` | `WAREHOUSE_DB` (`warehouse`), la de la plataforma | El DAG, `make dbt` y `make dbt-full-refresh`; `make sqlfluff`, que solo lee; y los jobs del CI que construyen sobre un warehouse vacío |
| `dev` (por defecto) | `WAREHOUSE_DEV_DB` (`warehouse_dev`) | `make dev-dbt`, el job de la muestra del CI y todo lo demás |

Sin `--target`, dbt construye en desarrollo: olvidarlo no reescribe el gold de la plataforma. Para lanzar dbt a mano
contra la plataforma hay que añadir `--target prod`.

Una rama se prueba en la base de datos de desarrollo, con Postgres levantado y desde el checkout de la rama
([dónde se ejecuta cada rama](../docs/git-workflow.md#dónde-se-ejecuta-cada-rama)):

```bash
make dev-db                              # crea warehouse_dev, o la vacía, y carga la muestra de sample/
make dev-dbt                             # dbt build con el target dev
make dev-dbt SELECT=+fct_weather_daily   # solo un mart y sus padres
make dev-run CONNECTORS=redata DAYS=7    # días reales de un conector (necesita también MinIO)
```

- `make dev-db` borra lo que hubiera, así que repetirlo da siempre lo mismo. Solo acepta una base de datos cuyo
  nombre acabe en `_dev`.
- `make dev-run` escribe en `warehouse_dev` y en los buckets `bronze-dev` y `silver-dev` (los nombres están en
  `config/dev.env`). Carga solo los días que se le piden: no recupera los que faltan desde la muestra.
- BiciPalma no se puede cargar con `make dev-run`: sus sondeos solo están en el bronze de la plataforma. Para los
  marts de bicis está la muestra.
- Los marts se miran con `docker compose exec postgres psql -U postgres -d warehouse_dev`. Grafana, la API y la web
  siguen leyendo la plataforma.
- El checkout de la rama necesita una copia del `.env` de la plataforma si sus contraseñas no son las de
  `.env.example`, o para cargar un conector con clave.
- Si `make dev-dbt` dice que faltan o sobran paquetes de dbt, la imagen de desarrollo es antigua:
  `docker compose --profile tools build toolbox`.

Lo acordado está en la [especificación 002](../specs/002-entornos-separados/spec.md).

## Registro de cada build

Al terminar, `dbt build` deja una fila en `ops.dbt_runs` (hook `on-run-end`, macro `record_dbt_run`): si era un build
completo o una selección, cuántos nodos pasaron, avisaron, fallaron y se omitieron, y cuáles fallaron o avisaron con
su mensaje. Tres alertas de Grafana leen esa tabla. Los demás comandos (`docs generate`, `source freshness`...) no
registran nada. Un build que muere antes de acabar no deja fila: lo cubre la alerta *Gold sin reconstruir*.

## Incrementales

Silver guarda `updated_at`, que cambia al insertar una fila o al cambiar su contenido. Es la marca de agua:

- `fct_observations` hace **merge** solo de las filas de silver con `updated_at` posterior al último build (menos
  `incremental_lookback`, 1 h, por las filas que se confirmaron mientras dbt leía). Un valor que pasa a ausente se
  actualiza y lo borra el post-hook, así que la tabla nunca guarda un valor obsoleto.
- `agg_daily_metrics` detecta los días de cada serie tocados desde el último build y los **recalcula enteros**
  (delete+insert), así que una hora que llega tarde corrige su día en vez de añadir una fila.
- Los datos que llegan tarde (AEMET publica con 3 días de retraso) no necesitan nada especial: llegan con un
  `updated_at` nuevo.

Lo comprueba el CI con datos reales. Construye la muestra en dos tandas, la segunda con filas que llegan tarde, un
valor corregido y uno que pasa a faltar. Al final, `fct_observations`, `agg_daily_metrics` y
`fct_bike_stations_hourly` tienen que quedar igual que construidos desde cero ([CI de dbt](#ci-de-dbt)).

`make dbt-full-refresh` reconstruye todo desde cero (necesario una vez al actualizar desde una versión anterior,
cuyas tablas gold no tenían las columnas nuevas).

## Freshness por conector

Las fuentes de silver se declaran una vez por conector sobre la misma tabla (`identifier` + `filter`), así que
`dbt source freshness` mide cada una con su ritmo: 36 h para las horarias y diarias, 5 días para AEMET, ninguno
para IGN (sin sismos no hay filas). El DAG lo ejecuta antes del build y solo **avisa**: una fuente atrasada aparece
en los logs y en `gold.source_health`, pero no bloquea la construcción de gold.

## Modelos de negocio

**Estación frente a modelo.** `int_station_model_pairs` empareja cada estación real (AEMET, SOCIB) con el punto de
Open-Meteo más cercano (macro `haversine_km`, máximo `model_pairing_max_km`). `fct_model_bias_daily` compara cada
día completo (modelo menos observación) y `agg_model_bias_by_station` resume por estación: sesgo, MAE y RMSE de la
temperatura media, sesgo de lluvia y acierto en días de lluvia. Con datos reales (30 días): frente a AEMET el modelo
apenas tiene sesgo (+0,03 °C, MAE 1,3 °C) y acierta el 90 % de los días de lluvia, pero en las estaciones de montaña
(Alfabia, 1.030 m; Son Torrella, 842 m) se pasa unos 6 °C: el punto del modelo está a nivel del mar, y el gradiente
térmico es de unos 6,5 °C por km. Por eso
`fct_model_bias_daily` da también el sesgo con el modelo llevado a la altura de la estación (columnas `_adjusted`).

**Episodios meteorológicos.** `int_weather_extremes__daily` saca los extremos de cada día en toda la isla (la
estación AEMET con más lluvia, la racha más fuerte, la ola más alta) y los compara con los umbrales de `vars`.
`fct_weather_episodes` agrupa los días seguidos en episodios con *gaps and islands* (fecha menos número de fila =
mismo grupo). Con datos reales salen 3 episodios en 30 días; el del 18-19 de octubre con lluvia, viento y mar a la
vez: 79,2 mm en Es Capdellà, 20 estaciones por encima de 30 mm, rachas de 87 km/h y olas de 2,6 m.

## Snapshot (SCD tipo 2)

`snapshots/snap_locations.yml` guarda el historial de coordenadas de cada estación, punto de modelo y parada
(`strategy: check` sobre `lat`/`lon`, `hard_deletes: invalidate`): si AEMET reubica una estación o EMT mueve una
parada, la versión anterior se cierra (`dbt_valid_to`) y se abre una nueva. Esquema `snapshots`. `int_locations`
(y con él `dim_locations`) toma las coordenadas del último valor que las trae: con la media, una estación reubicada se habría ido desplazando
día a día, y el ruido de la media ya había abierto versiones falsas en tres paradas de CTM.

Un test exige una sola versión vigente por ubicación. Las dos tandas del CI mueven una parada, así que comprueban
también que se cierra la versión anterior.

## Paquetes

Solo `dbt_utils` (1.4.1), fijado en `package-lock.yml`. Se instala en la imagen (`/opt/dbt/packages`, variable
`DBT_PACKAGES_INSTALL_PATH`) porque el proyecto se monta en solo lectura; en CI, con `dbt deps`. Se usa para
`date_spine` (`dim_date`), `generate_surrogate_key` (`episode_id`), `recency` y `expression_is_true`.

Si cambian los paquetes, hay que reconstruir la imagen de Airflow antes del siguiente build: con otros paquetes
instalados, dbt no arranca (*dbt expects 1 package(s)... found 3*), y CI no lo ve porque ejecuta `dbt deps`.

```bash
docker compose build airflow-scheduler
docker compose up -d --no-deps airflow-apiserver airflow-scheduler airflow-dag-processor
```

## Macros

La lógica que se repetía en varios marts está en una macro, para que no se separe:

- `hydrological_year(month)`: el año hidrológico de un mes (de septiembre a agosto, con el número del año en que
  acaba). Lo usan `fct_climate_monthly`, `fct_water_reserves_monthly` y `fct_resources_monthly`.
- `register_of_year(year, municipality)`: el último padrón publicado hasta ese año (de la isla o de un municipio),
  como `lateral` sobre `fct_population_yearly`: un año sin padrón aún usa el anterior. Lo usan el paro por
  municipio, las viviendas turísticas y la presión humana.
- `bathing_quality(class)`: el nombre de la clase de la directiva de aguas de baño (4 = excelente ... 1 =
  insuficiente), igual para la clase calculada y la oficial.
- `haversine_km`, `eaqi_band`, `pollen_level`, `staging_observations`, `transit_network_daily`, `event_sources`,
  `day_of_year_366`, `unemployment_season` y `record_dbt_run`, cada una con su comentario.

**Redondeo**: un cast a `numeric(p, s)` ya redondea (a la mitad, lejos del cero, como `round`), así que los marts
escriben `x::numeric(p, s)` y no `round(x, s)::numeric(p, s)`.

**Estadísticas**: cada tabla, incremental incluida, se analiza en cuanto se construye (post-hook de todos los modelos,
macro `analyze_if_table`). Postgres planifica con las estadísticas de las tablas que lee, y una tabla recién
reconstruida no tiene hasta que autovacuum la analiza, hasta un minuto después. `fct_model_bias_daily` empezaba un
segundo después de reconstruirse `fct_weather_daily` y se planificaba a ciegas: tardaba 5 minutos, y el 7 de
diciembre más de una hora, en un select que con estadísticas tarda 3 segundos.

## Contratos

Todos los marts tienen `contract: {enforced: true}`: nombre, tipo y descripción de cada columna, fijos. La clave
primaria y los `not_null` se crean en PostgreSQL, así que una clave duplicada hace fallar la construcción de la
tabla y la versión anterior sigue sirviendo; un cambio de columna falla en el build, no en Grafana ni en la API.
Donde el contrato ya garantiza el grano o el `not_null`, no hay además un test que lo repita.

Los dos incrementales grandes, `fct_observations` y `agg_daily_metrics`, llevan `not_null` en las columnas de su
grano pero no clave primaria: su `unique_key` ya tiene un índice único (el que necesitan el merge y el
delete+insert). Como dbt solo crea las constraints al crear la tabla, cambiarlas en un incremental pide
`make dbt-full-refresh`.

`tests/test_data_model_docs.py` exige que todo mart tenga contrato, que cada columna tenga su descripción y que esté
en el `_<dominio>.yml` de su carpeta.

## Tests

Una comprobación, un estilo:

- Genéricos de dbt: `not_null`, `unique`, `accepted_values`, `relationships`.
- Genéricos propios (`tests/generic/`): `unique_combination` (el grano de staging, intermedios y seeds; el de cada
  mart lo garantiza su clave primaria o su índice único) y `value_between` (todos los rangos: físicos, de
  porcentajes y de cocientes).
- De `dbt_utils`: `recency` (aviso si no hay datos de los últimos 4 días) y `expression_is_true` (relaciones entre
  columnas, como fin ≥ inicio).
- Singulares: completitud entre 0 y 1, que toda fuente de silver tenga su fila en `dim_sources` y que toda fuente
  tenga sus textos en cada idioma de `dim_source_texts`.
- **Severidad**: un test en error omite todo lo que depende de su modelo, así que se reserva para los datos rotos
  (clave duplicada, valor nulo). Una fuente de silver sin su fila en `dim_sources` solo avisa
  (`assert_every_source_is_described` y el `relationships` de `fct_observations`): en noviembre de 2026 una fuente
  aún en desarrollo dejó sin reconstruir los marts de tiempo y `source_health`. Que todo conector tenga su fila
  lo exige `tests/test_freshness_sla.py` en CI.
- **Con datos**: en cada PR, estos tests corren sobre tablas vacías y también sobre la muestra del warehouse real
  ([CI de dbt](#ci-de-dbt)).
- **Unit tests** de dbt (datos de entrada fijos y salida esperada, sin depender del warehouse). Los que comprueban
  un criterio de una especificación lo citan con `config: {meta: {spec: "001/C7"}}`:
  - `eaqi_band_is_the_worst_pollutant`: la banda del índice europeo es la del peor contaminante (también el SO₂),
    con las bandas revisadas en 2024; un valor justo en el límite cae en la banda de abajo.
  - `location_takes_its_latest_coordinates` (sobre `int_locations`): una parada que se mueve toma su posición nueva,
    no la media de las dos.
  - `aemet_rain_is_compared_with_the_model_over_its_pluviometric_day`: la lluvia de AEMET va de 07:00 a 07:00 UTC,
    así que el modelo se suma en esas mismas horas y no en el día local.
  - `earthquake_distance_and_latest_revision`: distancia Haversine (1° de latitud = 111,2 km) y que un sismo
    revisado conserve solo su última versión.
  - `consecutive_episode_days_form_one_episode`: un día tranquilo separa dos episodios.
  - `pollen_and_dust_days_are_hourly_means_without_suspect_values`: el día de un punto es la media y el máximo de
    sus horas, y un valor sospechoso no cuenta (9.999 µg/m³ de polvo no hacen un día de polvo).
  - `pollen_level_follows_the_rea_thresholds`: el nivel de polen es el de la media del día, no el de la hora punta,
    con los umbrales de cada polen.
  - `dust_episode_pm10_excess_is_against_the_calm_days_around_it`: un día sin polvo separa dos episodios, y el PM10
    extra de cada uno se mide frente a los días sin polvo de alrededor, nunca frente al otro episodio.
  - `marine_heatwave_needs_five_days_and_joins_short_gaps`: una ola de calor marina necesita 5 días seguidos sobre
    el percentil 90, y dos separadas por 2 días o menos son una sola, con el hueco dentro; con 3 días son dos.
  - `sea_temperature_takes_the_final_value_over_the_preliminary` (sobre `int_sea_temperature__daily`): un día de la
    NOAA con valor definitivo y provisional toma el definitivo; uno con solo el provisional lo toma y lo marca.
  - `local_day_of_a_clock_change_has_23_or_25_hours` (sobre `stg_open_meteo__observations`) y
    `clock_change_day_averages_its_23_or_25_hours` (sobre `int_weather__daily`): el día local del cambio de hora de
    marzo tiene 23 horas y el de octubre 25, y el tiempo diario las cuenta y las promedia todas.
  - `tourism_change_is_against_the_same_month_a_year_earlier`: el interanual compara con el mismo mes del año
    anterior.
  - `cruise_passengers_per_call_and_change`: cruceristas por escala e interanual de los cruceristas; un mes sin
    escalas (2020) no da cociente, en lugar de dividir entre cero.
  - `tourist_dwellings_change_is_against_the_previous_count`: el cambio de las viviendas
    turísticas es frente al recuento anterior, esté a la distancia que esté, y un recuento sin su padrón publicado
    usa el último padrón anterior.
  - `bathing_water_class_follows_the_directive_percentiles`: 16 muestras limpias en dos temporadas dan un agua
    excelente y 16 de 1.000 *E. coli* una insuficiente; una primera temporada sola no tiene clase aunque sus
    varios puntos sumen 16 muestras. `bathing_water_island_share_counts_classified_only`: el porcentaje de
    excelentes es sobre las aguas clasificadas y una temporada con solo informe oficial (2012) tiene su fila.
  - `bathing_water_official_change_is_against_the_report_before`: la clase oficial de un punto se compara solo
    con la del informe de la temporada anterior, y un punto que ya no está en Náyade se queda sin agua de baño.
  - `unemployment_seasonality_needs_whole_seasons`: el cociente invierno/verano del paro solo sale con los
    cuatro meses de verano y al menos tres de invierno (el año en curso aún no los tiene), y en un municipio
    solo sin totales «<5» ese año.
  - `water_reserve_anomaly_is_against_the_same_calendar_month`: la anomalía de las reservas es frente al mismo mes
    de otros años.
  - `climate_month_needs_a_complete_station`: un mes solo cuenta con estaciones que informan casi todos sus días.
  - `model_bias_is_compared_at_the_height_of_the_station`: el sesgo del modelo se corrige por la altura de la
    estación.
  - `anomaly_benchmark_latest_run_per_source`: cada fuente conserva su ejecución más reciente del benchmark, aunque
    una posterior no la incluya.
  - `bike_station_hour_pivots_its_metrics_and_flags_an_empty_moment`: cada métrica de una hora de BiciPalma es una
    columna, y un mínimo de 0 bicis marca la hora como vacía aunque la media sea mayor.
  - `source_sla_is_breached_when_its_data_is_older_than_agreed` (sobre `source_health`): con un SLA de
    24 horas, un último dato de hace 23 horas lo cumple y uno de hace 25 lo incumple; un aviso para mañana no
    cuenta como dato reciente.
  - `monthly_anomaly_is_against_the_same_month_of_other_years` (sobre `fct_resources_monthly`): la anomalía de un
    mes es frente al mismo mes de los otros años, nunca frente al mes anterior.
  - `corrected_observation_keeps_its_original_value` (sobre `fct_observations_corrected`): una hora corregida
    conserva su valor original junto al corregido, y una sin corrección sale con el suyo.
  - `daily_completeness_counts_values_and_stats_skip_suspect_ones` (sobre `agg_daily_metrics`): la completitud es
    la proporción de horas con valor, y un valor sospechoso cuenta para ella pero no para el mínimo, la media ni
    el máximo.

```bash
make dbt                # en la plataforma: source freshness (avisos) + dbt build
make dbt-full-refresh   # en la plataforma: reconstruye también los incrementales
make dev-dbt            # en la base de datos de desarrollo (Targets, más arriba)
```

## Exposures

`models/exposures.yml` declara quién consume los marts: un exposure por dashboard de Grafana (`grafana_home`,
`grafana_tourism_resources`, `grafana_climate_water`, `grafana_mobility`, `grafana_weather_environment`,
`grafana_operations`), la API REST (`rest_api`), el frontal web (`web`) y la fase de correcciones (`corrections_phase`). Aparecen en el grafo de linaje de la
documentación y se pueden seleccionar: `dbt build --select +exposure:grafana_climate_water` reconstruye y prueba
todo lo que lee ese dashboard.

## Documentación publicada

El workflow `dbt-docs.yml` genera `dbt docs` (modelos, columnas, tests y el grafo de linaje con las exposures) en
cada push a `develop` y lo publica en GitHub Pages:
**<https://alexandrecoll.github.io/MallorcaDataPlatform/>**. También guarda el `manifest.json` de `develop`, que
usa el slim CI.

## CI de dbt

- **sqlfluff** con el templater de dbt (compila cada modelo con dbt: refs, macros, paquetes e incrementales). Los
  avisos salen como anotaciones en el PR. Reglas en `.sqlfluff`; se excluyen ST06 (orden de columnas) y ST07
  (`USING`), que son decisiones de estilo del proyecto.
  En local, con la pila levantada, `make sqlfluff` hace lo mismo desde la imagen de desarrollo, con las versiones
  de CI (`requirements/dbt.txt`). `make sqlfluff SQL=models/marts/x.sql` revisa un solo modelo, y `make sqlfluff-fix`
  aplica las correcciones que sqlfluff sabe hacer.
- **Slim CI**: en un PR, `dbt build --select @state:modified --state state` construye solo lo que cambia, sus
  hijos y, como el warehouse de CI no tiene gold, los padres de todos ellos. El estado de referencia es el manifest de `develop`. Si no
  existe (primera vez o artefacto caducado), se construye todo.
- **Dos jobs**, con la misma selección:
  - `dbt build (empty warehouse)` construye sobre un Postgres vacío, como una instalación nueva. Construye dos veces
    para que también corra el camino incremental, y después prueba la API y las consultas de las alertas sobre esas
    tablas.
  - `dbt build (sample)` construye sobre una muestra del warehouse real, así que los tests de datos ven filas en
    cada PR. Es un entorno de desarrollo como el de `make dev-db` y `make dev-dbt` ([Targets](#targets)). La muestra
    está en `sample/`, y su [README](sample/README.md) explica qué contiene y cómo se graba (`make dbt-sample`).
    Después, `tests/test_dbt_sample.py` comprueba dos cosas. Primero, que cada mart construido tiene filas, salvo
    uno que diga en su YAML por qué puede quedar vacío (`meta: {may_be_empty: "<motivo>"}`). Segundo, construye la
    muestra en dos tandas en una base de datos aparte. Los tres incrementales tienen que acabar igual que
    construidos desde cero, y `snap_locations` con una sola versión vigente por ubicación. El job tiene un límite de
    10 minutos: si lo pasa, se recorta la muestra.

  Lo acordado está en la [especificación 001](../specs/001-tests-de-dbt-con-datos/spec.md).
