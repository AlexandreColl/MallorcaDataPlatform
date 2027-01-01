# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y
[Semantic Versioning](https://semver.org/lang/es/).

## [Unreleased]

## [0.22.2] - 2027-01-01

### Changed

- Dependencies: FastAPI 0.170.9 in the API, which now also answers `HEAD` on its `GET` endpoints (it was a 405);
  Inter 6.0.2 in the web; the AWS SDK 2.61.10 of Spark in the Airflow image; Silo `RELEASE.2026-12-26T00-00-00Z`, which
  opens the data of the previous version as it is; scikit-learn 1.10.0 (only in the CI: the Airflow image keeps the
  1.9.1 of its constraints), boto3 1.45.11, httpx2 2.18.4 and the PyYAML type stubs in development; oasdiff 1.47.0 and
  the AWS ruleset 0.50.0 of tflint in the checks.

## [0.22.1] - 2026-12-28

### Changed

- Security updates of the images and jars: Postgres 18.7 (16.16 in Marquez), Grafana 13.4.1 (13.0 loses its support on
  9 January 2027), the Postgres JDBC driver 42.7.15 and Airflow 3.4.1. Grafana comes from `grafana/grafana`, the same
  open source edition: `grafana/grafana-oss` stopped publishing at 13.0.2. No manual data migration: Postgres keeps its
  data files, `airflow-init` migrates Airflow's database and Grafana migrates its own when it starts.
- Dependencies: FastAPI 0.168.5, uvicorn 0.58.0, psycopg 3.3.11, psycopg-pool 3.3.4 and pyarrow 27.0.0 in the API
  image; pypdf 7.4.2, dbt-core 1.12.8, openlineage-dbt 1.56.0 and dbt_utils 1.4.2 in the Airflow image; pandas 3.1.2,
  boto3 1.45.8, PyYAML 6.0.5, httpx2 2.18.2, ruff 0.17.8, mypy 2.5.0, sqlfluff 4.6.1 and their type stubs in
  development; TypeScript 7.1.2, Vite 8.4.6, MapLibre 6.23.1, the React plugin 6.4.0 and Inter 5.3.2 in the web;
  Terraform 1.17.3, tflint 0.66.0, oasdiff 1.46.0 and the AWS provider 6.75.0 (`~> 6.75.0`) in `infra/terraform` and
  its checks.
- Dependabot also watches the images of `docker-compose.yml` (Postgres without its majors, Grafana and Marquez), and
  `tests/test_pins.py` keeps the Postgres of the CI equal to the one of the stack. Silo is still updated by hand:
  Dependabot does not read its tags.
- Spark 4.3.0 with Delta Lake 4.5.0, the first Delta with a build for it. The silver table keeps its format, so going
  back to Spark 4.2 is possible. Delta now creates each commit with an S3 conditional write, which Silo supports; the
  advisory lock stays. The Airflow image has to be rebuilt (`make build`).

### Fixed

- `eea_air_quality` looked for every day before the current year in the verified files, which do not have a year until
  the autumn of the next one: from 1 January, 31 December and any other pending day of the old year could not be loaded,
  and a window across New Year counted them as loaded with no data. The years that are not verified yet now come from
  the up-to-date files. If those files do not have them either, a window of only those days is still `unavailable`.
- A correction stayed for ever when the real value arrived more than 14 days late: `gold.fct_observations_corrected`
  and `GET /v1/corrections` kept showing the estimate instead of the measured value. `correct_values` now also drops
  the older corrections whose hour has a valid value, so the first run after updating removes the ones left behind.

### Security

- The local object storage runs `pgsty/silo` (16 December 2026) instead of `pgsty/minio` (4 August): the project was
  renamed on 6 August and its security fixes only reach the new image. It is the same MinIO fork, with the same data
  format, `MINIO_*` variables and `mc` client. Back up the `minio-data` volume before updating: the history of
  BiciPalma exists only there (ADR 0026).
- The AWS SDK of Spark is 2.61.7 instead of 2.35.4, the one Hadoop 3.5.0 is built with: the Netty bundled in the old
  one (4.1.126) has known vulnerabilities.

## [0.22.0] - 2026-12-22

### Added

- `ops.dbt_runs`: every `dbt build` records its outcome when it ends (`on-run-end` hook, macro `record_dbt_run`): a
  complete build or a selection, the nodes that passed, warned, failed and were skipped, and the messages of the ones
  that failed or warned.
- Grafana alerts on dbt: *Build de dbt fallido* and *Test de dbt en aviso* (one per node of the last complete build) and
  *Gold sin reconstruir* (no complete and correct build in 36 h while sources load). `tests/test_alerting.py` runs the
  SQL of every alert rule against Postgres in CI.
- `GET /v1/electricity/daily` (demand, generation by technology, renewable share, CO₂ and net import per day) and
  `GET /v1/sea/temperature/model-bias` (Open-Meteo Marine against the satellite at each coastal point) serve
  `fct_electricity_daily` and `agg_sst_model_bias_by_point`, two marts nothing read. Both are in the `rest_api`
  exposure and the web's types.
- Spec-driven development: a feature starts in `specs/NNN-name/` (`spec.md`, `plan.md`, `tasks.md`, from
  `specs/_template/`), and `tests/test_specs.py` requires a test citing each acceptance criterion of a finished spec
  (`@pytest.mark.spec("NNN/C1")` or `meta: {spec: ...}` in dbt). `docs/constitution.md` gathers the principles every
  plan is checked against, each with the ADR behind it and what enforces it, and `AGENTS.md` tells any coding agent
  how to work here.
- The contract of the API is versioned in `api/openapi.json`: a test fails when it is not what the API serves, the
  web's types are generated from it, and the CI job *API contract (breaking changes)* fails a pull request with a
  breaking change its title does not declare with `!` (oasdiff 1.42.0, the binary checked against its checksum). The
  PR title check accepts the `!`.
- `connectors/connector.schema.json`: the JSON Schema of `connector.yaml`, generated from `ConnectorConfig` and
  `MetricSpec`. Every `connector.yaml` names it on its first line, so editors validate and complete it, and a test
  validates the 21 connectors against it. `make contracts` writes the three generated contracts (it replaces
  `make web-types`).
- `make dbt-sample` records a small sample of the local warehouse into `dbt/sample/`, one gzipped CSV per table that
  dbt reads (0.7 MB, the rows chosen in `dbt/sample/selection.yml`), so CI can build and test dbt on real data
  (spec 001). Recording the same rows gives the same bytes. `tests/test_dbt_sample.py` keeps the sample under 5 MB,
  in step with `core/sql/warehouse.sql` and its selection, and limited to catalogue sources without personal data.
- CI job `dbt build (sample)`: loads that sample into an empty warehouse, runs `dbt build` on it (the slim CI
  selection in pull requests) and fails when a mart it built has no rows, unless its YAML says why it may be empty
  (`meta: {may_be_empty: "<reason>"}`). The data tests of dbt now see real rows in every pull request, not only in
  production. It runs alongside `dbt build (empty warehouse)`, within 10 minutes (spec 001).
- The same job builds the sample again in two batches, in a database of its own: the second one brings rows that
  arrive late, a corrected value, a value that becomes missing and a moved stop. `fct_observations`,
  `agg_daily_metrics` and `fct_bike_stations_hourly` must end as a build from scratch, and `snap_locations` with one
  current version per location, which a new test of the snapshot checks (spec 001).
- dbt unit tests of the sea temperature (a day takes NOAA's final value over the preliminary one), of the clock
  changes (the local day of 29 March has 23 hours and that of 25 October 25, and the daily weather averages all of
  them) and of the marine heatwaves (3 days below the threshold already split two heatwaves) (spec 001).
- dbt unit tests of the SLA of the sources (a newest value 25 hours old breaches an SLA of 24, and a warning for
  tomorrow is not a fresh value), of the monthly anomalies (against the same month of the other years, never the
  month before), of the corrections (a corrected hour keeps its original value) and of the daily completeness (a
  suspect value counts as a value but not for the minimum, the mean or the maximum) (spec 001).
- A development environment in the containers of the platform: the database `warehouse_dev` and the buckets
  `bronze-dev` and `silver-dev`, named in `config/dev.env` (spec 002). `make dev-db` creates or empties the database
  and loads the dbt sample (only a database whose name ends in `_dev`), `make dev-dbt [SELECT=...]` builds dbt in it,
  and `make dev-run CONNECTORS=x DAYS=n` runs connectors with their real APIs without touching the platform's data.
  The CI job `dbt build (sample)` is now one of these environments.
- `MDP_DEPLOY_BRANCH` in `.env`: the branch the platform runs. While its checkout is on another one, the daily DAG
  fails in its first task, `check_checkout`, without running anything else, and so do `make run-local`, `backfill`,
  `detect`, `correct`, `evaluate`, `silver-maintain`, `dbt` and `dbt-full-refresh` (`make check-checkout`). The error
  says which branch it is on. Empty, the default, checks nothing, and the live poller never checks (spec 002).
- `docs/git-workflow.md` says where each branch runs: the stack's checkout stays on `develop`, and a branch is worked on
  in another clone and tested in the development environment. `AGENTS.md`, `CONTRIBUTING.md`, the connector guide and
  the READMEs point to it, and no longer send a branch to `make e2e` or `make run`, which run the platform (spec 002).

### Changed

- dbt has two targets: `prod` builds in the platform's warehouse (`WAREHOUSE_DB`) and `dev`, the default, in a
  development database apart (`WAREHOUSE_DEV_DB`, `warehouse_dev`), so a `dbt build` from a branch no longer rewrites
  the platform's gold. The DAG, `make dbt` and `make dbt-full-refresh` build with `prod` (spec 002). **Upgrading**: a
  dbt command run by hand against the platform needs `--target prod`.
- `scripts/github-setup.sh` requires two more checks to merge into `develop` and `main`: `dbt build (sample)` and
  `API contract (breaking changes)` (spec 001). It keeps `main` as the default branch, as it is on GitHub: it used to
  set `develop`, so running it again would have changed the branch visitors see.
- dbt: every mart has an enforced contract, with the type and a description of every column, and its grain as a
  primary key (or, in `fct_observations` and `agg_daily_metrics`, the unique index of their `unique_key`). The tests
  that repeated a constraint are gone. `_marts.yml` is split into one `_<domain>.yml` per domain folder, with the
  unit tests next to their model, and `tests/test_data_model_docs.py` requires all of it.
- dbt layers only read downwards (`tests/test_dbt_layers.py`): `dim_locations` publishes `int_locations`, which the
  station and buoy pairings read; `int_weather_extremes__daily` reads the daily weather and the sea state from
  intermediate and staging; `fct_pollen_dust_daily` and `int_dust__daily` share `int_pollen_dust__daily`. An
  intermediate model that reads a table is a table: Postgres drops the views on a table dbt rebuilds.
- dbt: `dbt_expectations` is dropped and every check has one style (ranges with `value_between`, column pairs with
  `dbt_utils.expression_is_true`). The hydrological year, the latest municipal register up to a year and the name of
  a bathing water class are macros, and 92 `round()` calls before a `numeric(p, s)` cast, which already rounds, are
  gone. **Upgrading**: rebuild the Airflow image (`docker compose build airflow-scheduler`, then recreate its three
  services) before the next build. The image bakes the dbt packages in, and dbt refuses to start with others.

- A task that fails on our side turns the DAG run red (task `watcher`, `one_failed`): the run used to end green after a
  failed ingestion, detection or correction, because `dbt_build` succeeded after it. A source that is down still does
  not count. The E2E names the failed tasks and connectors.
- The versions of ruff, pytest and httpx2 are written once, in `requirements/dev.txt`: CI and the dev image read them
  from there (ruff had three versions in four files), and `tests/test_pins.py` checks the one pre-commit has to repeat.
- E2E: `SKIP_CONNECTORS` leaves out the connectors whose source refuses the machine. The workflow skips `noaa_oisst`:
  NOAA's ERDDAP does not answer the GitHub runners, so it never loaded there, and its HTTP 403 turned the E2E of
  v0.21.0 red.

### Removed

- `OPENAQ_API_KEY` and `AQICN_TOKEN` from the environment (both sources were rejected, ADR 0012) and
  `web/tsconfig.tsbuildinfo`, a build file, from the repository.

### Fixed

- `fct_bike_stations_hourly` kept the old value of a BiciPalma hour when a value of that hour went missing in silver:
  its incremental build only looked for changes among the rows with a value, so it never recomputed that hour, while a
  build from scratch left the value out. Found by the two-batch test of spec 001.
- A misspelt key in a `connector.yaml` (`lag_day: 3`) was ignored and its default used. Loading the connector now
  fails and names the right key.
- dbt analyses every table and incremental model as soon as it builds it (a post-hook of every model, macro
  `analyze_if_table`). A model that read a table rebuilt a second earlier was planned without its statistics:
  `fct_model_bias_daily` took 5 minutes, and on 2026-12-07 over an hour, on a select that takes 3 seconds with them.
- A source in silver without its row in `dim_sources` (a connector still in development) failed two dbt tests and skipped up
  to 43 nodes, among them the weather marts and `source_health`. Both tests now warn, and a Python test requires every
  connector to be in the catalogue.
- Docs: the English README had no Databricks section, and the dbt README described the old selection of the slim CI and
  a diagram without the `labour` domain.
- Rain of the model against AEMET: AEMET's daily rain runs from 07:00 to 07:00 UTC, but the model was summed over the
  local day. `fct_model_bias_daily` now sums it over the same hours against AEMET stations (SOCIB keeps the local
  day). Over 42,217 station days the correlation of the daily rain rises from 0.53 to 0.65, the agreement on rainy
  days from 87 % to 90 % and the mean absolute error falls from 1.46 to 1.17 mm.
- `dim_locations` takes the coordinates of the newest value that has them instead of their mean. The mean would have
  moved a relocated station a little every day, and its float noise had already opened false versions of three CTM
  stops in `snap_locations`.
- Anomalies were never scored on values that arrive more than 14 days late (NOAA's final product, Ibestat's index) or on
  older recovered gaps: each source is now also scored over the days it loaded in the run. A retried ingestion records
  the window it loads, not that of its first attempt.
- `source_health` counted values stamped in the future: `aemet_warnings`, with warnings for the next days, had a
  negative data age that met any SLA. The age is now that of the newest value up to now.
- The European Air Quality Index used the bands of 2017. It uses those the EEA revised in 2024 (ETC HE Report
  2024/17), on hourly values for every pollutant and with SO₂, which `air_quality_hourly`, the API and the web now
  carry. The bands are in `dbt_project.yml` (`eaqi_bands`).
- The number of sources was out of date in several places: the architecture image's text in both READMEs said 19,
  the home description of the web said twenty (in Spanish, Catalan and English) and the data model nineteen. There
  are twenty-one, as in the catalogue and the diagram. The measured volume in `docs/architecture.md` (12 sources,
  9 M rows) is now dated instead of called today's.
- Seven column descriptions written on one line (`{name: x, description: a, b}`) were cut at a comma or a colon,
  and dbt took the rest as an unknown key: three `hydrological_year`, `wet_days`, `hot_days`,
  `unemployed_per_1000_inhabitants` and `baseline_flags`. A test now rejects any column key dbt does not know.
- `int_dust__daily` counted the points over the dust threshold on their rounded daily mean, so a point at 24.96 µg/m³
  was over it there and not in `fct_pollen_dust_daily`. Both now compare the unrounded mean. On the live data no dust
  day changes; the mean of 3 of the 24 episodes falls by 0.1 µg/m³, and the other 32 marts whose SQL changed return
  the same rows as before.
- The CI job *Unit tests (PySpark)* failed twice in a row because Maven Central answered 429 to the download of the
  Delta Lake jars, six times each. The jars are now cached and only downloaded when `docker/airflow/Dockerfile`
  changes, and a test keeps them the same as the image's.
- BiciPalma failed the daily run after the computer had been off for whole days, and would have kept failing: a window
  without a single snapshot raised `NoObservationsError`, one of our failures, and the next runs began their recovery
  on those days. On 2026-12-21, after the stack had been off since the 8th, both runs went red on 14 to 20 December.
  A window the live poller kept nothing for is now an outage (`NoSnapshotsError`): the run is `unavailable` and the
  task skipped. The recovery goes on past those days, which no run could ever load.

## [0.21.0] - 2026-11-30

### Added

- Connector `nayade`: the samples of the 87 bathing waters of Mallorca (113 sampling points) in Náyade, the
  national bathing water system of the Spanish Ministry of Health: E. coli and intestinal enterococci (cfu/100 ml),
  the advice given with each sample and the bathing restrictions, for the four seasons Náyade shows (since April
  2023). Náyade has no API: the connector reads its form pages (latin1 HTML, no session needed) with the standard
  library's HTML parser and converts the UTM coordinates of the points to degrees. An event source: no gaps rule for
  the months without samples. History loaded (12,295 values). In the catalogue in three languages, with the
  Ministry's reuse terms.
- `nayade`: dataset `classification`, the official class of each sampling point per season from the Ministry's
  yearly reports that Náyade lists (PDF with pypdf, 2012-2024; the EEA's services were down). Only the Mallorca
  section of each report is read, and names of other islands that start like ours are skipped; points match
  Náyade's by name, and the 14 that left Náyade (Palma Nova and Peguera until 2020...) keep entities of their own.
  1,474 classes loaded. dbt: `fct_bathing_water_official_classes`, the official class next to the computed one in
  `fct_bathing_water_seasons` (`matches_official`) and the official counts in `fct_bathing_water_island_yearly`.
  API, web (official line in each beach's card and the official share of excellent points since 2012) and Grafana
  (panel 17).
- dbt: `fct_bathing_water_seasons` (per bathing water and season: samples, worst results, restrictions and the class
  of Directive 2006/7/EC computed on four seasons, with a unit test) and `fct_bathing_water_island_yearly` (classes
  and share of excellent waters per season). API: `GET /v1/water/bathing` and `/v1/water/bathing/island`. Web: a
  map of the beaches by class with each beach's card and the classes per season on Climate and water. Grafana:
  panels 15 and 16 of Climate and water.
- Connector `sepe_unemployment`: the registered unemployment of SEPE (Paro registrado por municipios) in the 53
  municipalities of Mallorca, monthly since January 2006: the total, six bands of sex and age and five sectors.
  One ~10 MB CSV per year with the whole of Spain; bronze keeps only the Balearic lines of the window's months and
  the SHA-256 of the file. Municipality codes have 4 digits until 2018. History loaded (159,000 values). In the
  catalogue in three languages, with SEPE's reuse terms (datos.gob.es general conditions, attribution required),
  and a new `labour` domain.
- Core: `suppressed_below` per metric in `connector.yaml`, for sources that publish small counts only as a mark
  (SEPE's `<5` since 2022). Those values are stored as null, never as the threshold; the `not_null` rule does not
  count them and the gaps rule counts a month with a row as published, so the 6,780 suppressed cells raise no
  false alarms, while a month missing from the file is still a gap.
- `sepe_unemployment`: the months the yearly CSV leaves out (May-December 2013 and December 2020) come from SEPE's
  monthly statistics, the Balearic PDF of each month (the province's XLS there is a damaged OLE file). Every line
  is checked (the bands and the sectors add up to the total) and the 2013 months match the semester XLS of the
  open data in all 5,088 cells of Mallorca. The history now has its 250 months, 2006-01 to 2026-10.
- dbt: `fct_unemployment_monthly` (per municipality: subtotals, unemployment per 1,000 inhabitants of the
  register, year-on-year change and anomaly against the same month, `is_suppressed`),
  `fct_unemployment_island_monthly` (Mallorca, with the suppressed municipalities counted apart),
  `agg_unemployment_seasonality` (winter over summer unemployment per year, island and municipalities, with a unit
  test) and the unemployment columns of `fct_resources_monthly`. API: `GET /v1/unemployment/monthly`,
  `/v1/unemployment/municipalities` and `/v1/unemployment/seasonality`, and the new columns of
  `GET /v1/resources/monthly`. Web: unemployment against tourists, airport and cruise passengers (Pearson with and
  without the yearly cycle) and two panels on Tourism and resources; an unemployment-per-inhabitant layer, a line
  in the municipality card and a table column on the Mobility map. Grafana: panels 14 and 15 of Tourism and
  resources.
- Open-Meteo: olive and grass pollen, Saharan dust and the UV index from the same CAMS air quality API, with their
  canonical units (`grains/m3`, `ug/m3`, `uvi`) and physical ranges. Each starts on the first day the API serves it
  (`options.available_since`: dust 2018-01-01, pollen 2020-10-07, UV 2022-08-04), so older windows neither ask for
  it nor store empty hours as missing values. Birch, alder, mugwort and ragweed pollen are left out (trees and weeds
  that are rare on the island; CAMS only brings plumes from elsewhere). The anomaly detectors skip the four metrics:
  they are zero most of the time and their peaks are the events themselves (on Palma in 2025 the vote would flag
  13 % of the UV hours and 4 % of the dust and grass pollen ones). History loaded since 2018. In the catalogue in
  three languages.
- dbt: `fct_pollen_dust_daily` (pollen, dust and UV per model point and day, with the pollen level of the daily mean
  from the thresholds of the Red Española de Aerobiología), `int_dust__daily`, `fct_dust_episodes` (Saharan dust
  episodes, days whose island mean reaches 25 µg/m³, half the EU daily PM10 limit, with gaps and islands, and the
  PM10 of the EEA stations during each one against the calm days around it) and `agg_dust_pm10_by_station` (station
  PM10 and CAMS bias on dust days and the rest, for the PM10 corrections that fill gaps with CAMS), with unit tests
  of the pollen level and of the episode baseline. API: `GET /v1/air-quality/pollen-dust`, `/dust-episodes` and
  `/dust-pm10`. Web: the pollen season, the Saharan dust of the last year, the dust episodes and the dust at each
  station on Weather and environment. Grafana: pollen, dust against station PM10 and an episodes table on the
  Weather and environment dashboard.
- Dataestur: the cruise passengers of the Balearic port authority (`cruises` dataset, Puertos del Estado's port
  traffic `PUERTOS_DL`): monthly cruise passengers, cruise calls and all port passengers since January 2005, the
  five ports together (Palma is about two thirds). The APB's own per-port statistics are only PNG images, and its
  figures match these. A dataset's `first_month` keeps backfills from asking a table for months it never had
  (FRONTUR and EGATUR answer HTTP 500 before 2016). In the catalogue in three languages.
- dbt: cruise passengers, calls, passengers per call and the year-on-year change in `fct_tourism_monthly`, and the
  cruise anomaly against the same month in `fct_resources_monthly`. API: the new columns in `GET /v1/tourism/monthly`
  and `GET /v1/resources/monthly`. Web: a cruise passengers KPI and a *Cruise passengers and the airport* panel on
  Tourism and resources. Grafana: the same panel and the cruise anomaly on the Tourism and resources dashboard.

- Connector `noaa_oisst`: the satellite sea surface temperature of NOAA OISST v2.1 (0.25°, daily since 1981-09-01)
  at the OISST sea cells nearest to the 8 coastal points of Open-Meteo Marine, read from NOAA CoastWatch's ERDDAP
  without a key: one 3 × 5 cell box per window, the final product up to its last day (about 16 days late) and the
  preliminary one after it (one day late), as two metrics so gold keeps the final value when it arrives. The ~1,200
  days missing from ERDDAP's time axis (most of 1992-1998) come from NOAA PSL's copy over OPeNDAP. Public domain;
  in the catalogue in three languages with its governance fields (SLA 4 days: the newest day is yesterday's preliminary analysis).
- dbt: `dim_sea_temperature_climatology` (1991-2020 mean and 90th percentile per point and day of the year, 11-day
  window and 31-day smoothing), `fct_sea_temperature_daily` (anomaly and marine heatwave days, Hobday et al. 2016,
  with gaps and islands), `fct_marine_heatwaves` (one row per heatwave, with its Hobday 2018 category),
  `fct_sea_temperature_monthly`, and the satellite against the Open-Meteo Marine model
  (`fct_sst_model_comparison_daily`, `agg_sst_model_bias_by_point`), with a unit test of the heatwave rule.
- API: `GET /v1/sea/temperature/daily`, `GET /v1/sea/temperature/monthly` (cached) and `GET /v1/sea/heatwaves`.
- Web: a *Sea against normal* panel on Climate and water, next to the air temperature anomaly. Grafana: the sea
  anomaly with the heatwave days and a table of marine heatwaves on the Climate and water dashboard.
- `make backfill` takes `CHUNK_DAYS` (days per run, default 365).

- Connector `ine_tourist_housing`: the tourist dwellings, beds and beds per dwelling of the 53 municipalities of
  Mallorca, from INE's experimental statistic of the listings on the main holiday rental platforms (Tempus table
  39363, since August 2020), without a key. The national table is filtered to Mallorca with one `tv` per
  municipality (300 KB instead of 44 MB). The INE counts twice a year on reference months that have moved, so the
  dataset is `frequency: event` (no gaps rule). In the catalogue in three languages, in dbt
  (`stg_ine_tourist_housing__observations`, freshness at a 400-day SLA, and `fct_tourist_dwellings` with the change
  since the previous count and the dwellings per 1,000 inhabitants of the register), in the API
  (`GET /v1/tourism/dwellings`, cached), in the E2E and in the architecture diagram.
- Web: a *Tourist dwellings* layer in the municipality map of Mobility and a column in its table of municipalities.
- Connector `bicipalma`: free bikes, e-bikes and docks of the 106 BiciPalma stations of Palma, from the GBFS 2.3
  feed Nextbike publishes for the system `nextbike_ea` (CC0, no key), hour by hour: the mean, minimum and maximum of
  each hour and the mean occupancy. CityBikes serves the same numbers from the same feed, so it is no fallback.
- Live sources ([ADR 0026](docs/adr/0026-fuentes-en-vivo-sin-historico.md)): a source that only publishes its current
  state is polled every 5 minutes by a new DAG, `live_poll` (`MDP_LIVE_SCHEDULE`, `make poll`), which keeps each
  answer untouched in bronze under the source's own timestamp (`<source>/snapshots/<dataset>/day=<day>/`), without
  Spark (about 2 s and 75 MB per poll). The daily connector reads its window from those snapshots, never from the
  API (`core/connectors/live.py`, `LiveConnector`). `poll_every` per dataset in the YAML; `make record-fixtures`
  records one poll of each.
- Core: `first_day()` and `observed_span()` on every connector. The hours before a live source's first snapshot are
  not gaps, and a window made only of them is skipped without recording a run.
- dbt: `stg_bicipalma__observations` (freshness at 48 h), `fct_bike_stations_hourly` (incremental, with whether the
  station ran out of bikes or docks in the hour) and `fct_bike_stations_daily`; in the catalogue in three languages.
- API: `GET /v1/mobility/bike-stations` and `GET /v1/mobility/bikes/hourly`.
- Web: the BiciPalma stations as a layer of the Mobility map, with their card on click, the network hour by hour and
  the stations that run out most. Grafana: *BiciPalma hora a hora* in the Mobility dashboard.

### Fixed

- E2E: each DAG run may take 25 minutes instead of 15, and the job 70 instead of 45. With 19 connectors the first
  run took longer than 15 minutes on the CI runner, and more while NOAA's ERDDAP was unreachable from it and its
  task spent its retries before being skipped as unavailable.
- The home description and the data model said fifteen sources: there are eighteen with `ine_tourist_housing` and
  `bicipalma`.
- `only_missing` took a day as loaded when a successful run had read it before it was over (a manual run of today):
  that day stays missing, and the next run reads it whole.

## [0.20.2] - 2026-11-26

### Changed

- Dependencies: dbt-core 1.12.7 in the Airflow image and in CI (`DBT_CORE_VERSION` in the Dockerfile and
  `requirements/dbt.txt`, which `tests/test_pins.py` keeps equal; Dependabot only bumps the second), FastAPI
  0.165.0 and psycopg 3.3.9 in the API image and in CI, and httpx2 2.16.2 and boto3 1.44.9 in CI.

## [0.20.1] - 2026-11-26

### Changed

- Dependencies: pydantic 2.14.4 and pyarrow 26.0.1 in the API image (the same pyarrow as the Airflow image; it was
  25.0.1), ruff 0.17.6, mypy-boto3-s3 1.44.6 and types-PyYAML 6.0.12.20261122 in development, Vite 8.3.8,
  Vitest 5.1.1 and MapLibre 6.19.0 in the web, and the AWS provider of `infra/terraform` 6.73.0 (`~> 6.73.0`).
- Dependabot writes the `deps` scope in its commit prefix instead of adding it with `include: scope`, which gave
  development dependencies `deps-dev`, a scope the PR-title check rejects.

## [0.20.0] - 2026-11-25

### Added

- Databricks Free Edition variant (`databricks/`, ADR 0025): a Lakeflow Job defined as a bundle, on serverless
  environment 6 (Python 3.12). It extracts Open-Meteo and the EEA with the same connectors into a Unity Catalog
  Volume, keeping the MinIO keys. Auto Loader loads them into `mallorca.bronze.payloads`. Silver reuses the
  connectors' `normalize()` and the quality engine, then `MERGE`s on the key into `mallorca.silver.observations`.
  Gold is four daily tables in Databricks SQL, including the CAMS model bias against the stations. The catalog has
  one schema per layer, and `account users` can only read gold. A run of the 3-day window takes about
  2 minutes, with 38 payloads and 6,912 silver rows. Running it again inserted and updated nothing. CI now compiles
  the shared code with Python 3.12.

- Open-Meteo loads its history: `make backfill CONNECTORS=open_meteo` asks for a year per run (`max_days` 366, the
  catch-up stays at 92 days). Air quality comes from the same CAMS API, which serves any window since 2013. Weather
  windows that start before the 92 days of the forecast API ask the archive of the same forecasts
  (`history_url`), which matches the live series hour by hour since 2022-11-16 and serves ERA5 before that day.
  The station against model bias changes level that day (Cala Millor, daily mean temperature: −0.92 °C with ERA5,
  −1.54 °C with the forecasts). On the stack: 10 yearly runs in 17 minutes, 5.1 million values since 2017, and
  `fct_model_bias_daily` from 2017 for SOCIB and AEMET.
- PM10 and PM2.5 gaps of 12 hours or more are corrected with the CAMS model, whose r stays at 0.2-0.6. For the
  metrics of `support.backtest`, when no support reaches `min_correlation`, 24-hour gaps are cut from the station's
  history and filled with each support and with a straight line. The support that errs least is used, if it errs
  less than the line over at least 7 gaps. Over 28 days, PM10 corrects 765 of 960 hidden hours in 24-hour gaps
  instead of 279, and PM2.5 208 of 240 instead of none, 8-41 % below the error of a line. The run summary names the
  backtest of each such support, and `make evaluate-corrections` shows the line for the support's hours too.
- REDMAR connector (`redmar`): hourly sea level at the Palma and Alcúdia tide gauges of Puertos del Estado, read
  from its THREDDS server without a key, since 2009. Each day is a 2 Hz NetCDF file; the connector asks OPeNDAP
  for one value a minute as text (about 60 KB a day instead of 5.4 MB) and averages the minutes the source flags as
  good. It replaces the SOCIB tide gauges, which stopped publishing in Mallorca between 2019 and 2024. In the catalogue in three languages, in dbt
  (`stg_redmar__observations`, freshness at the SLA), in the E2E and in the architecture diagram.

### Changed

- Dependabot also watches the web (npm, with minors and patches grouped in one monthly PR), the base images of the
  API and the web, and the AWS provider of `infra/terraform`. Until now it covered only the GitHub Actions, the pip
  requirements and the Airflow image.
- The silver schema, `to_dataframe`, `deduplicate` and `apply_quality` moved from `core/pipeline.py` and
  `core/spark.py` to `core/silver.py`, which imports only PySpark and the quality engine, so the Databricks job can
  import them without boto3 or psycopg. The local pipeline behaves the same.

## [0.19.0] - 2026-11-23

### Added

- The Operations page shows the detector benchmark: for the latest `make evaluate` of each source, the share of
  spikes, drifts, frozen sensors and clock shifts each detector caught, its precision and its false alarms, in the
  three languages. It reads `GET /v1/anomalies/benchmark`, served from the new contracted mart
  `gold.fct_anomaly_evaluations` (one row per run, source, detector and fault, with `is_latest` per source and a dbt
  unit test for it).
- The anomaly benchmark measures real stations too: `evaluation.sources` takes Open-Meteo (a smooth model), SOCIB
  weather stations and EEA air quality stations, each judged on its own. Frozen payloads and wrong clocks hit every
  metric of a station at the same hours (`scope: station`), as a shared logger would. On the stations, precision
  drops from 81-83 % to 62-74 % for the residual and the vote, and the residual catches 29-33 % of clock shifts
  instead of 50 %. `quality.anomaly_evaluations` is keyed by source too, with a migration for existing warehouses.
- The data model names its methods: the medallion architecture, a lakehouse beside a relational warehouse, an EAV
  silver table and Kimball dimensional marts with conformed dimensions, and why Data Vault, One Big Table and
  accumulating snapshots are not used. It records the choice of natural keys over surrogate keys, the naming
  convention of models and columns with its documented exceptions, and the dimensions and facts that were missing
  (waves against the model, AEMET warnings, population, the domain seeds). `tests/test_data_model_docs.py` fails
  when a model, seed, snapshot, contract or dbt unit test is left out of the docs, or a mart breaks the naming
  convention without being a documented exception.
- `make sqlfluff` lints the dbt models locally as CI does, from the dev image, which now carries sqlfluff and its
  dbt templater with the pins of `requirements/dbt.txt`. `SQL=` checks one model and `make sqlfluff-fix` applies the
  fixes.
- The SOCIB history is loaded: the monthly archive goes back to March 2017 for Cala Millor and to 2022 for Platja de
  Muro, about 712,000 hourly values more. The READMEs say how far back each station goes.

### Changed

- Anomaly detection scores each detector once per entity, in one Spark pass: the vote counts what its members
  already flagged (`Vote.combine`) instead of scoring the seasonal residual and the Isolation Forest again. Detecting
  30 days goes from 113 s to 77 s with the same anomalies.

## [0.18.0] - 2026-11-17

### Added

- The web speaks Spanish, Catalan and English (ADR 0024). The language is in the address (`/ca/movilidad`): an
  address without one is rewritten in the language chosen before or the browser's, and a shared link opens in its own.
  A selector in the menu names each language in itself. The texts are typed dictionaries, so a text missing in one
  language fails `tsc`, and numbers and dates are formatted with `Intl`. Every text of the seven pages is translated:
  titles, tables, charts, maps, key figures, the names of the metrics, AEMET warnings, air quality bands, detectors and
  correction methods. A test fails on a Spanish text written outside the dictionaries.
- The catalogue's texts in Catalan and English: a `dim_source_texts` seed holds each source's label, description and
  licence per language, with Spanish in `dim_sources` as the reference and fallback, and a dbt test that every source
  has them. `/v1/sources`, `/v1/locations` and `/v1/weather/daily` answer them in the language of
  `Accept-Language`, say it in `Content-Language` with `Vary: Accept-Language`, and the API's cache keeps one answer
  per language for such paths. The web sends the language of the page. Proper names (stations, places, AEMET zones,
  aquifers, owners) stay as they are.

### Changed

- The anomaly detectors and the correction methods are one list each in `core` (`DETECTOR_NAMES`, `METHODS`),
  and `tests/test_names.py` checks that the corrections CHECK and its migration, the dbt test, the API, the Grafana
  labels and the web name the same ones. The API types the `detector` and `method` fields and filters (an unknown
  one is a 422), and Grafana names each one instead of labelling any other as the vote or the support.
- The E2E checks that the API answers the catalogue in Catalan when asked and in Spanish by default, and that the
  web serves its language paths. The screenshots in `docs/img/web` add the home page in Catalan and English.

### Fixed

- Web tables no longer overflow their panel from 1280 px wide: headers wrap onto two lines, and the narrow panels of
  Tiempo y entorno show fewer columns (the model against the stations at the station's height, short dates for the
  earthquakes, the buoys' two means in one column). Narrower screens still scroll the table inside its panel.
## [0.17.0] - 2026-11-15

### Added

- SOCIB's wave buoys against the Open-Meteo Marine model: `fct_wave_model_comparison_hourly` pairs each buoy with
  the nearest model point and compares the significant wave height hour by hour, `agg_wave_model_bias_by_buoy`
  sums it up (bias, mean error, RMSE, correlation, model over buoy), `GET /v1/sea/model-bias` serves it and the web
  shows it in Tiempo y entorno. From August to mid-November: the Bay of Palma, 2,498 hours with r = 0.80; Portocolom,
  361 hours with r = 0.63.
- SOCIB reads its archive: the days before the current `latest` file come from the monthly files, one request per
  month and deployment, so `make backfill CONNECTORS=socib` loads the history (`max_days` 366). It also reads the
  waves of the two active buoys, the Bay of Palma and Portocolom: significant and maximum height (`wave_height`,
  `wave_height_max`), hourly from half-hour records. There is no tide gauge: SOCIB's Mallorca sea-level folders
  are empty since 2024 and its tide gauges stop in 2019-2020.
- Anomaly detector `seasonal_residual`: each value, and each change since the previous one, against the same hour on
  the three days before and after (the same weekday for daily series). It is the first to see a wrong clock: 61 %
  of the injected time shifts, where the z-score and the forest see 6 %, with 81 % precision.
- Detector `vote`, the union of `seasonal_residual` and `isolation_forest`: 98 % of the spikes, 50 % of the frozen
  sensors and 61 % of the time shifts with 81 % precision. Its members take the parameters of their own entry in
  `config/anomaly.yaml`; `min_votes` turns the union into a majority. The web counts its flags as the anomalies
  of the platform, and Grafana and the API name the new detectors.
- `make new-connector NAME=x` writes the folder of a new connector, disabled until it works: its YAML, an extractor
  for a JSON API, a README and a test. `make record-fixtures CONNECTOR=x` runs the connector against the real API
  and keeps every response in `tests/fixtures/` with a `recorded.json`; `RecordedHttp` replays them without a
  network and fails on a request that was not recorded. The generated test checks that every value has a metric
  of the YAML, its unit, and falls in the window and in its range.
- Correction method `profile` for the long gaps of NO2 and CO, which almost never have a support with r ≥ 0.6: the
  station's own median of each local hour on weekdays and on weekends, moved to the level of the values around the
  gap. In 24-hour gaps it corrects 532 of 720 hidden NO2 hours that stayed empty, with an error of 3.3 µg/m³
  against 4.7 for a straight line; CO, 77 against 168. PM and ozone do not use it: there it is no better than a
  line. `make evaluate-corrections` reports the profile and the line side by side, and warehouses created earlier
  accept the new method.
- `GET /v1/observations/export`: the values of a source as a CSV file, streamed from a Postgres server-side cursor,
  or as Parquet (zstd, `ts` in UTC), up to 366 days and a million values. The web's series explorer links both for
  the chosen series and period.
- The API caches for an hour the marts that change once a day (reserves, climate, tourism, resources, population,
  municipalities), with an `ETag` that returns 304, and limits each client to 300 requests a minute (429 with
  `Retry-After`, `RateLimit-*` headers). Both live in each API process, without Redis (ADR 0023);
  `API_CACHE_SECONDS` and `API_RATE_LIMIT_PER_MINUTE` set or turn them off.

### Fixed

- A run left `running` because its process stopped (the computer turned off, the worker killed) and that Airflow
  did not retry is no longer shown as running forever: the next run of the source closes it as `failed`, with the
  error "Interrupted", once it is 12 h old. The Spark cache of a run is released also when its write fails.

### Changed

- The E2E also checks that the detection and correction tasks succeed (they run with `all_done`, so their failure
  would not fail the DAG run), that the export gives a CSV matching its count and a Parquet file, and that a
  monthly mart is answered from the cache. It prints how many values each detector flagged.
- The statuses of a run (`running`, `success`, `failed`, `unavailable`) are one list in `core.warehouse.RunStatus`,
  and `tests/test_run_statuses.py` checks that the table CHECK, the dbt test, the API model, `source_health`, the
  Grafana colours, the SLA alert and the web list the same ones. The API documents `last_status` as an enum.
  ADR 0010 records how ADR 0022 changed its handling of outages.
- mypy checks the annotations of `core/` and `api/` in the CI and with `make typecheck`. It found places where a
  Spark query that always returns one row, or a missing JVM gateway, would have failed with an unclear error; they
  now raise a clear one.
- The web's types are generated from the OpenAPI schema of the API (`web/src/api.gen.ts`, `make web-types`), and a
  test fails when the committed file is out of date. They replace the hand-written copy in `web/src/api.ts`, which
  had fallen behind (several months lacked fields the API sends). The API now types the transit `network`, the
  warning zone `kind` and the [lon, lat] points of paths and polygons.
- The two largest pages of the web are split: their figures moved to `lib/environment.ts` and `lib/mobility.ts`,
  with tests, and their maps and controls to components of their own (`TemperatureZones`, `DaySlider`,
  `WarningsMap`, `MobilityMap`, `PopulationHistory`, `TransitMap`). Both pages have tests with Testing Library
  (happy-dom): their panels, tables, empty and error states, and the municipality that the table, the map and the
  chart share.

## [0.16.2] - 2026-11-11

### Changed

- A source that is down is no longer counted as a failure of the platform (ADR 0022). When a source cannot be
  reached, answers 5xx after the retries, or has not published the window yet, `ops.ingestion_runs` records the run
  as `unavailable` instead of `failed`, and the task is skipped instead of failed, so the DAG run stays green. Its
  retries stay, for short outages. The "Ingesta fallida" alert only fires for `failed`; a long outage is caught by
  the SLA alert, where every run that did not load counts. `gold.source_health` adds `failed_7d` and
  `unavailable_7d`, the API exposes them, and the web shows a "Fuente caída" state and counts outages apart from
  failures. Found with Dataestur, whose API has answered HTTP 500 on every table since at least 10 November.
- GitHub Actions: `actions/setup-node` 7 and `actions/cache` 6.

## [0.16.1] - 2026-11-10

### Changed

- Airflow 3.3.2 → 3.4.0. Inside the image its constraints also bring boto3 1.43.117, pandas 3.1.0, pydantic 2.14.2
  and the OpenLineage provider 2.21.0. The metadata database is reached with psycopg 3 (`postgresql+psycopg://`),
  the driver Airflow 3.4 defaults to. `airflow db migrate` upgrades an existing volume in place; going back to
  3.3.2 needs `airflow db downgrade` first.

- Dependencies: FastAPI 0.162.3, pydantic 2.14.3, psycopg 3.3.8, boto3 1.43.127, pandas 3.1.1, pyarrow 26.0.1,
  ruff 0.17.4, sqlfluff 4.5.0, Vite 8.3.7, @vitejs/plugin-react 6.3.0 and MapLibre 6.17.0.
- pypdf 7.0.1 (major). The water reserves connector only uses `PdfReader` and `extract_text`: the raw text of the
  recorded PDFs changes slightly, but the 355 observations read from each are identical to pypdf 6.
- PySpark stays at 4.2: Delta has no build for Spark 4.3 yet, and Dependabot no longer proposes Spark minors.

## [0.16.0] - 2026-11-10

### Added

- The model is compared with each station at the height of the station. AEMET publishes the height of every
  station and Open-Meteo that of the terrain its model sees at each point; both are now stored in
  `silver.entities.elevation_m` and reach `dim_locations`. `fct_model_bias_daily` and `agg_model_bias_by_station`
  keep the raw bias and add `_adjusted` ones, with the model brought to the station's height at 6.5 °C per km
  (`lapse_rate_c_per_km`). The mountain stations no longer measure the altitude: across the 29 AEMET stations
  with both heights the model's mean absolute error drops from 1.40 to 0.99 °C, and at the Serra d'Alfàbia, 996 m
  above its model cell, the bias goes from +6.0 to −0.4 °C. The API, the web panel and the Grafana panel show both.
- A gap longer than the catch-up is recovered on its own. The catch-up grows a run's window back to
  `catch_up_days`, by default the connector's `max_days` (what its API serves at once). When a source was down
  longer, or the computer off, the run first loads the older days, oldest first, in extra runs of `catch_up_days`
  each (`<run_id>_<first day>`, like a backfill), up to `recover_days` before the end of its window. A failed
  chunk stops the recovery, and the next run resumes after the last chunk that loaded. `recover_days` defaults to
  `catch_up_days` (no change) and is raised only where the API keeps the history: AEMET (1095) and REData (366).
  `RunSummary.recovered_days` counts the recovered days.

### Changed

- Dependencies: FastAPI 0.143.2 → 0.162.0 (API image and CI), boto3 1.43.120 → 1.43.123 and pytest 9.1.1 → 9.2.0.
  The FastAPI `TestClient` runs on `httpx2` instead of `httpx`, which Starlette 1.10 deprecates, so the API tests
  run without warnings.

## [0.15.0] - 2026-11-10

### Added

- Restarts no longer download the same data again (ADR 0021). With `only_missing`, the default of the DAG and of
  `make run`, each connector asks `ops.ingestion_runs` which days of its window no successful load covered: it
  starts at the first missing one, or skips the source entirely (no request, no Spark) when nothing is missing.
  Sources that re-read on purpose to pick up revisions keep their window, once a day. `ONLY_MISSING=false`
  downloads the whole window again (the E2E does, to keep proving idempotency).
- The DAG runs every day by itself (`MDP_SCHEDULE`, default `@daily`, without catch-up): after the computer was off,
  Airflow starts the pending run once as soon as it is back. `MDP_SCHEDULE=none` turns it off (the E2E).

- The pipeline can write the lake with an assumed role (`S3_CREDENTIALS=role`, `core/credentials.py`). Bronze
  (boto3) and Spark (S3A) assume `S3_ROLE_ARN` through STS with temporary credentials that are renewed before they
  expire; `default` uses the SDK's default chain with no keys, and `static` (the default) keeps MinIO's keys.
  `terraform output pipeline_env` gives the role. `make minio-pipeline-user` creates in MinIO the local twin of the
  pipeline role, with the same policy (a test compares it with `iam.tf`), so the role flow runs locally against
  MinIO's STS: a real run writes bronze and merges silver, and is denied deletes in bronze and bucket creation.

### Changed

- `dbt source freshness` follows the SLA of the catalogue: each source's `error_after` is its agreed maximum age
  (`dim_sources.sla_data_age_hours`), next to the earlier `warn_after`. `tests/test_freshness_sla.py` fails if a
  source of the catalogue is not declared to dbt, if `error_after` differs from its SLA, if `warn_after` exceeds it,
  or if a source without an age SLA has a check. AEMET's warnings, Ibestat and the register now have their thresholds
  documented in the data model.

### Fixed

- The pipeline no longer enables versioning on an existing bucket. The pipeline role has no
  `s3:PutBucketVersioning`, and on AWS Terraform creates and configures the buckets.

## [0.14.0] - 2026-11-09

### Added

- Data governance (docs/data-governance.md, ADR 0020). The catalogue of sources (`dim_sources`) gives every source
  its domain, owner, licence with a link to its terms, access (open or a free API key), personal data,
  classification, lifecycle (active or a closed history) and an agreed SLA: the maximum age of its newest value and
  the minimum share of successful runs in 7 days. dbt tests make every field required. Where a publisher states no
  licence (EMT Palma, Dataestur, Ibestat, REData, SOCIB), the entry says so instead of inventing one.
- `gold.source_health` evaluates the SLA (`sla_age_met`, `sla_success_met`, `sla_met`), and `/v1/sources` serves it
  with the governance as nested `governance` and `sla` objects.
- Web, Operación: a *Fuera de SLA* state with the part that is missed, and a *Gobierno del dato* panel (owner,
  licence, access, personal data, SLA). Grafana: an SLA column in *Salud de las fuentes* and a *Fuente fuera de su
  SLA* alert.
- An English README (`README.en.md`), linked from the header of both versions. The detailed documentation stays
  in Spanish.

### Changed

- A closed history is told by its lifecycle in the catalogue, no longer by the age of its newest value (800 days).
- The CI survives a GitHub download outage. A 504 from GitHub's release assets failed the Terraform and dbt jobs
  three times: tflint now runs in its image from ghcr.io (as `make tf-check` does) with its plugins and the
  Terraform providers cached, dbt is installed from `requirements/dbt.txt` with the pip cache (which keeps the
  wheel of dbt-core's parser, built from a GitHub release), and every download is retried by `scripts/ci/retry.sh`
  (pip, `terraform init`, `tflint --init`, the image pull) or by curl itself (the Delta Lake jars). A test keeps the
  dbt pins of the CI equal to the image's and the tflint image equal to the Makefile's.

## [0.13.0] - 2026-11-08

### Added

- Grafana shows the names of the stations, stops and points instead of their identifiers: maps, tables, series
  legends, the anomaly annotations and the selectors (Entidad, Serie corregida), through `gold.dim_locations`.
- Names of the Open-Meteo points: the region's locations and the marine points have a `label` in their YAML
  (`pollenca` is `Pollença`) and the connector describes them.
- API: `name` in `/v1/sea/hourly`.
- Lines of the EMT Palma and CTM networks with their path (`silver.routes`, `dim_routes`):
  - **Path**: GTFS connectors may return the `routes` of a payload, with the shape most trips follow in each
    direction (`shapes.txt`), simplified to about 10 m.
  - **Departures**: a new `scheduled_trips` series per line and day (entity `route_<route_id>`).
  - **Names**: the lines are named like the stops (`1 · Portopí - Sindicat`).
- API: `/v1/mobility/routes`, every line with its path (GeoJSON) and its departures on the latest day.
- API: `/v1/series` lists the daily series of a source (entity, name, metric, unit, days covered) and
  `/v1/series/daily` returns one series day by day: minimum, mean and maximum, completeness, suspect values and the
  instants the anomaly detectors flagged.
- Web: a series explorer (*Explorador*) for any series of the platform:
  - **Selection**: source, metric and entity, over 30 days, a year, five years or the whole history. It stays in the
    address, so a view can be shared.
  - **Figures**: days, completeness, suspect values, anomalies, minimum, mean and maximum.
  - **Charts**: the daily mean over its minimum-maximum band with the flagged days, and the daily completeness.
- Web, Movilidad: map of the bus, train and metro lines in their operator's colour, wider the more departures, filtered
  by network, plus the ten lines with the most departures.

### Fixed

- The transit marts count only the stops (`fct_bus_network_daily`, `fct_island_transit_daily`), not the new line series.
- Web: the home page said fourteen sources; there are fifteen since the Ibestat IPH.
- CI: the API and web exposures list `agg_daily_metrics`, so the API integration tests build it on the empty warehouse.
- Web: the legend of *Temperatura de los últimos 30 días* no longer covers the top of the chart, and the wave chart
  shows one label per day.

## [0.12.0] - 2026-11-07

### Added

- Names of the stops and stations in silver (`silver.entities`). Connectors may describe the entities of a payload:
  the GTFS `stop_name` (EMT Palma, CTM), the AEMET inventory (`PALMA, PUERTO` as `Palma, Puerto`) and the station
  lists of `connector.yaml` (EEA and GOIB air quality, SOCIB). Every run upserts them, so a renamed stop is renamed.
  `dim_locations` has a `name` column and the transit marts the `busiest_stop_name`.
- API: `name` in `/v1/locations`, `/v1/mobility/stops`, `/v1/weather/stations`, `/v1/air-quality/latest` and
  `/v1/corrections`, `station_name` in `/v1/weather/model-bias` and `busiest_stop_name` in `/v1/mobility/daily`.
- Web: the stops and stations show their name instead of the identifier (`stop_452`, `B228`) in the maps and tables.
- API: `date` in `/v1/weather/stations` returns the stations of any day; without it, still the latest with data.
- Web, Tiempo y entorno: a day slider on the temperature by zone, over every day AEMET has published in the last 30
  days. The day under the thumb shows at once and is loaded when the thumb rests (one request per drag, also with
  the arrow keys); the map keeps the previous day until the new one arrives.
- Web, Tiempo y entorno: a play button next to the day slider walks through the days, one a second. It fetches
  every day at once when it starts and moves on only once the day on the map has arrived.
- Connector `ibestat_iph`: the Ibestat Human Pressure Indicator, the people actually present in Mallorca each day
  (residents plus visitors) since 1997, from the eDatos API. Windows end 95 days before yesterday (a month comes out
  at the start of the third month after it) and every run re-reads 120 days, because recent days are estimates.
- dbt: `fct_human_pressure_daily`, the people present against the residents of the INE register of that year.
- API: `/v1/population/pressure`, the people present each day (default: the last two years).
- Web, Movilidad: the people present each day, the last three years laid over each other, against the residents.

### Changed

- Web: the maps update in place. New data of the same layers (another day, another colouring) goes into the
  existing map instead of building a new one, so it no longer flashes grey or loses its zoom.
- Web: the temperature surface draws about seven times faster (about 200 ms a day instead of 1.4 s): the
  interpolation, the blur and the isotherms no longer allocate per pixel, and the isotherms are traced in one pass.

### Removed

- Web, Turismo y recursos: the "Cómo leer la correlación" panel. It explained what a correlation is to readers who
  already know; the electricity chart takes the full width instead.

## [0.11.0] - 2026-11-06

### Changed

- Web, Movilidad: the stop map and the municipality map are now one map, the stops of each network over the
  municipalities, with a selector to colour them (density, service per inhabitant, growth or none) and the figures of
  the municipality or the stop on a click. Service per inhabitant is violet so the blue CTM stops stand out.
- Web, Movilidad: the population of Mallorca since 1996 has a dashed trend line with the mean annual growth.
- Web, Tiempo y entorno: the temperature by zone is smooth. It was square cells of about 1 km; it is now an image
  interpolated pixel by pixel (about 160 m), clipped to the municipal boundaries instead of a rough coastline.
- Web, Tiempo y entorno: the temperature by zone is corrected for altitude. Every station is brought down to the sea
  with the lapse rate (6.5 °C per km), interpolated there and every pixel taken back up to the height of its ground,
  read from the open Terrarium relief tiles (Mapzen terrain on AWS). The Tramuntana is now cold along its ridges
  instead of in rings around its two mountain stations. Isotherms every degree, and the temperature and height under
  the cursor. Without the relief tiles the map falls back to the plain interpolation and says so.
- Web, Movilidad: the map, the table of municipalities and the population chart follow one selected municipality.
  A click on a municipality (map or table) or a choice in the chart highlights it and zooms the map to it.
- Web, Movilidad: the population trend is fitted in one or two stretches (the split that halves the error, if any):
  +2.7 % a year in 1996-2010 and +0.7 % since. The last stretch is carried on to 2030 with its 95 % prediction
  interval.

## [0.10.1] - 2026-11-06

### Fixed

- Chart tooltips froze after passing over a month without data (the tourists of spring 2020, for instance). ECharts 6
  gives the tooltip formatter `undefined` for an empty month and the formatter threw; it now shows a dash.

## [0.10.0] - 2026-11-05

### Added

- Connector `ine_population`: the population of the 53 municipalities of Mallorca on 1 January by sex, from the
  INE municipal register (table 2860, 1996-2025; there was no register in 1997).
  - The core gains `frequency: 1y`: the gaps rule counts calendar years, like months.
  - It comes with the `dim_municipalities` seed (IGN boundaries, simplified), the `fct_population_yearly` mart
    (density and change against the previous register) and the `/v1/population` and `/v1/municipalities`
    endpoints.
  - The mobility dashboard shows the island's population, a map of the municipalities by density, service per
    inhabitant or growth in ten years, the most populated ones and the population since 1996.
- Connector `aemet_warnings`: AEMET weather warnings (Meteoalerta, CAP) of the nine zones of Mallorca, hour by hour
  and per phenomenon (level 0 to 3), from the CAP archive and the latest issue of area 64.
  - Every issue is a snapshot of the warnings in force, and withdrawn warnings disappear without a Cancel, so each
    hour takes the snapshot that was in force.
  - The archive is read in requests of at most 2 days, which is the limit AEMET enforces.
  - It comes with the `dim_warning_zones` seed (zone polygons), the `fct_weather_warnings` mart (warning periods) and
    the `/v1/warnings` and `/v1/warnings/zones` endpoints.
  - The weather dashboard has a map of the zones coloured by level, now or over the next 72 hours, and the list of
    warnings.
- Web front end (`web/`, service `web` on port 3002) with six dashboards in a side menu, each grouping related
  data like the Grafana folders:
  - home: five key figures against the usual value of their month, and a map of stations and model points;
  - tourism and resources, each pair of series with its 12-month trend and Pearson correlation, raw and without
    the yearly cycle (tourists vs water reserves: r −0.53, −0.41 without it);
  - climate and water;
  - mobility, with a map of the service of each stop;
  - weather and environment: temperature by zone (the AEMET stations interpolated over the island), air quality
    now on a large map with its stations, waves, episodes, earthquakes and model error;
  - operations: source health, failing quality rules, anomalies per day and the latest corrections.

  Built with React, TypeScript and Vite, with ECharts and MapLibre on OpenStreetMap tiles. Light and dark mode
  with a button (remembered in the browser), a logo with the island's silhouette in pine green, and a drawer menu
  on phones. It reads only the REST API: nginx serves the build and proxies `/api`. CI typechecks, tests and
  builds it, and builds its image; releases publish it to GHCR. ADR 0019 records why a web of its own and not a
  redesign of Grafana.
- REST API endpoints for the dashboards:
  - `/v1/locations`;
  - `/v1/mobility/daily` and `/v1/mobility/stops`;
  - `/v1/weather/daily`, `/v1/weather/stations`, `/v1/weather/episodes` and `/v1/weather/model-bias`;
  - `/v1/air-quality/latest`, `/v1/sea/hourly` and `/v1/earthquakes`;
  - `/v1/quality/rules` and `/v1/anomalies/daily`.

  Each has unit tests and runs against the warehouse in CI.
- dbt exposure `web`: the marts the web front end reads through the API. The `rest_api` exposure lists the new
  marts too, so CI builds them before testing the API.

### Changed

- Architecture diagram in light and dark (it follows the reader's theme), generated by
  `scripts/architecture/diagram.mjs` with Simple Icons logos. It replaces the Mermaid flow at the top of the README.
- The README opens with the web front end, in light and dark mode, and shows every web dashboard. The Grafana
  screenshots move to `docs/img/grafana/`, and `make screenshots` takes both sets (`scripts/web_screenshots.py`).
- Movilidad shows one key figure per network: its stops with service go next to its scheduled departures.

### Fixed

- `dim_date` starts in 1996, the first municipal register; it started in 2002.
- The web shows the municipal register as current: its newest value can be almost two years old before the next one
  is published, and the one-year limit showed it as a closed history.
- The README, the data model and the web home counted twelve sources; there are fourteen, and the footer credits the
  INE.

## [0.9.0] - 2026-11-04

### Added

- Data model (`docs/data-model.md`): conceptual model, the long silver table with its key and the meaning of each
  column, the gold star with the grain and type of every fact, shared dimensions and their history policy,
  contracts at three boundaries, time, unit and null conventions, freshness per source and schema evolution rules.
- `dim_metrics` in gold: one row per source and metric with its unit and coverage. Its primary key makes one unit
  per metric part of the contract.

- Architecture case study (`docs/architecture.md`): context and constraints, overview and sequence diagrams of a
  run, 13 design decisions with why, the alternatives ruled out and what each costs, quality attributes and known
  limits.
- Trade-offs, costs and scaling in the architecture case: today's measured volumes, what each decision gains and
  costs and when to revisit it, what breaks first at 10× and 100×, and an AWS cost estimate (the lake costs cents,
  always-on compute is the real cost).
- Architecture decision records (`docs/adr/`): 18 ADRs with status and date, a template and an index, including
  the superseded and rejected ones (silver in Parquet, USGS earthquakes, OpenAQ). Each says when to revisit it.
  Section 3 of the architecture case is now a summary that links to them.
- Roadmap phase towards data architecture: ADRs, documented data model, a real AWS deployment and a second engine.
- Lineage with OpenLineage. The DAG tasks declare the datasets they read and write as Airflow assets (bronze, the
  silver Delta table, `silver.observations`, `silver.anomalies` and `silver.corrections`), and the OpenLineage
  provider sends them with each run. `dbt_build` runs `dbt-ol`, which adds one job per model and test, with its
  inputs, output and column lineage, under the task run. Both sides name the tables alike, so the graph goes from
  ingestion to gold. Optional Marquez backend (`COMPOSE_PROFILES=lineage` and `OPENLINEAGE_URL` in `.env`, UI at
  http://localhost:3001); without `OPENLINEAGE_URL` nothing is sent and dbt runs as before.
- Integration tests of the warehouse writes against Postgres (`tests/test_warehouse.py`, a CI step on the dbt job's
  database): a rerun with the same content writes nothing, a changed value or quality updates only its row and its
  `updated_at`, the catch-up day comes from successful runs only, and anomalies are replaced only inside their window.

### Changed

- `dim_locations` has a contract with its primary key, and `dim_date` starts in 2002 so it covers every day with
  data (it started in 2020 and the air quality history goes back to 2002). `agg_daily_metrics.local_date` is tested
  against it.
- Silver is a Delta Lake table (`core/lake.py`). Each connector run MERGEs its rows on the key instead of overwriting
  its Parquet partitions; rows that did not change are dropped first, so a rerun without changes writes no file and
  no version. A Postgres advisory lock serialises the commits of the two Spark drivers the DAG runs at once, since
  Delta on S3 has no atomic put-if-absent from Spark.
- One partition per source instead of per source and day: the old lake had 16,973 partitions of ~17 KB (67,000
  files). The first run converts it in place (`CONVERT TO DELTA`) and rewrites it once by source (29 files); MERGEs
  and queries on a few days skip the other files through the Delta min/max statistics.
- New `make silver-history` (commits with the rows inserted and updated), `make silver-changes VERSION=n` (rows
  added, removed or changed since a version, read from the Change Data Feed) and `make silver-maintain`
  (`OPTIMIZE … ZORDER BY (ts)` into files of up to 32 MB, then a 7-day `VACUUM`). On the real lake, OPTIMIZE takes
  2.7 min and leaves 12 files.
- The Airflow image adds the Delta 4.4.1 jars for Spark 4.2 (no Python package: `delta-spark` pins an older
  PySpark), and CI passes the same jars to the test SparkSession.
- Terraform: the Glue table `observations` is a Delta table (`table_type = DELTA`) that Athena reads through the log,
  so files a MERGE replaced never reach the results. Partition projection and the `sources` and `history_start`
  variables are gone.
- Failures that waiting will not fix skip the task retries (2, 4 and 8 min): a source that has not published the
  window yet (`SourceNotUpdatedError`) or an HTTP 4xx other than 408 and 429. The stale EEA feed now fails in 7 s
  instead of about 14 minutes; outages (connection errors, 5xx) keep their retries.
- Delta auto compaction: after a write, the new file of the source is compacted with its old ones (files of up to
  32 MB), so silver keeps one file per source between `make silver-maintain` runs.
  The table state is rebuilt with 2 tasks instead of 50, which saves about 5 s per connector run. Ingest tasks take
  37-60 s instead of 58-105 s.
- `VACUUM` lists the table's files with 8 tasks instead of up to 10,000: 5 s instead of 55 s on a small table.
- Cleanup: the silver key and compared columns are defined once (`core/models.py`) for the Delta MERGE, the Postgres
  upsert and the duplicate rule; unused code is gone. The README and architecture diagrams are simpler: a linear data
  flow and a services view.

### Fixed

- SOCIB: the THREDDS server moved its subset service from `/ncss/` to `/ncss/point/` (the old path answers 404),
  and its `dataset.xml` sometimes leaves out the time coverage. The connector uses the new path and reads the
  coverage from the file's NcML (`time_coverage_start`).

## [0.8.0] - 2026-11-01

### Added

- Verified EEA air quality data (E1a) for previous years: `eea_air_quality` splits the window by year and reads the
  current year from the up-to-date files and earlier years from the verified ones (2013 onwards). A backfill of July
  2021 to 2025 closes the gap between the GOIB history and the live feed, so `fct_air_quality_monthly` is continuous
  from 2002. Verified files hold every year, so they are downloaded once per process.
- Corrections with support sources (phase 4, `core/corrections`): the hourly stations (SOCIB, EEA) get a proposed
  value for every hour without a valid one (missing, suspect or without a row), stored in `silver.corrections` with
  the original value, the method, the support series, its bias and a confidence; `silver.observations` never
  changes. Gaps of up to 3 hours are interpolated; longer ones take the best correlated series of the same metric
  within 30 km (another station or the Open-Meteo point, r >= 0.6), shifted by its bias calibrated per hour of the
  day on the previous 30 days. New DAG task `correct_values`, `make correct` and `make evaluate-corrections`, which
  hides clean values in gaps of 1-24 h and measures the error of each method (temperature: 0.26 °C in one hour,
  1.35 °C in 24 h with a support against 2.19 without its bias). `gold.fct_observations_corrected` shows both
  values side by side, and the Operación dashboard has corrections per day, a before/after chart of the chosen
  series and the latest corrections.
- `GET /v1/corrections` in the REST API: the proposed values of the station gaps with the original value and
  quality, the method, the support, its bias and the confidence, filtered by source, station, method and time range,
  paginated.
- Anomalies as Grafana annotations on the series: the metric explorer of Tiempo y entorno, the stations' NO2 (off by
  default) and the before/after chart of Operación. Consecutive anomalous hours of a series are one band with the
  range of values and the expected value.

### Changed

- `eea_air_quality` keeps in bronze only each file's rows of the window (unchanged, as Parquet), with the SHA-256 and
  size of the whole file, instead of the whole file: a verified file holds thirteen years. The `dataset` option is
  gone: the extractor picks the dataset by year.

### Fixed

- A source that has stopped publishing for a while is an upstream outage, not a bug: `eea_air_quality` raises the
  new `SourceNotUpdatedError` when the window has no rows and every file ends before it (the EEA published nothing
  from 30 October to 1 November 2026), and the E2E treats it as a warning like a connection error.

## [0.7.0] - 2026-10-31

### Added

- Terraform for AWS in `infra/terraform`, not deployed: S3 buckets for bronze, silver and Athena results (private,
  SSE-S3, TLS only, versioning and lifecycle rules, through a reusable module), least-privilege IAM roles for the
  pipeline and for analysts, a Glue Data Catalog table over the silver Parquet with partition projection, an Athena
  workgroup with a per-query scan limit and a 2 USD monthly budget. CI runs `fmt`, `validate`, tflint with the AWS
  ruleset and 13 `terraform test` runs against a mocked AWS provider, with no account or cost (`make tf-check`).

- Coverage gate and badge: CI fails when `core/` drops below 80 % (branches included; now 84 %, with new tests
  for the CLI and the HTTP client), and `dbt-docs.yml` publishes the HTML report and a shields.io badge endpoint
  on GitHub Pages next to the dbt docs.
- Screenshots of the six Grafana dashboards in the README, regenerated with `make screenshots`
  (`scripts/grafana_screenshots.py`, Playwright in Docker against the local stack).
- Grafana alert rules, provisioned from `dashboards/provisioning/alerting/alerting.yml` and evaluated every 5 minutes on
  `ops.ingestion_runs` and `quality.check_results`: failed ingestion, an active source without a successful run in 36 h
  (history backfills excluded), and a quality rule that passed in the previous check and fails in the last one. The
  Operación dashboard lists the active alerts.
- Optional Telegram notifications for those alerts: with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`,
  the Grafana entrypoint provisions a Telegram contact point and routes every alert to it (grouped per rule and
  source, repeated every 12 h while firing); without them, or when they are removed, there is no contact point.

### Changed

- Grafana Inicio: the map zooms on the island, clear of the layer legends, and is taller.

## [0.6.0] - 2026-10-29

### Added

- EEA air quality connector (`eea_air_quality`): hourly NO2, O3, PM10, PM2.5, SO2 and CO of the 9 official stations of
  Mallorca from the EEA Air Quality Download Service (JSON search, one Parquet per sampling point, no API key).
  OpenAQ was probed first and carries only about 30 % of their hours. dbt `fct_air_quality_model_bias_daily`
  compares each station with the Open-Meteo CAMS model; Grafana shows the stations on the Inicio map and the model
  bias in Tiempo y entorno.
- `HttpClient.post_text` for read-only JSON searches (retried like GETs).
- GOIB air quality history connector (`goib_air_quality`): hourly NO2, O3, PM10, PM2.5, SO2 and CO of 11 official
  stations of Mallorca, 2002 to June 2021, from the Govern open data catalogue (CKAN, no API key). History only:
  disabled in the daily run and loaded with `make backfill`. dbt `fct_air_quality_monthly` joins it with the EEA
  feed per station; Grafana shows 20 years of NO2 and the yearly island means in Tiempo y entorno.

### Changed

- Roadmap: aqicn probed and not integrated. Its 7 Mallorca stations are the Govern ones the EEA connector already
  reads, with only the latest hour and as US AQI sub-indices instead of concentrations.
- Releases also publish the REST API image on GHCR (`api:X.Y.Z` and `api:X.Y`), and the release workflow checks that
  the tag matches the versions of `pyproject.toml`, `core` and `api`. It can be run by hand with an existing tag to
  publish that tag's images without touching its GitHub Release (tags from v0.5.0 on).

### Fixed

- `water_reserves` reads the period of the 10-year PDF when its title wraps before the last year, as in the
  chart published on 2026-10-29 (up to September 2026).

## [0.5.0] - 2026-10-29

A read-only REST API over the gold marts, so the data behind the dashboards can be used by other applications.

### Added

- REST API (`api/`, FastAPI): read-only access to the gold marts in its own small image and compose service (port
  8000, OpenAPI docs at `/docs`). Endpoints for health, sources, paginated observations and anomalies, water
  reserves and aquifers, and the climate, tourism and resources monthly marts. Read-only database role
  `api_reader` (`make api-role` on an existing volume), one error shape, unit tests with a fake database and
  integration tests that run every query against the marts in CI; the E2E checks that the API serves the loaded data.
- dbt exposure `rest_api`: the marts the API reads. CI builds its lineage before the API integration tests, whatever
  slim CI selected.

## [0.4.0] - 2026-10-29

Three new open-data sources (CTM island transport, Dataestur tourism and the Govern's groundwater reserves), ten
years of history through backfills, and Grafana reorganised into six themed dashboards that put tourism, water and
climate side by side.

### Added

- CTM connector (`ctm`): the Consorci de Transports de Mallorca static GTFS (TIB buses, SFM trains, metro) as a
  daily series per stop, 763 stops island-wide. dbt `stg_ctm__observations` and `fct_island_transit_daily`; CTM
  joins EMT in the Grafana heat map.
- Dataestur connector (`dataestur`): monthly Balearic tourism from SEGITTUR (FRONTUR international tourists, EGATUR
  spending, EOH hotel occupancy, AENA Palma airport passengers), read from xlsx with the standard library. dbt
  `fct_tourism_monthly` (spending per tourist, year-on-year change) and a Grafana panel of the last three years.
- Water reserves connector (`water_reserves`): Mallorca's groundwater reserves from the Govern's water portal,
  monthly per aquifer (spreadsheet of the last 13 months) and 10 years island-wide (bar labels of the PDF chart, read
  with `pypdf`). dbt `fct_water_reserves_monthly` (anomaly against the same calendar month) and seed `dim_aquifers`.
- Backfills: `python -m core.cli backfill` and `make backfill CONNECTORS=aemet START=... END=...` load a past date
  range with explicit windows, one run per chunk of at most the connector's `max_days`, without catch-up.
- dbt `fct_climate_monthly`: monthly rainfall and temperature of the AEMET stations (stations with at least 90 % of
  the month), anomalies against the same calendar month, hot days and the rainfall of the hydrological year. With
  ten years of AEMET loaded it is the climate side of the water dashboards.
- Monthly sources in the core: `frequency: 1mo` (the gaps rule counts calendar months) and `min_days`, the shortest
  window a run asks for, so the daily one-day run of a monthly source re-reads its last year.

### Changed

- Grafana: the single overview is split into six themed dashboards linked to each other: **Inicio** (last month of
  water, climate and tourism, and the map), **Turismo y recursos** (tourists against groundwater reserves and
  electricity demand, with anomalies against the same month and a year-by-year evaluation), **Clima y agua**
  (rainfall, temperature and the response of the aquifers), **Movilidad**, **Tiempo y entorno** and **Operación**.
  New dbt mart `fct_resources_monthly` and one dbt exposure per dashboard.
- The GTFS logic moves from the EMT Palma connector to `core/connectors/gtfs.py` (`GtfsConnector`), shared by EMT
  and CTM; `fct_bus_network_daily` is now built by the `transit_network_daily` macro (same columns).
- Dependencies: PySpark 4.2.1 (still Hadoop 3.5.0, so hadoop-aws 3.5.0 and AWS SDK 2.35.4 stay), ruff 0.17.3, and
  in CI pandas 3.1.0, pyarrow 26.0.0 and boto3 1.43.120 (the image keeps the versions of the Airflow 3.3.2
  constraints). The AWS SDK bundle is not bumped to 2.57: it must match the hadoop-aws build.

### Fixed

- Backfills give each chunk its own run id: the runs and quality results of a chunk no longer overwrite the
  previous one.
- The bus heat map computed the last day of each network with a correlated subquery that took minutes on ten years
  of daily aggregates; it is now computed once per network (0.3 s).
- dbt slim CI builds the parents of the modified models' children (`@state:modified`): a changed seed no longer
  fails on tests whose other parents were never built.

## [0.3.0] - 2026-10-27

Anomaly detection: two detectors that flag silver values without changing them, measured against injected faults.
Also two Grafana panels built on the dbt marts, and the new open-data sources probed for the roadmap.

### Added

- Anomaly detection (phase 3, first block): `Detector` interface in `core/anomaly/` (pandas, distributed per series
  with `applyInPandas`) and the robust z-score detector (rolling median and MAD; 7-day window for hourly series,
  31 days for daily ones). Flags go to `silver.anomalies` and never change silver.
- DAG task `detect_anomalies` after ingestion (`all_done`), re-scoring at least the last `rescore_days` and replacing
  its previous result; `config/anomaly.yaml`, `python -m core.cli detect` and `make detect`.
- Fault-injection benchmark: `FaultInjector` (spikes, frozen sensors, drifts on Open-Meteo series, seeded) and the
  precision and recall of every detector, by value and by fault, in `quality.anomaly_evaluations`
  (`python -m core.cli evaluate`, `make evaluate`). Robust z-score: 90 % of spikes, 22 % of drifts, no frozen
  sensors, 80 % precision.
- Isolation Forest detector (scikit-learn), multivariate per location: value, change, run of unchanged values and
  distance to the usual value at that hour for every metric, plus the hour of day; flags 5 % of each location's
  timestamps and blames the metric that strays furthest. Catches 52 % of frozen sensors (z-score 0 %) and 49 % of
  spikes at 85 % precision. Detectors now score a whole entity (`score_entity`; `UnivariateDetector` for
  per-metric ones) and the runner groups by source and entity.
- Clock-shift fault (values from 12 hours earlier) in the benchmark; neither detector catches more than 6 %.
- Grafana: station vs model temperature error and weather episodes panels, from the dbt marts.

### Changed

- pandas, pyarrow and scikit-learn are explicit runtime dependencies (already in the image through the Airflow
  constraints).
- Roadmap: CTM/TIB (GTFS of the whole island) and Dataestur (tourism) probed and planned as connectors; GOIB air
  quality is history only (its CSVs end in 2019).
- PR titles accept the `anomaly` scope.

### Removed

- Grafana: the daily quality per source and Balearic electricity panels (repeated the stats, the series table and
  the metric selector).

## [0.2.5] - 2026-10-27

dbt in depth: staging, intermediate and domain marts, incremental facts, per-source freshness, station vs model
bias, weather episodes, an SCD2 snapshot, packages, contracts, unit tests, exposures, docs on GitHub Pages, slim CI
and sqlfluff.

### Added

- dbt exposures: the Grafana dashboard and the planned corrections phase, in the lineage graph and selectable
  (`+exposure:grafana_overview`).
- `dbt docs` published to GitHub Pages on every push to `develop` (workflow `dbt-docs.yml`), which also keeps the
  `develop` manifest; `scripts/github-setup.sh` enables Pages with the Actions source.
- Slim CI: pull requests build `+state:modified+` against the `develop` manifest (full build when there is none).
- `sqlfluff` 4.4 with the dbt templater in CI, reported as PR annotations; existing models fixed.

- Station vs model: `int_station_model_pairs` (nearest Open-Meteo point within 25 km, `haversine_km` macro),
  `fct_model_bias_daily` and `agg_model_bias_by_station` (bias, MAE, RMSE, rain bias and rainy-day agreement).
- Weather episodes: `int_weather_extremes__daily` and `fct_weather_episodes` (consecutive days of heavy rain,
  strong wind or rough sea grouped with gaps and islands; thresholds in `vars`).
- SCD2 snapshot `snap_locations` of station, model point and stop coordinates.
- dbt packages `dbt_utils` 1.4.1 and `dbt_expectations` 0.10.10 (lockfile), installed in the image; `dim_date`
  on `dbt_utils.date_spine`, `episode_id` with `generate_surrogate_key`, recency and expression tests.
- Model contracts (`contract: enforced`, primary keys) on `dim_date`, `fct_electricity_daily`,
  `fct_bus_network_daily`, `agg_model_bias_by_station` and `fct_weather_episodes`.
- dbt unit tests: European AQI band, Haversine distance and event revisions, episode grouping.


- dbt marts by domain: `fct_weather_daily` (AEMET and SOCIB observations next to the Open-Meteo model on common
  columns), `fct_sea_conditions_hourly`, `fct_electricity_daily` (renewable share and net import through the link
  with the mainland), `fct_bus_network_daily`, `source_health` (last run, failure rate, data age per source) and
  `dim_date`.
- `dbt source freshness` per connector: silver is declared once per connector (same table, `filter`) with its own
  threshold (AEMET: 5 days, IGN: none). The DAG runs it before the build, as warnings only.
- Custom generic dbt tests `unique_combination` (model grain) and `value_between`, plus `relationships` to
  `dim_sources`.
- `make dbt-full-refresh`.

### Changed

- `dbt-core` pinned to 1.12.6 in the image and CI: `dbt-postgres` accepts `dbt-core>=1.8.0rc1`, and that
  pre-release marker let pip install a beta.


- dbt project in three layers: `staging` (one view per connector built by the `staging_observations` macro),
  `intermediate` (`int_weather__daily`) and `marts` grouped by domain. Mart names Grafana reads are unchanged.
- `fct_observations` is incremental (merge on silver's `updated_at`, post-hook removes values that became missing)
  and `agg_daily_metrics` is incremental (delete+insert of the series-days touched since the last build).
- Index on `silver.observations (updated_at)` for the incremental watermark.

### Upgrade

- Run `make dbt-full-refresh` once: the existing gold tables do not have the columns the incremental models use.

## [0.2.4] - 2026-10-25

Two weather sources: sea conditions from Open-Meteo Marine and the official AEMET stations.

### Added

- Open-Meteo Marine connector: hourly wave height, period and direction, swell, sea surface temperature, currents
  and sea level (model data) at 8 sea points around Mallorca. A subclass of the Open-Meteo connector that only
  changes the queried points, since the region's locations are inland.
- Grafana: wave layer on the map (colour and label by wave height); the other marine metrics are in the selector.
- AEMET connector: daily climatological values (temperature, rain, humidity, wind, sunshine, pressure) of the 33
  official stations in Mallorca. Handles AEMET's two-step API, ISO-8859-15 data, decimal commas and its limits
  (6 months and 25 stations per request). Needs `AEMET_API_KEY` in `.env`; the E2E runs it when the repository
  has the `AEMET_API_KEY` secret.
- `lag_days` in `connector.yaml` for sources that publish late (AEMET: 3): the window ends that many days before
  yesterday, so `days: 1` asks for the last published day and catch-up never marks an unpublished day as loaded.
- Grafana: AEMET stations on the map with the last published day.

### Changed

- `OpenMeteoConnector.locations()` hook so subclasses can query their own points.
- The default connector selection (DAG param and CLI) skips connectors whose API key is not set, instead of
  failing the run; asking for one explicitly still fails fast naming the missing variable.

## [0.2.3] - 2026-10-24

Fifth connector (EMT Palma buses), a pipeline that survives a source outage and recovers the missed days, and
one Grafana dashboard for every source.

### Added

- EMT Palma connector: the static GTFS of Palma's city buses turned into a daily series per stop (scheduled
  departures and lines served), resolving each day's services from the calendar and its holiday exceptions and
  expanding headway-based trips (`frequencies.txt`). The zip lands untouched in bronze with its SHA-256.
- `HttpClient.get_bytes` for binary downloads.
- `dim_sources` dbt seed (label and kind per source) and a test that every source in silver has a row.
- Catch-up: each run extends its window back to the day after the connector's last successful run (up to
  `catch_up_days`, 28 for SOCIB), so the days lost while a source was down are recovered by its next run. DAG
  param `catch_up` and CLI flag `--no-catch-up` to turn it off.
- Failed runs record the exception type in `ops.ingestion_runs.error` (`ConnectTimeout: ...`), so an upstream
  outage can be told from a bug.

### Changed

- Grafana: one dashboard instead of a panel per source, filtered by a multi-select **source** selector (plus
  metric and entity): stats on top, then the map, four charts (metric by source and by entity, Balearic
  electricity, daily quality per source) and a table with every time series. Run and quality-rule tables move to
  a collapsed row. Clearer map symbols: air-quality dots in EAQI colours, thermometers for SOCIB stations, ripples
  sized and coloured by magnitude for earthquakes and a heatmap of EMT bus service.
- A failing source no longer stops the pipeline: `dbt_build` runs with `trigger_rule=all_done` and rebuilds gold
  with whatever loaded. Ingest tasks retry 3 times with exponential backoff (2, 4, 8 min; `MDP_TASK_RETRIES`).
- HTTP client: 10 s connect timeout (fail fast on an unreachable host) and 60 s read timeout, longer backoff.
- E2E: a connector that fails because its API is down (connection errors, timeouts, 5xx) is reported as a GitHub
  warning instead of failing the job; any other error still fails it. Idempotency is checked per source.

## [0.2.2] - 2026-10-24

Fourth connector and the first event source: earthquakes located by the IGN.

### Added

- IGN connector: earthquakes located by the Instituto Geográfico Nacional around Mallorca (region bbox + 1°),
  read from the EMSC FDSN event service (standard API, no key). The IGN's own catalogue is a web form and its
  GeoJSON feed only covers 30 days. Events located by other agencies stay in bronze only.
- Event sources: datasets with `frequency: event` get no gaps rule, and a window without events is a valid run
  with 0 rows (the empty response still lands in bronze). Time-series sources still fail when they return nothing.
- `gold.fct_earthquakes`: one row per earthquake with magnitude, depth and distance to Palma, using the latest
  ingested solution when an agency revises an event.
- Grafana: earthquakes as a layer of the map (star size by magnitude) and a table of every loaded earthquake.
- E2E runs the IGN connector and checks that event sources finish successfully even with no rows.

### Changed

- Event sources are left out of `dim_locations` and `agg_daily_metrics`, which describe time series.
- The "Fuentes activas" stat counts sources with a successful run instead of sources with locations.

## [0.2.1] - 2026-10-24

Third connector: real observations from SOCIB, and a map with every georeferenced source.

### Added

- SOCIB connector: real observations from 3 weather stations and the Bahía de Palma buoy via THREDDS NCSS (CSV,
  no API key). Raw 1-10 minute samples land in bronze; `normalize` aggregates them to hourly values using only
  samples the SOCIB QC marks as good. Metric names and units match Open-Meteo for station-vs-model comparison.
- `source_qc` quality rule: rows a connector labels `suspect` from the source's own QC keep that label and are
  counted in `quality.check_results`.
- `RawPayload.partition` (one bronze object per station/partition within a dataset) and `HttpClient.get_text`
  for non-JSON responses.
- Grafana: station (SOCIB ParcBit) vs model (Open-Meteo Palma) chart and latest SOCIB readings table.
- Grafana map with one layer per georeferenced source: Open-Meteo points coloured by EAQI and SOCIB stations
  with their latest temperature, humidity and wind. REData stays off the map (system-wide, not a point).

### Fixed

- Map labels were unreadable (yellow on yellow) and coordinates showed float noise from `avg()`
  (`39.4983999999987`); `dim_locations` now rounds them to 6 decimals.

## [0.2.0] - 2026-10-24

Second connector: electricity of the Balearic system from Red Eléctrica.

### Added

- REData connector (Red Eléctrica, Balearic electric system): hourly electricity demand (28-day request
  chunks, the API rejects hourly ranges of one calendar month or more), daily generation
  mix by technology and daily CO2 emissions and intensity. Series are mapped to metrics in `connector.yaml`;
  unmapped series are logged instead of silently dropped.
- Per-dataset `frequency` in `connector.yaml`: the gaps rule checks each group of metrics against its own
  sampling frequency, so one connector can mix hourly and daily datasets.
- `TimeWindow.split(max_days)` to page APIs that limit the date range per request.
- Grafana: electricity row with hourly demand, daily generation mix and CO2 intensity.
- E2E runs every connector and checks that each one loaded data.

### Fixed

- `No module named core.cli` after switching git branches: per-folder bind mounts kept pointing at folders
  git had deleted and recreated. Compose now mounts the whole checkout read-only and Airflow reads the DAGs
  from `/opt/project/dags`.

## [0.1.0] - 2026-10-24

First release: the platform core with one connector working end to end.

### Added

- Platform core: connector contract (`BaseConnector`, `connector.yaml`), auto-discovery registry,
  HTTP client with retries, region definitions (`config/regions/mallorca.yaml`).
- Bronze layer on MinIO (S3) with deterministic keys and bucket versioning: raw responses are never lost.
- Silver layer with PySpark 4.2: common schema, Parquet lake on S3A and idempotent upsert into PostgreSQL.
- Reusable quality rules: not-null, range, duplicates and gaps, with results in `quality.check_results`.
- Run audit table `ops.ingestion_runs`.
- Open-Meteo connector (air quality + weather, 6 Mallorca locations, 10 hourly metrics) with recorded fixtures.
- Airflow 3.3 DAG `mallorca_pipeline` with parameters and one mapped task per connector.
- dbt gold models and data tests; Grafana 13 dashboard (series, map, data quality, runs) provisioned from code.
- Local stack with Docker Compose: Airflow, PySpark, MinIO, PostgreSQL 18, dbt and Grafana; `Makefile` commands.
- CI on GitHub Actions: ruff, unit tests with PySpark, dbt build, image build and DAG integrity;
  E2E that runs the DAG twice against the real API and checks idempotency; tag-based releases with an
  image on GHCR.
- Repository settings as code (`scripts/github-setup.sh`): rulesets protecting `main` and `develop`.
- Code style: Python 3.14, ruff with every rule enabled, Google-style docstrings, gitmoji + Conventional
  Commits enforced on PR titles, pre-commit hooks.

[Unreleased]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.22.2...HEAD
[0.22.2]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.22.1...v0.22.2
[0.22.1]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.22.0...v0.22.1
[0.22.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.20.2...v0.21.0
[0.20.2]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.20.1...v0.20.2
[0.20.1]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.16.2...v0.17.0
[0.16.2]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.16.1...v0.16.2
[0.16.1]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.16.0...v0.16.1
[0.16.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.10.1...v0.11.0
[0.10.1]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.5...v0.3.0
[0.2.5]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/AlexandreColl/MallorcaDataPlatform/releases/tag/v0.1.0
