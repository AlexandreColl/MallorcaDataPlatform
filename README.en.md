# Mallorca Data Platform

[![CI](https://github.com/AlexandreColl/MallorcaDataPlatform/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/AlexandreColl/MallorcaDataPlatform/actions/workflows/ci.yml)
[![E2E](https://github.com/AlexandreColl/MallorcaDataPlatform/actions/workflows/e2e.yml/badge.svg)](https://github.com/AlexandreColl/MallorcaDataPlatform/actions/workflows/e2e.yml)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Falexandrecoll.github.io%2FMallorcaDataPlatform%2Fcoverage%2Fbadge.json)](https://alexandrecoll.github.io/MallorcaDataPlatform/coverage/)
[![dbt docs](https://img.shields.io/badge/dbt_docs-lineage-FF694B)](https://alexandrecoll.github.io/MallorcaDataPlatform/)
![Python](https://img.shields.io/badge/python-3.14-blue)
![Airflow](https://img.shields.io/badge/airflow-3.4-017CEE)
![Spark](https://img.shields.io/badge/pyspark-4.3-E25A1C)
![dbt](https://img.shields.io/badge/dbt-1.12-FF694B)

**English** · [Español](README.md)

A **modular, fully local** data platform built on real open data about Mallorca. One `docker compose up` starts
Airflow, PySpark, MinIO (S3), PostgreSQL, dbt and Grafana. A parameterised DAG extracts the chosen sources, checks
their quality and leaves everything ready to analyse.

The project, its web front end and the detailed documentation (`docs/`, the ADRs and each connector's README) are
written in Spanish; this page is the English overview.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/web/inicio-oscuro.png">
  <img alt="Home page of the web front end: five key figures against what is normal for each month and the map of Mallorca's stations" src="docs/img/web/inicio.png">
</picture>

```json
{"connectors": ["open_meteo"], "days": 30, "region": "mallorca"}
```

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/architecture-dark.svg">
  <img alt="Architecture: 21 open sources enter through Python connectors into bronze (MinIO); PySpark normalises them into silver (Delta Lake and Postgres); Python flags anomalies and proposes corrections; dbt builds gold in Postgres; the API, the web front end and Grafana serve it. Airflow orchestrates every step." src="docs/img/architecture.svg">
</picture>

The diagram is generated with `node scripts/architecture/diagram.mjs` (light and dark versions, Simple Icons logos).

Airflow orchestrates every arrow with the `mallorca_pipeline` DAG: one `ingest` task per connector, then
`detect_anomalies`, `correct_values` and `dbt_build`. Bronze lives in MinIO; silver in a Delta table in MinIO and in
Postgres; gold in Postgres.

| Layer | Where | Content |
|---|---|---|
| **bronze** | `s3://bronze/<source>/<dataset>/window=<from>_<to>/payload.json` | The API response, untouched. A deterministic key plus bucket versioning: a rerun does not duplicate and the previous raw file is kept |
| **silver** | Delta table `s3://silver/observations` (one partition per source, `source=…`) and `silver.observations` | A common schema: `source, entity, metric, ts, value, unit, quality, lat, lon` (+ `quality_reasons`, `run_id`, `ingested_at`). Each load is a version of the Delta table: history and time travel ([below](#silver-in-delta-lake)) |
| **gold** | `gold` schema (dbt: staging → intermediate → marts, [details](dbt/README.md)) | Incremental facts (`fct_observations`, `agg_daily_metrics`), marts per domain (daily weather, sea, electricity, bus, air quality, earthquakes) and the health of the sources |

### Design decisions

The full case, with its context, constraints, every decision and its reason, what was discarded and what it costs, is
in [docs/architecture.md](docs/architecture.md). It also covers what breaks first at 10× and 100× and what it would
cost on AWS ([trade-offs, costs and scaling](docs/architecture.md#5-trade-offs-costes-y-escalado)). Every decision has
its ADR in [docs/adr](docs/adr/README.md), including those that were superseded or rejected. The data model (silver,
the gold star schema, the grain of each fact and the contracts) is in [docs/data-model.md](docs/data-model.md). The
owner, licence, access and SLA of each source are in [docs/data-governance.md](docs/data-governance.md). In short:

- **A fixed core, interchangeable connectors.** The core only knows `extract()` and `normalize()` (and the optional
  `describe()`, which names stops and stations). A connector is a folder with its YAML, its extractor and its tests
  with recorded responses.
- **Idempotent at every layer**: full-day windows (always the same request), deterministic keys in bronze, `MERGE`
  into the silver Delta table and `INSERT … ON CONFLICT … WHERE IS DISTINCT FROM` in Postgres, so unchanged rows are
  not rewritten. The CI end-to-end test runs the DAG twice and checks that the row counts do not change.
- **One source down does not stop the rest.** Each connector is an independent task with retries (2, 4 and 8 min).
  If it finally fails, dbt rebuilds gold with what did load, and the failure is recorded in `ops.ingestion_runs` with
  its error type. When the source itself is down (unreachable, 5xx, or not published yet), the task is skipped rather
  than failed and the run is recorded as `unavailable`, apart from our own failures (`failed`)
  ([ADR 0022](docs/adr/0022-fuente-caida-no-es-un-fallo.md)).
  The next run of that source **recovers the missed days**: its window starts the day after its last
  successful load (up to `catch_up_days`; a longer gap in extra runs up to `recover_days`, where the API keeps
  the history). The end-to-end test tells an API that is down, or a source that stopped
  publishing (`SourceNotUpdatedError`: a warning), from a real failure (an error).
- **Flag ≠ correct.** Quality rules label (`ok` / `suspect` / `missing`) and explain (`quality_reasons`), but never
  change the value. Corrections go elsewhere, into `silver.corrections`, and gold shows both values
  ([below](#corrections-with-support-sources)).
- **Local first, cloud later.** MinIO speaks S3 and Spark uses S3A: moving to AWS means changing the endpoint and
  the credentials. With `S3_CREDENTIALS=role`, bronze and Spark write with temporary credentials of a
  least-privilege role, locally too against MinIO's STS ([details](infra/terraform/README.md)).

## Getting started

Requirements: Docker Engine with Compose and ~8 GB of free RAM (Linux, macOS or Windows with WSL2). A guide for
Windows with WSL2 + Debian (in Spanish): [docs/setup-windows.md](docs/setup-windows.md).

```bash
make up                                      # creates .env, builds the image and starts everything
make run CONNECTORS=open_meteo DAYS=30       # triggers the DAG (missing days only; ONLY_MISSING=false: all)
make run-local CONNECTORS=open_meteo DAYS=1  # the same pipeline without Airflow
make backfill CONNECTORS=aemet START=2016-09-01 END=2026-10-25  # history, one run per year
```

| Service | URL | Access |
|---|---|---|
| **Web** | http://localhost:3002 | the island in figures: KPIs, maps and the state of the sources ([below](#web-front-end)) |
| Airflow | http://localhost:8080 | no login (local demo mode) |
| Grafana | http://localhost:3000 | anonymous read-only · admin/admin |
| MinIO | http://localhost:9001 | minioadmin/minioadmin |
| REST API | http://localhost:8000/docs | public read-only (`api_reader` role) |
| PostgreSQL | localhost:5432 | `make psql` |
| Marquez (optional) | http://localhost:3001 | OpenLineage lineage, with `COMPOSE_PROFILES=lineage` ([below](#lineage-with-openlineage)) |

Other commands: `make help`.

**To change the code, use another clone.** The stack runs the checkout it mounts. A branch is tested from its own with
`make dev-db`, `make dev-run` and `make dev-dbt`, which write in a development database and buckets. With
`MDP_DEPLOY_BRANCH=develop` in `.env`, the platform refuses to run any other branch
([details, in Spanish](docs/git-workflow.md#dónde-se-ejecuta-cada-rama)).

**Restarting the computer neither loses nor repeats anything.** Postgres, MinIO, Grafana and the logs live in Docker
volumes (`make down` keeps them; only `make clean` deletes them). The DAG runs by itself every day
(`MDP_SCHEDULE=@daily`): if the computer was off, Airflow starts the pending run once when it comes back. Each
connector downloads only the days no successful load has covered, from the first missing one, and does not call its
source at all when nothing is missing ([ADR 0021](docs/adr/0021-solo-los-dias-que-faltan.md)).

## Connectors

| Connector | Status | Data | Key |
|---|---|---|---|
| [open_meteo](connectors/open_meteo/README.md) | ✅ | Air quality (CAMS), with olive and grass pollen, Saharan dust and UV, and weather, hourly, 6 towns | No |
| [redata](connectors/redata/README.md) | ✅ v0.2.0 | Hourly electricity demand, daily generation mix and CO₂ of the Balearic system | No |
| [socib](connectors/socib/README.md) | ✅ v0.2.1 | Real observations from 3 stations and 1 buoy (temperature, humidity, pressure, wind), hourly with the source's QC | No |
| [redmar](connectors/redmar/README.md) | ✅ | Hourly sea level at the Palma and Alcúdia tide gauges of Puertos del Estado (REDMAR network, since 2009) | No |
| [noaa_oisst](connectors/noaa_oisst/README.md) | ✅ | Daily satellite sea surface temperature (NOAA OISST v2.1, 0.25°) at 8 coastal points, since 1981 | No |
| [ign](connectors/ign/README.md) | ✅ v0.2.2 | Earthquakes located by the IGN in Mallorca and the surrounding sea (magnitude, depth, epicentre) | No |
| [emt_palma](connectors/emt_palma/README.md) | ✅ v0.2.3 | Scheduled buses and lines per stop and day (875 stops, static GTFS) | No |
| [open_meteo_marine](connectors/open_meteo_marine/README.md) | ✅ v0.2.4 | Waves, sea temperature, currents and sea level (model) at 8 points along the coast | No |
| [aemet](connectors/aemet/README.md) | ✅ v0.2.5 | Official daily values of AEMET's 33 stations in Mallorca (temperature, rain, humidity, wind, sunshine, pressure) | Yes |
| [ctm](connectors/ctm/README.md) | ✅ | TIB buses, SFM train and metro scheduled per stop and day across the island (763 stops, static GTFS) | No |
| [bicipalma](connectors/bicipalma/README.md) | ✅ | Free bikes (and e-bikes), docks and occupancy of the 106 BiciPalma stations, hour by hour, from the operator's GBFS feed polled every 5 minutes | No |
| [dataestur](connectors/dataestur/README.md) | ✅ | Monthly Balearic tourism: international tourists and their spending, hotel occupancy, Palma airport passengers and cruise passengers of the Balearic ports | No |
| [water_reserves](connectors/water_reserves/README.md) | ✅ | Groundwater reserves of Mallorca per aquifer and for the island, monthly (10 years for the island) | No |
| [goib_air_quality](connectors/goib_air_quality/README.md) | ✅ history | Hourly NO₂, O₃, PM10, PM2.5, SO₂ and CO from 11 official stations in Mallorca, 2002 to June 2021 (the regional government's catalogue). Only with `make backfill` | No |
| [eea_air_quality](connectors/eea_air_quality/README.md) | ✅ | Hourly NO₂, O₃, PM10, PM2.5, SO₂ and CO from 9 official stations in Mallorca (the regional network, through the EEA), verified since 2013 | No |
| [aemet_warnings](connectors/aemet_warnings/README.md) | ✅ | AEMET weather warnings (rain, storms, wind, coastal…) per zone of Mallorca and hour, level 0 to 3 | Yes |
| [ine_population](connectors/ine_population/README.md) | ✅ | Population of Mallorca's 53 municipalities on 1 January, by sex, from the INE register (since 1996) | No |
| [ine_tourist_housing](connectors/ine_tourist_housing/README.md) | ✅ | Tourist dwellings and beds of Mallorca's 53 municipalities, two counts a year from INE's experimental statistic (since August 2020) | No |
| [sepe_unemployment](connectors/sepe_unemployment/README.md) | ✅ | Registered unemployment of Mallorca's 53 municipalities each month, by sex and age and by sector, from SEPE (since 2006) | No |
| [nayade](connectors/nayade/README.md) | ✅ | E. coli and enterococci of every sample of Mallorca's 87 bathing waters in season, with the bathing advice and the restrictions (Náyade, Spanish Ministry of Health, since 2023) | No |
| [ibestat_iph](connectors/ibestat_iph/README.md) | ✅ | People present in Mallorca each day, residents plus visitors (Ibestat's Human Pressure Indicator, since 1997) | No |

### Open-Meteo

One request per dataset with every location of the region. 14 hourly metrics (PM10, PM2.5, NO₂, O₃, EAQI, olive and
grass pollen, Saharan dust, UV, temperature, humidity, precipitation, wind, pressure). With `DAYS=1` that is
6 × 24 × 14 = 2,016 observations. This is model data, not station data.

The forecast API serves 92 days only, but `make backfill CONNECTORS=open_meteo` loads the earlier years: air quality
comes from the same CAMS model (since 2013) and the weather from the archive of the same forecasts, which matches the
live series hour by hour since November 2022 and is the ERA5 reanalysis before. So the SOCIB and EEA stations are
compared with the model since 2017, like the SOCIB history. The bias changes level on 16-11-2022, the day the
archive switches from ERA5 to the forecasts: at Cala Millor, from −0.92 to −1.54 °C in the daily mean temperature.

**Pollen, Saharan dust and UV.** The same CAMS API serves dust since 2018, pollen since October 2020 (only in season
until November 2023) and UV since August 2022; `available_since` keeps older windows from asking for them. In gold,
`fct_pollen_dust_daily` gives the day's pollen level with the thresholds of the Spanish Aerobiology Network and
`fct_dust_episodes` the **Saharan dust episodes**: consecutive days whose island mean dust reaches 25 µg/m³, half the
EU daily PM10 limit. There were 24 from 2019 to 2026, with 44 days. During the 19 that have EEA stations, their PM10
rises from 20 to 56 µg/m³ on average, and the CAMS PM10 falls 5.6 µg/m³ short (32 in March 2025, with 185 µg/m³ of
dust in one hour): PM10 gaps filled with CAMS on a dust day come out low. Olive trees flower from April to June,
peaking in May, and reach the moderate level mostly at Sóller and Inca, among the olive groves (a daily mean of 218
grains/m³ at Sóller); at Palma almost never. The anomaly detectors skip these metrics: they are zero most of the time
and their peaks are the events themselves. On the web, *Weather and environment* has the pollen season, the dust of
the last year, the episodes and the dust at each station; in Grafana, dust against the station PM10 and an episodes
table. [Details and real tests](connectors/open_meteo/README.md).

### Open-Meteo Marine

The same API with wave and ocean models at 8 sea points around the island: wave height, period and direction, swell,
sea temperature, currents and sea level. It subclasses the Open-Meteo connector and only changes the points it
queries (the region's locations are inland). In Grafana: drops on the map coloured and sized by wave height; the
other metrics in the selector.

### AEMET

**Daily** climate values of AEMET's official stations in Mallorca (mean, minimum and maximum temperature, rain,
humidity, wind, hours of sunshine and pressure). It needs a free API key in `.env` (`AEMET_API_KEY`); without it the
connector is left out of the default selection. The API takes two steps, accepts up to 25 stations per request and
publishes 2-3 days late, so the connector declares `lag_days: 3`. In Grafana: sun and cloud icons on the map with
the last published day.

### AEMET (warnings)

AEMET's warnings (Meteoalerta) for the nine zones of Mallorca (five on land and four of coastal waters), hour by hour
and per phenomenon: rain, storms, wind, coastal events, temperatures, fog, *rissagas*… The value is the level: 0 no
risk, 1 yellow, 2 orange and 3 red. It uses the same key as `aemet`. Each AEMET issue is a snapshot of the warnings in
force: a warning that stops appearing has been withdrawn, with no `Cancel`. So every hour takes its level from the
snapshot in force at the time. The archive gives the past hours and the latest issue gives today and the coming days.
In gold, `fct_weather_warnings` gives one period per warning; on the web, a map with the zones coloured by level.
[Details and real tests](connectors/aemet_warnings/README.md).

### INE (population)

The population of each municipality of Mallorca on 1 January, by sex, from INE's continuous register (table 2860,
since 1996; there was no register in 1997). It is the first yearly source: the core gained `frequency: 1y` (gaps
counted in calendar years). Each run re-reads the last three years, because INE revises the figures once, and the
window ends 350 days before yesterday, because a year's figures come out in mid-December. The `dim_municipalities`
seed holds the boundary of each municipality (IGN, simplified to about 150 m). In gold, `fct_population_yearly` adds
the density and the change since the previous register; the island total is the sum of its municipalities. On the
web, the Mobility dashboard crosses the population with the stops of each municipality: on a weekday Palma has 186
scheduled calls per 1,000 inhabitants and Manacor 27.
[Details and real tests](connectors/ine_population/README.md).

### INE (tourist dwellings)

The tourist dwellings, their beds and the beds per dwelling of each municipality of Mallorca, from INE's
experimental statistic that counts the listings of the main holiday rental platforms (table 39363, since August
2020). The table covers all of Spain: the connector filters it to the 53 municipalities with one `tv` per
municipality, and the download drops from 44 MB to 300 KB. There are two counts a year, but their months have moved
(February and August until 2024; May and November since), so the dataset is `frequency: event`: no gaps rule, the
other quality rules apply. In gold, `fct_tourist_dwellings` adds the change since the previous count and the weight
against the register. On the web, the Mobility map has one more layer: in May 2026 the island had 14,756 tourist
dwellings (27 % fewer than in August 2020); Pollença has 132 per 1,000 inhabitants and Palma 1.2.
[Details and real tests](connectors/ine_tourist_housing/README.md).

### SEPE (registered unemployment)

The people registered as unemployed on the last working day of each month in each municipality of Mallorca, by
sex and age and by sector, from SEPE's open data (one CSV a year since 2006, about 10 MB with the whole of Spain).
Bronze keeps only the Balearic lines of the window's months, with the SHA-256 of the whole file. Since 2022 SEPE
publishes every count from 1 to 4 as `<5`: it is stored as null, never as 5, and a new per-metric option of the
core (`suppressed_below`) keeps the null and gaps rules from counting it as a failure. The months missing from
the CSV (May to December 2013 and December 2020) come from the province's monthly PDF, checked line by line. In
gold, `fct_unemployment_monthly` and
`fct_unemployment_island_monthly` give the unemployment per 1,000 inhabitants, the year-on-year change and the
anomaly against the same month, and `agg_unemployment_seasonality` winter against summer unemployment: almost
50 % more in winter up to 2019 (1.49) and 14 % in 2025, after the 2022 labour reform. On the web, Tourism and
resources correlates it with tourists, the airport and cruise passengers, and the Mobility map has an
unemployment-per-inhabitant layer.
[Details and real tests](connectors/sepe_unemployment/README.md).

### Ibestat (human pressure)

The people present in Mallorca each day: the registered residents, plus the visitors arriving by port or airport,
minus the residents who are away (Human Pressure Indicator, dataset `000011A_000002` of Ibestat's eDatos API, since
1997). The API returns a flat cube. The connector asks only for Mallorca and the days of the window, without
metadata, in requests of one year at most. Recent days are estimates and get revised, so each run re-reads 120 days.
The window ends 95 days before yesterday, because a month comes out early in the third month after it. In gold,
`fct_human_pressure_daily` compares it with the register: on 11 August 2026 there were 1,517,631 people on the
island, 1.58 per resident. On the web, Mobility overlays the last three years against the registered population.
[Details and real tests](connectors/ibestat_iph/README.md).

### REData

Red Eléctrica publishes the whole Balearic electricity system (Mallorca is ~80 % of the demand). Three datasets with
different granularities, each with its own `frequency` for the gap rule:

| Dataset | Granularity | Metrics |
|---|---|---|
| Demand | hourly (requests split into 28-day blocks) | `electricity_demand` (MWh) |
| Generation | daily | `generation_<technology>` and `generation_total` (MWh) |
| Emissions | daily | `co2_emissions` (tCO2eq), `co2_intensity` (tCO2eq/MWh) |

The API's series are mapped to metrics in the YAML; a new series (say, a technology that joins the mix) raises a
warning instead of being silently lost. In Grafana: hourly demand and CO₂ intensity on one chart, and the mix by
technology in the series table.

### SOCIB

**Real** observations from weather stations (ParcBit, Cala Millor, Muro) and from the Bay of Palma buoy, read as CSV
from SOCIB's THREDDS server (no key). The data arrives every 1-10 minutes with SOCIB's QC per variable; the connector
aggregates it by hour using only the good samples and flags as `suspect` the hours with fewer than 50 % valid
samples. The metrics are named as in Open-Meteo, so Grafana compares the real station with the model on one chart.

It also reads the **waves** of the two active buoys, in the Bay of Palma and off Portocolom: the significant and the
maximum height every half hour, aggregated by hour (`wave_height`, as in Open-Meteo Marine, and `wave_height_max`).
The days before the `latest` file come from the monthly files of the archive, one per month and deployment, so
`make backfill CONNECTORS=socib` loads the history: it goes back to March 2017 at Cala Millor and to 2022 at Platja
de Muro; the other stations start in 2025 and 2026.

**Buoys against the wave model**: each buoy is paired with the nearest Open-Meteo Marine point (under 2 km away) and
their significant heights are compared hour by hour (`fct_wave_model_comparison_hourly`, and the summary per buoy
in `agg_wave_model_bias_by_buoy`, `GET /v1/sea/model-bias` and the web). From August to 14 November 2026:

| Buoy | Hours | Buoy (mean) | Model (mean) | Bias | Mean error | RMSE | r |
|---|---|---|---|---|---|---|---|
| Bay of Palma | 2,498 | 0.34 m | 0.39 m | +0.05 m | 0.16 m | 0.23 m | 0.80 |
| Portocolom | 361 | 0.86 m | 0.78 m | −0.08 m | 0.18 m | 0.45 m | 0.63 |

In the bay, with a calm sea (under 0.5 m), the model gives 40 % more sea than the buoy measures: its ~5 km cell looks
out to open water and the buoy sits in a sheltered bay. Off Portocolom it is the other way round with a small sea,
and the RMSE (0.45 m), well above the mean error, gives away a few hours with large misses.

### Tide gauges (Puertos del Estado)

The Palma and Alcúdia tide gauges of the REDMAR network, read from the THREDDS server of Puertos del Estado without
a key. Each day is a NetCDF file with the sea level every half second; the connector asks OPeNDAP, as text, for one
value a minute (about 60 KB a day instead of 5.4 MB) and averages per hour the ones the source marks as good.

- **The level is the height above each harbour's datum**, about 4.2 m. It follows the tide and the storms at each
  gauge, but cannot be compared with the Open-Meteo Marine model, which measures above the mean sea level.
- **In 2026 whole hours are missing**, about 6 in 24 and the same at both gauges; in 2024 and before the files are
  almost complete. An hour without a single good minute is stored as `missing`.
- It replaces the SOCIB tide gauges, which stopped publishing in Mallorca between 2019 and 2024.

### Satellite sea temperature (NOAA OISST)

The daily sea surface temperature of NOAA OISST v2.1 (satellite, ships and buoys on a 0.25° grid) since September
1981, at the sea cell nearest to each of the 8 coastal points of Open-Meteo Marine. It is read from NOAA
CoastWatch's ERDDAP without a key: one 3 × 5 cell box per window instead of one request per point. The final value
comes about 16 days late and the preliminary one the next day; they are two metrics, and gold takes the final one as
soon as it exists. ERDDAP's time axis lacked 1,196 days (most of them in 1992-1998): the connector asks NOAA PSL's
copy for them over OPeNDAP, and silver is complete, 16,507 days at the 8 points.

In gold, `dim_sea_temperature_climatology` gives the usual temperature of each day of the year in 1991-2020 (11-day
window and 31-day moving mean, as in Hobday et al., 2016) and `fct_sea_temperature_daily` the anomaly and the
**marine heatwaves**: 5 or more days in a row above the 90th percentile, with gaps and islands. The mean anomaly goes
from −0.48 °C in the eighties to +1.05 °C since 2020, and the heatwave days from 1.5 a year to 136. The 2026 heatwave
off Palma lasted 131 days (15 June to 23 October), with 29.9 °C on 7 August, the highest value of the series. On the
web, *Climate and water* puts the sea anomaly next to the air one; Grafana adds a table of heatwaves. Open-Meteo
Marine comes out 0.2 to 0.6 °C warmer than the satellite, with r = 0.99.
[Details and real tests](connectors/noaa_oisst/README.md).

### IGN (earthquakes)

Earthquakes located by Spain's National Geographic Institute, read from EMSC's FDSN service (a standard, no key) in
the box of the region widened by 1° around the island. It is the first **event** source: there is no regular
sampling, so its dataset declares `frequency: event` (no gap rule), and a window without earthquakes, the usual case,
is a successful run with 0 rows. In gold, `fct_earthquakes` gives one row per earthquake with its distance to Palma;
in Grafana they appear on the map (size and colour by magnitude) and in a stat panel. Real test: 57 earthquakes since
2020, maximum magnitude 3.0.

### EMT Palma (city buses)

EMT Palma's static GTFS (open on its GitHub, no key) turned into a **daily series per stop**: for each day the
connector resolves the services that run (the weekly calendar plus the holiday exceptions) and counts the scheduled
buses and the distinct lines calling at each of the 875 stops. EMT publishes trips as frequencies
(`frequencies.txt`: "every 20 min from 07:15 to 20:35"), which the connector expands. Days outside the feed's
validity produce no rows, so the gap rule flags them. In Grafana, a heat map of the service. Real test: about 78,000
bus calls on a weekday, 52,800 on a Sunday.

### CTM (island buses, train and metro)

The GTFS of the Consorci de Transports de Mallorca (no key, CC BY 4.0) with the same logic as EMT, now in
`core/connectors/gtfs.py`: TIB buses, SFM train and metro scheduled, and lines per stop and day, at the island's 763
stops. Without `frequencies.txt`, each trip counts once per stop; seasonal timetables show up as services that end on
31 October. In gold, `fct_island_transit_daily`; in Grafana, the same heat map as EMT. Real test: about 41,000 calls
on a weekday, 35,000 on a Sunday; Palma's Estació Intermodal has 1,028 a day.

### BiciPalma (public bikes)

The first **live source**: the GBFS feed Nextbike publishes for BiciPalma (no key, CC0) only gives the state of right
now, with no history. A separate DAG, `live_poll`, keeps the answer untouched in bronze every 5 minutes, without Spark
(about 2 seconds and 75 MB per poll). The daily connector does not call the API: it reads those snapshots and writes,
per station and hour, the mean, minimum and maximum of the free bikes and free docks, the e-bikes and the occupancy.
The hours before the first poll do not count as gaps ([ADR 0026](docs/adr/0026-fuentes-en-vivo-sin-historico.md)).
CityBikes gives the same numbers because it reads the same feed, so it is no fallback. In gold,
`fct_bike_stations_hourly` and `fct_bike_stations_daily`; on the web, the 106 stations on the Mobility map with their
card. Real test: 581 free bikes in the late afternoon, 23 % of them electric, and between 9 and 19 stations without a
bike at some moment of each hour.
[Details and real tests](connectors/bicipalma/README.md).

### Air quality (EEA)

Hourly measurements from the 9 official stations in Mallorca, from the European Environment Agency's download
service: a JSON search returns one Parquet file per station and pollutant, about two hours behind real time. OpenAQ
and aqicn were tried first: they republish the same stations, OpenAQ with only 30 % of the hours and aqicn without
history and in AQI sub-indices instead of concentrations. Pollutants are named as in Open-Meteo, and
`fct_air_quality_model_bias_daily` compares each station with the CAMS model. In Grafana, the stations appear on the
Home map and the model error in Weather and environment. Real test: the model falls short on NO₂ by the traffic at
Foners (−6 µg/m³) and overshoots ozone in Palma (+20), exactly where the traffic's NO consumes it.

The years already verified come from the EEA's E1a files (since 2013) and the later ones from the up-to-date files:
the connector splits the window by year and looks for each part in its dataset. A backfill from July
2021 to 2025 (1.38 million hourly values in 19 chunks, about 10 minutes) joins the GOIB history with the current
data, and `fct_air_quality_monthly` is continuous since 2002. Foners' NO₂ stays around 22 µg/m³ after the lockdown
(21.6 in 2025), without returning to the 31.6 of 2019.

### Air quality history (GOIB)

The regional government's open data catalogue (CKAN API) holds hourly measurements from 11 stations in Mallorca from
2002 to June 2021, and nothing newer. It is a history connector: disabled in the daily run and loaded once with
`make backfill`. The files come in three different formats (separator, date order and header), and the hour was
checked hour by hour against the EEA's verified files. The stations are named as in `eea_air_quality`, and
`fct_air_quality_monthly` joins them into one monthly series per station. Real test: almost 5 million hourly values
in about 45 minutes of backfill. Foners' NO₂, by Palma's traffic, falls from an annual mean of 52.7 µg/m³ in 2002
(above the EU limit of 40) to 31.6 in 2019 and 24 in 2020, the lockdown year; the island's ozone rises from 56 to
70 µg/m³.

### Water reserves

The groundwater reserves the regional government publishes each month: the last 13 months of Mallorca's 18 water
bodies and the island in an ODS sheet, and ten years of the island in the PDF chart, whose labels are text. The files
change name every month, so the connector finds them on the page by the link text. As reserves are seasonal,
`fct_water_reserves_monthly` compares each month with the mean of the same month in other years. Real test: August
2026, 38 %, the lowest August in ten years (11.5 points below the mean).

### Bathing waters (Náyade)

Every sample of Mallorca's 87 bathing waters (113 sampling points) from April to September: *E. coli*, intestinal
enterococci and the advice that came with it, plus the bathing restrictions. Náyade, the national system of the
Spanish Ministry of Health, has no API: the connector reads its form pages, which answer without a session, and keeps
the four seasons they show (since 2023). With no samples in winter it is an event source: seven months without data
are not gaps. In gold, `fct_bathing_water_seasons` computes the class of the EU Directive 2006/7/EC (95th and 90th
percentiles of the logarithms over four seasons) for each bathing water and season, with its change against the
previous one, and `fct_bathing_water_island_yearly` the share of excellent waters: 73.6 % in 2024, 75.9 % in 2025
and 79.3 % in 2026 (69 excellent, 16 good, 1 sufficient and 1 poor). The web draws them on a map of Climate and
water, with each beach's card, and Grafana in three panels. The **official classification** of each point comes from
the Ministry's yearly reports listed by Náyade (PDF, since 2012; the EEA did not answer):
`fct_bathing_water_official_classes` has the series from 2012 to 2024, in which excellent points fall from 91-94 %
(2012-2014) to 70 % (2022-2024), and in 2024 the computed class matches the official one in 75 of the 87 bathing
waters. [Details and real tests](connectors/nayade/README.md).

### Dataestur (tourism)

Four monthly tables from SEGITTUR's API (no key): international tourists (FRONTUR) and their spending (EGATUR) in the
Balearic Islands, hotel occupancy (EOH) and Palma airport passengers (AENA). The API answers in xlsx, which the
connector reads with the standard library, and a misspelt filter returns an empty sheet with HTTP 200, which is
treated as an error. It is the first monthly source: the core gained `frequency: 1mo` (gaps counted in calendar
months) and `min_days`, so the daily run always re-reads the last year and picks up revisions. In gold,
`fct_tourism_monthly` with the spending per tourist and the year-on-year change; in Grafana, a panel with the last
three years. Real test: ten years in one minute; August 2026, 2.6 M tourists (+2.6 %) and 4.8 M passengers in Palma.

**Cruise passengers** come from the same API: Puertos del Estado's port traffic (`PUERTOS_DL`) for the Balearic port
authority (APB), monthly since 2005, with cruise passengers, cruise calls and all passengers. It adds up the five
ports (Palma is about two thirds) and does not split home-port from transit passengers. The APB itself publishes
more detail, but as one PNG image per port and month; its figures match Dataestur's. They are the passengers each
call declares, not an independent count (the press says they often come from the ship's capacity). Each table starts
in a different year, and `first_month` keeps backfills from asking for months that do not exist (FRONTUR and EGATUR
answer HTTP 500 before 2016). In gold, cruise passengers, calls and their year-on-year change in
`fct_tourism_monthly`, and their anomaly against the same month in `fct_resources_monthly`; on the web and in
Grafana, a panel of cruise passengers against the airport. Real test: August 2026, 393,270 cruise passengers (+7.4 %)
in 122 calls.

Adding a source (in Spanish): [docs/adding-a-connector.md](docs/adding-a-connector.md).

## Silver in Delta Lake

The silver lake (`s3://silver/observations`) is a [Delta Lake](https://delta.io/) table: Parquet files with one
partition per source (`source=…`), plus a `_delta_log` with one JSON commit per write that says which files make up
each version ([core/lake.py](core/lake.py)).

- **`MERGE` instead of overwriting partitions.** Each connector run does a `MERGE` on the key (source, entity,
  metric, hour). New rows are inserted, changed rows are updated, and unchanged rows are dropped beforehand, because
  Delta rewrites every file with a matching row. So rerunning a window without changes writes nothing and creates no
  version, just as the Postgres upsert leaves those rows alone. The condition names the source and the days of the
  window, and the statistics of each file (minimum and maximum `ts` and `date`) leave out the files without those
  days.
- **History, time travel and changes.** Each commit is a version. `make silver-history` lists them with their
  inserted and updated rows, and the table can be read as it was at a version or a time. `make silver-changes
  VERSION=n` lists the rows that appeared, disappeared or changed value or quality since version `n`. It uses the
  Change Data Feed, which keeps the rows each commit touched, instead of comparing two copies of 9 million rows:
  that comparison ran out of memory with 1 GB.
- **Few large files.** The Parquet lake had one partition per source and day: 16,973 partitions of about 17 KB, in
  67,000 files, when Delta and Athena work best with files of tens of MB. The first run converts it in place
  (`CONVERT TO DELTA`, which only writes the log) and rewrites it once per source: 29 files are left.
  `make silver-maintain` compacts each source into files of up to 32 MB ordered by hour (`OPTIMIZE … ZORDER BY
  (ts)`) and deletes the files that are no longer part of any version of the last 7 days (`VACUUM`). Time travel
  reaches as far as those files do. In between, Delta's auto compaction merges each run's new file with those of its
  source: the pipeline keeps one file per source (8-25 s more per run, inside the lock).
- **One writer at a time.** The DAG runs two connectors at once, that is, two Spark drivers, and a Postgres advisory
  lock serialises their commits. Since 4.5, Delta also creates each commit with an S3 "write if absent": without the
  lock, two writers would conflict, but neither would overwrite the other's commit.
- **No Python package.** `delta-spark` caps PySpark at 4.3.0, which holds back even its patches. The image only ships
  Delta 4.5's jars for Spark 4.3, and the code uses SQL (`MERGE INTO`, `DESCRIBE HISTORY`, `readChangeFeed`).

Real test (2 November 2026, 9.1 million rows):

| Step | Result |
|---|---|
| Converting the Parquet lake | 67,326 files (288 MiB), 8 min, once |
| Rewriting per source | 16,960 files → 29, 2.5 min, once |
| `OPTIMIZE … ZORDER BY (ts)` | 29 → 12 files, 2.7 min (25 min with the per-day partitioning, which left 16,828) |
| Open-Meteo, 2 new days | 4,320 rows inserted, a new version |
| Rerunning the same window | 0 rows, no version, 44 s |

On AWS, Athena reads the table through its log ([infra/terraform](infra/terraform/README.md)).

## Lineage with OpenLineage

Every DAG run can report what each step read and wrote, in the open [OpenLineage](https://openlineage.io/) format.
The events are stored and drawn by [Marquez](https://marquezproject.ai/), its reference implementation. It is
optional: two lines of `.env` turn it on and, without them, nothing is sent.

```bash
COMPOSE_PROFILES=lineage           # starts Marquez: UI at http://localhost:3001, API on :5000
OPENLINEAGE_URL=http://marquez:5000
```

- **Airflow.** The tasks declare the data they read and write as assets, and the OpenLineage provider sends them
  with each run:
  - `ingest` writes bronze, the silver Delta table and `silver.observations`;
  - `detect_anomalies` reads `silver.observations` and writes `silver.anomalies`;
  - `correct_values` reads both and writes `silver.corrections`.

  The same assets show up in Airflow's *Assets* view.
- **dbt.** With `OPENLINEAGE_URL`, `dbt_build` runs `dbt-ol` instead of `dbt`. Each model and test is a job with its
  inputs, its output and **column-level lineage** (`gold.fct_observations.value` ← `stg_silver__observations.value`).
  They all hang from the `dbt_build` run.
- **One graph.** The tables have the same name on both sides (`postgres://postgres:5432`,
  `warehouse.silver.observations`). So the graph joins the Airflow tasks with the dbt models: from ingestion to gold,
  through anomalies and corrections.

![Lineage of gold.fct_observations_corrected in Marquez](docs/img/linaje.png)

Real test (DAG with Open-Meteo and the EEA): 6 Airflow tasks and 75 dbt jobs in Marquez, and 12 columns with lineage
in `gold.fct_observations`.

Spark sends no events of its own. Its rows come from Python, not from a Spark read, so its integration would only
repeat what `ingest` already declares. Marquez has not published a release since March 2025 (0.51.1), but the events
are standard OpenLineage and any other backend accepts them by changing `OPENLINEAGE_URL`.

## Data quality

Reusable rules in `core/quality/`, configured from each connector's YAML:

| Rule | Type | What it detects |
|---|---|---|
| `not_null` | row | null values → `missing` |
| `source_qc` | row | values the source itself flags as doubtful (e.g. SOCIB's QC) → `suspect` |
| `range` | row | values outside the metric's physical range → `suspect` |
| `duplicate` | row | the same (source, entity, metric, ts) repeated → collapsed, keeping the non-null value |
| `gaps` | series | missing time steps according to the connector's `frequency` (not applied to event sources) |

Results per run in `quality.check_results`; in Grafana, the share of suspect values, the completeness of the series
table and the collapsed *Operación* row.

## Anomaly detection

Quality rules discard the impossible (a humidity of 140 %); the detectors in `core/anomaly/` look for the
improbable: possible values that do not fit their own series. They only **flag**: they write to `silver.anomalies`
(value, expected value, score, threshold, `run_id`) and never change `silver.observations`.

- **`Detector` interface**: scores all the series of one entity (a town, station or point) in pandas, so it is
  tested without Spark; the runner spreads it across entities with `groupBy().applyInPandas()`. Univariate detectors
  (`UnivariateDetector`) look at each metric on its own; multivariate ones, at how metrics move together.
- **`robust_zscore`**: Iglewicz and Hoaglin's modified z-score, `0.6745 · (x − median) / MAD` over a centred rolling
  window (7 days for hourly series, 31 for daily ones). The median and the MAD barely move with the spike they look
  for, unlike the mean and the standard deviation. A nearly constant window (MAD = 0) is not scored.
- **`seasonal_residual`**: removes the cycle before scoring. The expected value is the median of the same hour on the
  3 days before and the 3 after (the same weekday for daily series), and the residual is scored like the z-score.
  It also scores the **change** since the previous hour against that hour's change on other days: one day's weather
  moves the level of every hour, but much less how much each hour warms or cools. An odd change involves two values
  and is blamed on the one further from its level, so the return to normal after a fault flags the last bad value
  and not the first good one. It is the only one that sees a wrong clock.
- **`isolation_forest`** (scikit-learn): one forest per entity over all its metrics at once. Each instant is
  described, per metric, by its value, its change, how many equal values in a row it has and its distance to the
  usual value at that hour, plus the hour itself. It isolates the rare instants (5 % of each entity,
  `contamination`) and blames the metric whose features are furthest from their median. It needs 48 complete
  instants: AEMET's daily series do not reach that.
- **`vote`**: the platform's answer. It joins the seasonal residual and the forest, which fail on different things
  (`min_votes: 1`; with 2 only what both flag remains). Its score is the number of votes.
- The DAG's `detect_anomalies` task runs after ingestion, even if a source failed. Each run rescores at least the
  last `rescore_days` (14) and, further back, the days each source loaded in that run: a recovered gap, NOAA's final
  product (16 days later) or Ibestat's index (three months later). It replaces its result, so data that arrives late
  is judged with its neighbours, and the task is idempotent.
- Configuration in [config/anomaly.yaml](config/anomaly.yaml): each detector's parameters and what is not analysed
  (earthquakes, EMT and CTM timetables and the monthly statistics of Dataestur and water reserves; precipitation,
  sunshine and wave direction). By hand: `make detect DAYS=30`.

With 30 real days (195,000 values) the z-score flags 1,738, mostly real episodes (the storm of 18-19 October, swell
in Alcúdia) and the night-time NO₂ peaks; the seasonal residual, 1,644; the Isolation Forest, 1,112, and the vote,
2,404 (1.2 %). The four take 2 min 50 s on local Spark.

In Grafana, anomalies are drawn as annotations on the series: in the Weather and environment explorer (the chosen
metric and entities), on the stations' NO₂ (off by default, because there are nine) and on the before-and-after
chart of Operación. Consecutive anomalous hours of a series are one band, with the range of values and the expected
value, so a storm is one mark, not thirty. The Operación tables list them one by one.

### Measuring the detectors with injected faults

Real anomalies do not come labelled, so there is no way to know how many are missed. `make evaluate` creates that
ground truth: it takes recent series from three sources, **injects known faults** with a fixed seed and scores each
clean and corrupted series (`core/anomaly/faults.py` and `evaluation.py`). Each source is measured on its own,
because they are not equally easy:

- **Open-Meteo**: a model, with complete and smooth series. The easy case.
- **SOCIB**: real weather stations, with the noise of their sensors.
- **EEA**: air quality stations, with pollutants that rise and fall with traffic.

| Fault | What it simulates | Shape | Scope |
|---|---|---|---|
| `spike` | a wrong reading, a decimal comma | one value ± 4-8 robust σ | one series |
| `frozen` | a repeated payload, a hung logger | 6-24 hours with the last good value | the whole station |
| `drift` | a sensor going out of calibration | a ramp of 2-4 σ over 48-120 hours | one series |
| `shift` | a wrong clock or time zone | 6-24 hours with the values of 12 hours earlier | the whole station |

A wrong clock or a repeated payload does not hit one sensor alone: the logger is the same for the whole station. So
`frozen` and `shift` fall on every metric of the station at once, at the same hours (`scope: station` in
`config/anomaly.yaml`).

A flag on an injected value is a hit; a new flag on a clean value, a false alarm. What the detector already flagged
in the clean series (real episodes) is counted separately and not penalised. Gaps are not injected: a missing value
cannot be flagged, and the `gaps` rule already counts them. Results in `quality.anomaly_evaluations`; faults
detected (some value flagged) in the 30 days to 22 November 2026, with 39,720 Open-Meteo values, 13,332 SOCIB values
and 21,859 EEA values:

| Source | Detector | Spikes | Drifts | Frozen | Shift | Precision |
|---|---|---|---|---|---|---|
| Open-Meteo | `robust_zscore` | 88 % | 11 % | 0 % | 6 % | 87 % |
| Open-Meteo | `seasonal_residual` | 97 % | 83 % | 24 % | 50 % | 81 % |
| Open-Meteo | `isolation_forest` | 24 % | 11 % | 24 % | 0 % | 87 % |
| Open-Meteo | `vote` (seasonal or forest) | 98 % | 83 % | 44 % | 50 % | 83 % |
| SOCIB | `robust_zscore` | 86 % | 29 % | 0 % | 4 % | 70 % |
| SOCIB | `seasonal_residual` | 96 % | 75 % | 17 % | 29 % | 65 % |
| SOCIB | `isolation_forest` | 33 % | 8 % | 33 % | 0 % | 89 % |
| SOCIB | `vote` | 96 % | 75 % | 42 % | 29 % | 74 % |
| EEA | `robust_zscore` | 88 % | 44 % | 3 % | 19 % | 76 % |
| EEA | `seasonal_residual` | 95 % | 69 % | 11 % | 33 % | 62 % |
| EEA | `isolation_forest` | 49 % | 25 % | 42 % | 11 % | 86 % |
| EEA | `vote` | 97 % | 72 % | 44 % | 36 % | 69 % |

The z-score sees what strays from its neighbours and is blind to what stays at a normal level: a sensor frozen at
18 °C is close to the median, and in a smooth model the values of 12 hours earlier look like a mild night. The forest
sees that a series that always moves has stopped (through the "equal values in a row" feature; a rolling spread is
not enough, because near the daily maximum or minimum there is hardly any spread anyway), but with its 5 % quota it
misses half the spikes or more. The seasonal residual sees the shift because it compares each hour with the same hour
on other days, and above all because it compares the change: with a wrong clock, the series cools when it should
warm. Mind its drifts: it nearly always sees them where they end, in the jump back, not while they grow.

**What changes with real stations.**

- **Precision drops.** The residual and the vote go from 81-83 % on the model to 62-74 % on the stations: real noise
  and short episodes, such as an NO₂ peak at rush hour, look more like a fault. The forest keeps it best (86-89 %),
  because it only flags its quota.
- **A wrong clock is the hardest fault away from the model.** The residual goes from 50 % to 29-33 %: a station's
  daily curve is less regular than a model's, so twelve shifted hours stand out less.
- **Station-wide frozen sensors are mostly seen by the forest** (24-42 %), which looks at every metric together. The
  vote reaches 42-44 % on all three sources.
- **On air quality, the z-score sees more drifts** (44 %) than on weather: pollutants have a weaker daily cycle, so a
  ramp leaves the normal range sooner.

The vote joins the two that fail on different things: it adds the forest's frozen sensors to what the residual sees
and, on the stations, wins back part of the precision the residual loses on its own. On Open-Meteo, before the
stations were measured, adding the z-score only lowered the precision (74 %) without catching more faults, and
requiring two votes raised the precision to 86 % at the cost of missing half of them. `contamination` moves the
forest's balance: at 0.10 it catches more spikes and frozen sensors with somewhat less precision.

## Corrections with support sources

The hourly stations (SOCIB and the EEA) have gaps: outages at the source, hours the network marks as invalid and
suspect values that fail a quality rule. `core/corrections/` **proposes** a value for those hours and stores it
separately, in `silver.corrections`, with the original value, the method, the support series, its bias and a
confidence from 0 to 1. `silver.observations` never changes: `gold.fct_observations_corrected` puts both values side
by side, and `value` is the corrected one where there is one and the original elsewhere.

- **What is corrected**: every hour without a valid value between two values of the station: missing, suspect or
  without a row. Values flagged by the anomaly detectors are left alone, because one in five is a real episode and
  correcting it would erase it.
- **Method 1, interpolation**: gaps of up to 3 hours are filled by interpolating in time between the station's own
  values. Confidence `exp(−hours / 6)`: 0.85 for one hour, 0.61 for three.
- **Method 2, support source**: for longer gaps, the best-correlated series of the same metric within 30 km, which
  can be another station of the same network or the Open-Meteo model point. It needs a week of hours in common and
  r ≥ 0.6. The support value is shifted by its bias, the median of "station minus support", calibrated **per hour of
  the day** with the previous 30 days. That way it captures the sea breeze, the altitude and the model's daily cycle.
  Confidence `r² · exp(−distance / 100 km) · exp(−hours / 7 days)`.
  - **PM10 and PM2.5 are tested instead of required to reach the r** (`support.backtest`). The CAMS model follows
    their days of dust, wind or rain but not their hour-by-hour noise, so its r stays between 0.2 and 0.6. When no
    support reaches 0.6, 24-hour gaps are cut from the station's own history and filled with each support and with a
    straight line. The support that errs least wins, and only if it errs less than the line over at least 7 gaps.
  - That support fills only gaps of 12 hours or more: over 6 hours, a straight line errs less than the model.
- **Method 3, weekly profile**: NO₂ and CO come from each street's traffic and almost never have a support with
  r ≥ 0.6. Their long gaps without a support take the station's own cycle: the median of each local hour on weekdays
  and on weekends over the previous 30 days, moved to the level of the values on each side of the gap (the
  difference from the profile is interpolated across the gap). The hour is the island's, with summer time, because
  traffic follows the clock. Confidence `r² · exp(−hours / 2 days)`, with the r of the station against its profile.
  Only for the metrics the benchmark backs (`profile.metrics`).
- The DAG's `correct_values` task runs after detection. Each run recomputes the last 14 days, and the task
  is idempotent. A correction disappears when the real value arrives, however late. Configuration in
  [config/corrections.yaml](config/corrections.yaml); by hand, `make correct DAYS=30`.

`make evaluate-corrections` measures the corrections against a known truth. It hides clean station values in gaps of
1, 3, 6 and 24 hours, corrects them and compares. Results over 14 real days, as the mean absolute error (MAE) and,
for the support source, the error it would have without its bias:

| Series | 1 h | 3 h | 24 h (support) | 24 h without bias |
|---|---|---|---|---|
| Temperature (SOCIB) | 0.26 °C | 0.41 °C | 1.35 °C | 2.19 °C |
| Pressure (SOCIB) | 0.11 hPa | 0.23 hPa | 0.20 hPa | 14.0 hPa |
| Humidity (SOCIB) | 1.8 % | 2.7 % | 7.6 % | 9.6 % |
| Ozone (EEA) | 3.6 µg/m³ | 6.0 µg/m³ | 7.4 µg/m³ | 13.2 µg/m³ |
| NO₂ (EEA) | 1.6 µg/m³ | 2.0 µg/m³ | 1.1 µg/m³ (only 140 of 456 h) | 2.3 µg/m³ |

- **Pressure** shows what the bias is for. Parc Bit's is about 14 hPa lower than that of the bay buoy, its most
  similar series (r = 1.00). It looks like pressure at the station's height, not reduced to sea level: about 115 m.
  Without the bias, the support would be 14 hPa off; with it, 0.2.
- **NO₂** is very local: it comes from each street's traffic and almost no station has a support with r ≥ 0.6. Only
  S'Albufera and Sa Pobla lean on each other. The weekly profile covers the rest: in 24-hour gaps it corrects 532 of
  the 720 hidden hours that used to stay without a value, with an error of 3.3 µg/m³ against 4.7 for a straight line
  between the two sides of the gap. A line skips the rush hours; the profile knows when they are. MAE of the hours
  the profile corrects, 14 days to 14 November 2026:

  | Series | 6 h, profile | 6 h, line | 24 h, profile | 24 h, line |
  |---|---|---|---|---|
  | NO₂ (EEA) | 3.3 µg/m³ | 4.3 µg/m³ | 3.3 µg/m³ | 4.7 µg/m³ |
  | CO (EEA) | 74 µg/m³ | 86 µg/m³ | 77 µg/m³ | 168 µg/m³ |

- **PM10, PM2.5, ozone and the weather variables** do not use the profile: the benchmark gives the same error as a
  straight line, or more, because the weather moves them, not the clock.
- **For PM10 and PM2.5, the CAMS model does help even when its r is below 0.6**. With the test on each station's
  history, over 28 days up to 22 November 2026 (6 hidden gaps per series and length):
  - PM10 corrects 765 of the 960 hidden hours in 24-hour gaps, instead of 279.
  - PM2.5, which had no support at all, corrects 208 of 240.
  - The mean absolute error is 8 % to 41 % below that of a straight line:

  | Series | Corrected hours, before | Corrected hours, now | MAE, support | MAE, line |
  |---|---|---|---|---|
  | PM10, 12 h gaps | 144 of 504 | 426 of 504 | 4.3 µg/m³ | 4.7 µg/m³ |
  | PM10, 24 h gaps | 279 of 960 | 765 of 960 | 3.8 µg/m³ | 6.4 µg/m³ |
  | PM2.5, 12 h gaps | 0 of 144 | 120 of 144 | 2.7 µg/m³ | 3.9 µg/m³ |
  | PM2.5, 24 h gaps | 0 of 240 | 208 of 240 | 3.9 µg/m³ | 5.6 µg/m³ |

  The confidence keeps the same formula, with `r²` below 0.36, so it is low: the value beats a straight line but
  does not match the station hour by hour. The hours left uncorrected belong to stations where no support passes
  the test.
  `make evaluate-corrections` now also shows the line for the support's hours (column `line`).
- **Wind gusts** are the one case where the bias does not help: 7.5 against 6.8 km/h in 6-hour gaps. A gust is a
  momentary maximum and keeps no stable difference with another station.

In Grafana, the Operación dashboard shows the corrections per day and method, a before-and-after chart of the chosen
series (variable *Serie corregida*) and the table of the latest corrections. That series' anomalies appear as bands
on the chart, as in the Weather and environment explorer, so it is clear what each part corrects. The API serves them
at `GET /v1/corrections`.

## Web front end

The island in figures, for people who want to see it rather than operate the platform: http://localhost:3002. A menu
on the left opens six dashboards and a series explorer. Each dashboard groups data that belongs together, like
Grafana's folders. It speaks Spanish, Catalan and English: the language is in the address (`/en/movilidad`) and
changes from the menu ([ADR 0024](docs/adr/0024-la-web-en-tres-idiomas.md)). The dashboards, by their Spanish names:

| Dashboard | What it shows |
|---|---|
| **Inicio** (Home) | Five key figures against what is normal for each month (reserves, rain, tourists, electricity and temperature) and the map of stations and model points |
| **Turismo y recursos** (Tourism and resources) | Tourists, airport and hotel occupancy; tourists against water reserves and electricity demand, and occupancy against spending, each series with its 12-month trend and its Pearson correlation (with and without the annual cycle) |
| **Clima y agua** (Climate and water) | Reserves against the month's mean, the 18 aquifers, accumulated rain of each hydrological year and the temperature anomaly |
| **Movilidad** (Mobility) | The island's population and service per 1,000 inhabitants; a map of the municipalities by density, service per inhabitant or 10-year growth; population since 1996; EMT and CTM scheduled service per day, a map of each stop's service and the busiest stops; a map of the bus, train and metro lines with their paths and departures; the BiciPalma stations on the map (with their card on click), the network hour by hour and the stations that run out most |
| **Tiempo y entorno** (Weather and environment) | Temperature by zone (AEMET's 33 stations interpolated over the island), AEMET warnings per zone (now and in the next 72 h), each source's temperature, air quality now (European index) with the table of stations, waves, episodes, earthquakes and model error |
| **Explorador** (Explorer) | Any series of the platform day by day (source, metric and entity): mean, minimum and maximum, completeness, suspect values and days with anomalies; the selection stays in the address so it can be shared |
| **Operación** (Operations) | The state of each source against its SLA, data governance (owner, licence and access), failing quality rules, anomalies per day and the latest corrections |

Each figure shows its deviation in green or red when it is good or bad news, with its evolution over the last months.
The maps have layers that can be hidden, and clicking a point shows what it is.

| Tourism and resources | Climate and water |
|---|---|
| [![Tourism and resources](docs/img/web/turismo-y-recursos.png)](docs/img/web/turismo-y-recursos.png) | [![Climate and water](docs/img/web/clima-y-agua.png)](docs/img/web/clima-y-agua.png) |
| **Mobility** | **Weather and environment** |
| [![Mobility](docs/img/web/movilidad.png)](docs/img/web/movilidad.png) | [![Weather and environment](docs/img/web/tiempo-y-entorno.png)](docs/img/web/tiempo-y-entorno.png) |
| **Explorer** | **Operations** |
| [![Explorer](docs/img/web/explorador.png)](docs/img/web/explorador.png) | [![Operations](docs/img/web/operacion.png)](docs/img/web/operacion.png) |
| **Dark mode** | **In English** |
| [![Home in dark mode](docs/img/web/inicio-oscuro.png)](docs/img/web/inicio-oscuro.png) | [![Home in English](docs/img/web/inicio-ingles.png)](docs/img/web/inicio-ingles.png) |

It is built with React, TypeScript and Vite, with ECharts for the charts and MapLibre with OpenStreetMap tiles for
the maps. The logo is the island's outline. It has light and dark modes, with a button in the menu that the browser
remembers, and on a phone the menu becomes a drawer.

**It only reads the REST API**, never the warehouse. The `web` image is nginx with the built site, and it proxies
`/api` to the API, so the browser talks to a single origin. Grafana stays for operating the platform: alerts,
quality, anomalies and corrections. Why a web front end of its own instead of reworking Grafana:
[ADR 0019](docs/adr/0019-frontal-web-sobre-la-api.md).

Its types come from the contract of the API, its OpenAPI document versioned in `api/openapi.json`
(`web/src/api.gen.ts`, generated with `make contracts`), and a test fails when either does not match what the API
serves. A field that changes in `api/schemas.py` thus shows up in the pull request's diff and in the web's `tsc`,
instead of in a broken page.

```bash
cd web && npm install && npm run dev   # http://localhost:5173, with /api pointing at the stack's API (localhost:8000)
npm test                               # figures, state of the sources and pages (Vitest, Testing Library)
```

## Grafana

Six dashboards in the *Mallorca Data Platform* folder (http://localhost:3000), linked to each other from the top bar.
Each one answers a question and reads its dbt marts (one exposure per dashboard):

| Dashboard | What it shows |
|---|---|
| **Inicio** (Home) | The last month of water reserves, rain of the hydrological year, temperature and tourists, and the map of every georeferenced source (air, waves, AEMET, SOCIB, earthquakes and bus service) |
| **Turismo y recursos** (Tourism and resources) | Tourists against water reserves and electricity demand; the anomalies against the same month, which remove seasonality; and a year-by-year evaluation (summer tourists against the fall of the reserves from March to September, with its correlation) |
| **Clima y agua** (Climate and water) | Reserves against the month's mean, monthly rain and the aquifers' response, a table per hydrological year, temperature anomaly, accumulated rain and the state of the 18 aquifers |
| **Movilidad** (Mobility) | EMT Palma and CTM scheduled service per day, a heat map per stop and the busiest stops; BiciPalma hour by hour |
| **Tiempo y entorno** (Weather and environment) | An explorer for any metric by source and entity, with its anomalies as annotations, air quality, waves, model error against the stations, weather episodes and earthquakes |
| **Operación** (Operations) | The health of each source and its SLA, detected anomalies, corrections (before and after), runs, quality rules and the completeness of each series |

| Home | Tourism and resources |
|---|---|
| [![Home](docs/img/grafana/inicio.png)](docs/img/grafana/inicio.png) | [![Tourism and resources](docs/img/grafana/turismo-y-recursos.png)](docs/img/grafana/turismo-y-recursos.png) |
| **Climate and water** | **Mobility** |
| [![Climate and water](docs/img/grafana/clima-y-agua.png)](docs/img/grafana/clima-y-agua.png) | [![Mobility](docs/img/grafana/movilidad.png)](docs/img/grafana/movilidad.png) |
| **Weather and environment** | **Operations** |
| [![Weather and environment](docs/img/grafana/tiempo-y-entorno.png)](docs/img/grafana/tiempo-y-entorno.png) | [![Operations](docs/img/grafana/operacion.png)](docs/img/grafana/operacion.png) |

The screenshots of the web and of Grafana are regenerated with `make screenshots` (Playwright in Docker against the
local stack).

The underlying question (does tourism strain the water?) needs care: tourism, heat, demand and reserves are all
seasonal at once, so comparing raw months only shows the calendar. The evaluation panels compare each month with the
mean of the same month and each summer with the other summers. With ten years of data (Pearson correlations, few
years, so only indicative):

- Rain from September to February explains March reserves well (r = 0.78 over 10 years).
- The summers with more tourists are the ones in which the aquifers fall most from March to September (r = 0.50 over
  9 years); the year's rain barely changes that fall (r = 0.20).
- Month by month, months with more tourists than usual have reserves below normal (r = −0.41), but over the decade
  tourism grows and reserves fall, and 2020 (no tourists and a rainy winter) weighs heavily: correlation, not
  causation.

### Alerts

Seven alert rules provisioned from `dashboards/provisioning/alerting/alerting.yml`. They are evaluated every 5 minutes
and each source (or rule) is a separate alert. All but one read only the operational tables (`ops.ingestion_runs`,
`quality.check_results`, `ops.dbt_runs`), so they fire even if dbt does not run. The SLA rule also reads the catalogue of sources
and `gold.source_health`:

| Alert | When it fires |
|---|---|
| **Ingesta fallida** (failed ingestion) | A source's last run ended as `failed` |
| **Fuente sin ejecución correcta** (no successful run) | An active source (with data from the last year) has had no successful run for more than 36 h. A history backfill does not count |
| **Fuente fuera de su SLA** (SLA breached) | An active source misses the SLA in its catalogue entry: its newest value is older than agreed, or it has fewer successful runs in 7 days than agreed ([data governance](docs/data-governance.md)) |
| **Regla de calidad en rojo** (quality rule turned red) | A rule passed in the previous check and fails in the latest. Rules that always fail (the gaps of a source with known outages) do not fire |
| **Build de dbt fallido** (failed dbt build) | The last complete build ended with a model or a test in error. One alert per node: whatever depends on it was not rebuilt |
| **Test de dbt en aviso** (dbt test warning) | A test with severity `warn` found rows in the last complete build, such as a source without its row in `dim_sources` |
| **Gold sin reconstruir** (gold not rebuilt) | Sources load, but there is no complete and correct build in the last 36 h (also when dbt dies before it ends) |

Firing alerts show in the *Alertas* panel of Operación. To receive them on **Telegram**, optionally:

1. Create a bot with [@BotFather](https://t.me/BotFather) and keep its token.
2. Send it any message and read your chat id at `https://api.telegram.org/bot<token>/getUpdates`
   (`message.chat.id`).
3. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` and restart Grafana (`docker compose up -d grafana`).

Grafana's entrypoint (`docker/grafana/entrypoint.sh`) provisions the contact point and the policy only when both
variables exist, and deletes them if they are removed. Without them everything works the same, for instance in the
end-to-end test. One message arrives per rule and source when an alert fires, another when it resolves, and it repeats
every 12 h while it is still firing.

The names of the sources come from dbt's `dim_sources` seed, which is also their governance record (owner, licence,
access and SLA). A Python test requires in CI that every connector has its row. In the
warehouse dbt only warns about a source without one, so it does not block the marts of the others.

## REST API

A read-only FastAPI API over the gold layer, in its own service (`api`, port 8000) and with its own small image: no
Airflow, Spark or Java. The OpenAPI documentation is at http://localhost:8000/docs (Swagger) and `/redoc`.

| Endpoint | What it returns |
|---|---|
| `GET /v1/health` | The state of the API and of its warehouse connection (503 if it is down) |
| `GET /v1/sources`, `/v1/sources/{source}` | Each source with its last run, share of failures in 7 days, age of its newest value, its governance record (owner, licence, access, personal data) and its SLA with whether it is met |
| `GET /v1/locations` | Each station, model point and stop with its coordinates, source and kind (the web map) |
| `GET /v1/mobility/daily`, `/v1/mobility/stops`, `/v1/mobility/routes` | EMT and CTM scheduled service per day, each stop's service on the latest day, and each line with its path (GeoJSON) and departures |
| `GET /v1/mobility/bike-stations`, `/v1/mobility/bikes/hourly` | Each BiciPalma station on the latest day (bikes, occupancy, hours empty or full) and the whole network hour by hour |
| `GET /v1/weather/daily`, `/v1/weather/stations`, `/v1/weather/episodes`, `/v1/weather/model-bias` | Daily weather of each source, rain, wind or sea episodes, and model error against each station; `stations`: every station on the latest published day |
| `GET /v1/air-quality/latest`, `/v1/sea/hourly`, `/v1/earthquakes` | The latest hour of air quality with its European index, hourly waves and earthquakes |
| `GET /v1/sea/model-bias` | The wave model's error against each SOCIB buoy: bias, mean error, RMSE and correlation of the hourly significant height |
| `GET /v1/sea/temperature/model-bias` | The error of Open-Meteo Marine's sea temperature against the satellite (NOAA OISST) at each coastal point: bias, mean error, RMSE and correlation of the daily values |
| `GET /v1/electricity/daily` | The Balearic electric system per day (Red Eléctrica): demand, generation by technology, renewable share, CO₂ and the import through the link with the mainland (a year by default) |
| `GET /v1/warnings`, `/v1/warnings/zones` | AEMET warnings in force or announced (by default, from now to 3 days ahead) and the warning zones with their polygons |
| `GET /v1/population`, `/v1/municipalities` | The population of each municipality per year (filterable with `from` and `to`) and the 53 municipalities with their area and boundary |
| `GET /v1/quality/rules`, `/v1/anomalies/daily` | The latest check of each quality rule and anomalies per day and detector |
| `GET /v1/anomalies/benchmark` | The latest benchmark of each source: the injected faults each detector catches, and its precision |
| `GET /v1/series`, `/v1/series/daily` | A source's daily series (entity with its name, metric, unit and days covered) and one series day by day: minimum, mean, maximum, completeness, suspect values and anomalies (one year by default) |
| `GET /v1/observations` | A source's values filtered by metric, entity and time range (the last 7 days by default), paginated |
| `GET /v1/observations/export` | The same values as a file, unpaginated: CSV (`format=csv`, streamed) or Parquet (`format=parquet`, zstd, `ts` in UTC); up to 366 days and a million values |
| `GET /v1/anomalies` | Values flagged by the detectors, filtered by source, detector and range, paginated |
| `GET /v1/corrections` | Values proposed for the stations' hours without a valid value, with the original, the method, the support, the bias and the confidence; filtered by source, station, method and range, paginated |
| `GET /v1/water/reserves`, `/v1/water/aquifers` | Monthly reserves with their anomaly and the 18 aquifers in the latest month |
| `GET /v1/climate/monthly`, `/v1/tourism/monthly`, `/v1/resources/monthly` | The dashboards' monthly marts, filterable with `from` and `to` |

```bash
curl "http://localhost:8000/v1/observations?source=aemet&metric=temperature_2m_max&entity=B278&limit=2"
```

```bash
curl -OJ "http://localhost:8000/v1/observations/export?source=socib&start=2026-01-01T00:00:00Z&format=parquet"
```

Decisions:

- **Only contracted marts**: the API reads dbt tables with `contract: {enforced: true}`, so their columns and types
  cannot change without the build failing. In CI, the integration tests run every query against the freshly built
  marts.
- **Its own read-only role** (`api_reader`, `docker/postgres/init/02-api-reader.sh`): `SELECT` on gold and silver,
  read-only transactions and a 15 s limit per query. On an existing volume: `make api-role`.
- **Pagination** with `limit` (at most 1000) and `offset`: the response carries `next_offset`, computed by asking for
  one extra row. **Errors** with a single shape: `{"error": {"code": "not_found", "message": "..."}}`.
- **A cache for the daily marts and a limit per client** ([ADR 0023](docs/adr/0023-cache-y-limite-en-el-proceso-de-la-api.md)):
  the answers for reserves, climate, tourism, resources, population and municipalities are kept in memory for an
  hour (`X-Cache: HIT`), with an `ETag` that returns 304 without a body. Each client gets 300 requests a minute
  (`RateLimit-*` headers; 429 with `Retry-After` beyond that). Both live in each worker, without Redis:
  `API_CACHE_SECONDS` and `API_RATE_LIMIT_PER_MINUTE` (0 turns them off).
- **Exports in batches**: the CSV comes from a Postgres server-side cursor, 10,000 rows at a time, while the response
  is written; the Parquet is written in row groups of 50,000. Memory does not grow with the size of the file. The
  web's explorer links both for the chosen series and period.
- **A replaceable data access layer** (`api/repository.py` over a `Database` protocol): the unit tests use a fake
  database and do not need Postgres. `make api-test`.

## AWS with Terraform

`infra/terraform` describes the same platform on AWS:
- S3 for bronze and silver;
- Glue Data Catalog and Athena to query silver with serverless SQL;
- two least-privilege IAM roles;
- a budget of 2 USD a month.

It is not deployed. CI validates it and tests it with `terraform test` against a mocked AWS provider, with no account
or cost (`make tf-check` locally). The local-versus-AWS diagram, the costs and what would be missing to run end to end
on AWS are in [infra/terraform/README.md](infra/terraform/README.md).

## Databricks

`databricks/` is the same platform in a Databricks Free Edition workspace: a Lakeflow Job, described as a bundle,
that runs on serverless compute and keeps every layer in Unity Catalog. The local stack does not change.

- **Extraction:** Open-Meteo and the EEA, with the same connectors as Airflow, to a Volume with MinIO's keys.
- **Bronze:** Auto Loader.
- **Silver:** the `normalize()` and the quality rules of the core, and a `MERGE` on the key.
- **Gold:** four daily tables in Databricks SQL, among them the bias of the CAMS model against the stations.
- **Permissions:** one schema per layer, and read access only to gold for `account users`.

```bash
cd databricks
databricks bundle deploy -p mallorca
databricks bundle run mallorca_pipeline -p mallorca
```

A run takes about 2 minutes. With the 3-day window it loads 6,912 rows into silver, and running it again inserts or
updates none. How to install the CLI, the comparison with the local stack and the results are in
[databricks/README.md](databricks/README.md). The decision is in
[ADR 0025](docs/adr/0025-variante-en-databricks-free-edition.md).

## Layout

```
├── core/                 # core: contract, registry, bronze, Spark, quality, warehouse, pipeline, CLI,
│                         # anomalies (core/anomaly) and corrections (core/corrections)
├── connectors/<source>/  # connector.yaml + extractor.py + tests/fixtures
├── config/               # regions (bbox and points), anomaly.yaml and corrections.yaml
├── dags/                 # Airflow DAGs: the daily one (mallorca_pipeline) and the live poller (live_poll)
├── dbt/                  # staging → intermediate → marts, tests and seeds (see dbt/README.md)
├── dashboards/           # Grafana provisioning and dashboards
├── api/                  # read-only REST API (FastAPI) and its tests
├── web/                  # web front end (React + Vite) that reads the API
├── docker/               # Dockerfiles for Airflow+Spark+dbt, the API and the web, Postgres init
├── infra/terraform/      # AWS: S3, IAM, Glue Catalog, Athena and budget, with tests against a mocked AWS
├── databricks/           # Databricks Free Edition: Lakeflow Job bundle, tasks and the mdp_databricks package
├── scripts/e2e.sh        # end-to-end test (CI)
└── docs/
```

## CI/CD

| Workflow | When | What it does |
|---|---|---|
| `ci.yml` | push to `main`/`develop`, PRs | ruff · pytest with PySpark (coverage of `core/` ≥ 80 %, branches included) · Terraform (`fmt`, `validate`, tflint and `terraform test` against a mocked AWS) · sqlfluff · dbt build on an empty Postgres and on a sample of the real warehouse, with the incremental models built in two batches (slim CI on PRs) · image build + DAG integrity test. Downloads are cached and retried, so a GitHub outage of a few minutes does not fail the run |
| `dbt-docs.yml` | push to `develop` | `dbt docs` on [GitHub Pages](https://alexandrecoll.github.io/MallorcaDataPlatform/), the [coverage report](https://alexandrecoll.github.io/MallorcaDataPlatform/coverage/) of that commit's CI with the README badge, and the `develop` manifest for slim CI |
| `e2e.yml` | PR to `main`, weekly | `docker compose up`, the DAG twice against the real APIs, checks bronze/silver/gold and idempotency |
| `release.yml` | tag `vX.Y.Z` (or by hand with an existing tag) | A release with notes from the CHANGELOG + the Airflow and REST API images on GHCR (`airflow:X.Y.Z` and `api:X.Y.Z`, also `X.Y`) |
| `pr-title.yml` | PRs | gitmoji + Conventional Commits in the title (`✨ feat(connector): ...`) |

Branches and releases: [docs/git-workflow.md](docs/git-workflow.md) · Architecture and decisions:
[docs/architecture.md](docs/architecture.md) · Full plan: [ROADMAP.md](ROADMAP.md) (all in Spanish)

## Licence

The code, MIT. The data belongs to its owners and is used under their licences: each source's licence is in
[docs/data-governance.md](docs/data-governance.md).
