#!/usr/bin/env bash
# End-to-end check against a running stack (`docker compose up -d`):
#   1. wait for Airflow, 2. trigger the DAG, 3. assert rows in silver and gold,
#   4. trigger the same window again and assert nothing was duplicated.
set -euo pipefail

COMPOSE=${COMPOSE:-docker compose}
DAG_ID=mallorca_pipeline
CONNECTORS="open_meteo open_meteo_marine redata socib redmar noaa_oisst ign emt_palma ctm dataestur water_reserves
  eea_air_quality ine_population ine_tourist_housing sepe_unemployment nayade ibestat_iph"
# AEMET needs an API key: it joins the E2E only when .env has one (in CI, the AEMET_API_KEY repository secret).
if grep -Eq '^AEMET_API_KEY=.+' .env 2>/dev/null; then CONNECTORS+=" aemet aemet_warnings"; fi
# Connectors whose source refuses this machine (e2e.yml: NOAA blocks the GitHub runners). Space-separated.
SKIP_CONNECTORS=${SKIP_CONNECTORS:-}
connectors_json=""
for connector in $CONNECTORS; do
  if [[ " $SKIP_CONNECTORS " == *" $connector "* ]]; then echo "skipping $connector (SKIP_CONNECTORS)"; continue; fi
  connectors_json+="${connectors_json:+, }\"$connector\""
done
# only_missing false: the second run must load the same window again, to prove it duplicates nothing.
CONF=${CONF:-"{\"connectors\": [$connectors_json], \"days\": 1, \"region\": \"mallorca\", \"only_missing\": false}"}
# Per DAG run. 18 connectors take ~15 min on a CI runner, plus a few more when an upstream is down and its task
# spends its retries and backoff before it is skipped as unavailable.
TIMEOUT=${TIMEOUT:-1500}
# Connectors with `frequency: event`: a 1-day window usually has no events, so they must succeed, not load rows.
EVENT_SOURCES=${EVENT_SOURCES:-ign aemet_warnings}

sql() { $COMPOSE exec -T postgres psql -U postgres -d "$1" -tAc "$2"; }

dump_logs() {
  echo "::group::scheduler logs"
  $COMPOSE logs --tail 200 airflow-scheduler || true
  echo "::endgroup::"
  echo "::group::task logs"
  $COMPOSE exec -T airflow-scheduler bash -c \
    'find /opt/airflow/logs -path "*dag_id=*" -name "*.log" -print -exec tail -n 80 {} \;' || true
  echo "::endgroup::"
}
trap 'dump_logs' ERR

wait_for() {
  local what=$1 cmd=$2 deadline=$((SECONDS + TIMEOUT))
  echo "waiting for $what..."
  until eval "$cmd" >/dev/null 2>&1; do
    if (( SECONDS > deadline )); then echo "timeout waiting for $what"; return 1; fi
    sleep 5
  done
}

wait_for "scheduler health" "$COMPOSE exec -T airflow-scheduler curl -sf http://localhost:8974/health"
wait_for "DAG to be parsed" \
  "sql airflow \"select 1 from dag where dag_id='$DAG_ID'\" | grep -q 1"

# The DAG runs one at a time (max_active_runs=1): a run left by an interrupted E2E would hold the new one queued
# until the timeout.
active=$(sql airflow "select string_agg(run_id, ' ') from dag_run where dag_id='$DAG_ID' and state in ('queued', 'running')")
if [[ -n "$active" ]]; then
  echo "DAG runs still active: $active. Wait for them or mark them failed in Airflow, then rerun the E2E."
  exit 1
fi

# The live poller (ADR 0026): one poll of the live sources keeps their snapshots in bronze. BiciPalma is not in the
# DAG runs below: their window (yesterday) is before its first snapshot, so the pipeline skips it without a run.
if poll=$($COMPOSE exec -T airflow-scheduler python -m core.cli poll 2>/dev/null) && grep -q station_status <<<"$poll"; then
  echo "live poll: $poll"
else
  echo "::warning title=Upstream outage::the live poll of bicipalma kept no snapshot: ${poll:0:300}"
fi

run_dag() {
  local run_id=$1
  $COMPOSE exec -T airflow-scheduler airflow dags trigger "$DAG_ID" --run-id "$run_id" --conf "$CONF"
  local deadline=$((SECONDS + TIMEOUT)) state=""
  while (( SECONDS < deadline )); do
    state=$(sql airflow "select state from dag_run where dag_id='$DAG_ID' and run_id='$run_id'")
    echo "  $run_id: ${state:-queued}"
    case "$state" in
      success) return 0 ;;
      failed)
        # The watcher task fails the run when any task failed: say which ones, and what each connector recorded.
        echo "DAG run $run_id failed in: $(sql airflow "select string_agg(distinct task_id, ' ') from task_instance where dag_id='$DAG_ID' and run_id='$run_id' and state='failed'")"
        check_runs "$run_id" || true
        return 1 ;;
    esac
    sleep 10
  done
  echo "timeout waiting for $run_id"; return 1
}

suffix=$(date +%s)
sources=$(grep -o '"connectors": *\[[^]]*\]' <<<"$CONF" | grep -o '"[a-z_]*"' | tr -d '"' | grep -v connectors)

# A connector may fail only because its upstream API is down (connection errors, timeouts, 5xx) or has stopped
# publishing (SourceNotUpdatedError: its data ends before the window): the pipeline records it as `unavailable`
# (older runs as `failed` with one of these errors). That is a warning, because the DAG keeps
# going without it and its next run catches up the missed days. Any other error (a bug, an API that changed its
# format) fails the E2E.
UPSTREAM_ERRORS='^(ConnectTimeout|ConnectionError|ReadTimeout|Timeout|SSLError|ChunkedEncodingError|RetryError|HTTPError: 5[0-9][0-9]|SourceNotUpdatedError)'
succeeded=""
check_runs() {
  local run_id=$1 source status error
  succeeded=""
  for source in $sources; do
    status=$(sql warehouse "select status from ops.ingestion_runs where run_id = '$run_id' and source = '$source'")
    if [[ "$status" == success ]]; then
      succeeded+=" $source"
      continue
    fi
    error=$(sql warehouse "select coalesce(error, '') from ops.ingestion_runs where run_id = '$run_id' and source = '$source'")
    if [[ "$status" == unavailable ]] || { [[ "$status" == failed ]] && grep -Eq "$UPSTREAM_ERRORS" <<<"$error"; }; then
      echo "::warning title=Upstream outage::$source unavailable in $run_id: ${error:0:300}"
    else
      echo "connector $source in $run_id: status=${status:-missing} ${error:0:500}"
      return 1
    fi
  done
  [[ -n "$succeeded" ]] || { echo "no connector succeeded in $run_id"; return 1; }
}

run_dag "e2e_first_$suffix"
check_runs "e2e_first_$suffix"
first_ok=$succeeded

# dbt records its own builds, which the Grafana alerts read: this one was complete and without failures.
dbt_run=$(sql warehouse "select full_build and succeeded from ops.dbt_runs order by finished_at desc limit 1")
[[ "$dbt_run" == t ]] || { echo "ops.dbt_runs: last build complete and correct = ${dbt_run:-no row}"; false; }
# One day of data is too little for most detectors to flag anything: the count is shown, not required.
echo "anomalies by detector: $(sql warehouse "select coalesce(string_agg(detector || '=' || n, ' '), 'none') from (select detector, count(*) as n from silver.anomalies group by 1 order by 1) as a")"
gold_1=$(sql warehouse "select count(*) from gold.fct_observations")
checks=$(sql warehouse "select count(*) from quality.check_results")
echo "gold=$gold_1 quality_checks=$checks succeeded:$first_ok"
(( gold_1 > 0 && checks > 0 )) || { echo "expected data in gold and quality results"; false; }
if [[ " $first_ok " == *" open_meteo "* ]]; then
  aqi=$(sql warehouse "select count(*) from gold.air_quality_hourly")
  (( aqi > 0 )) || { echo "open_meteo loaded but gold.air_quality_hourly is empty"; false; }
fi
declare -A silver_1
for source in $first_ok; do
  rows=$(sql warehouse "select count(*) from gold.fct_observations where source = '$source'")
  silver_1[$source]=$(sql warehouse "select count(*) from silver.observations where source = '$source'")
  echo "  $source: $rows rows in gold"
  # Event sources usually have no events in one day: succeeding is enough.
  if [[ " $EVENT_SOURCES " != *" $source "* ]]; then
    (( rows > 0 )) || { echo "connector $source loaded no data"; false; }
  fi
done

run_dag "e2e_second_$suffix"
check_runs "e2e_second_$suffix"
for source in $first_ok; do
  [[ " $succeeded " == *" $source "* ]] || continue  # down in the second run: nothing to compare
  rows=$(sql warehouse "select count(*) from silver.observations where source = '$source'")
  echo "  $source: silver ${silver_1[$source]} -> $rows after rerun"
  [[ "$rows" == "${silver_1[$source]}" ]] || { echo "rerun duplicated $source rows"; false; }
done

versions=$($COMPOSE exec -T airflow-scheduler python - <<'PY'
from core.config import Settings
from core.storage import s3_client
s = Settings.from_env()
resp = s3_client(s).list_object_versions(Bucket=s.bronze_bucket)
print(len(resp.get("Versions", [])))
PY
)
echo "bronze object versions=$versions (raw responses kept across reruns)"

# The REST API serves what the pipeline loaded.
wait_for "REST API" "curl -sf http://localhost:${API_PORT:-8000}/v1/health"
api_source=$(for s in $first_ok; do [[ " $EVENT_SOURCES " == *" $s "* ]] || { echo "$s"; break; }; done)
api_rows=$(curl -sf "http://localhost:${API_PORT:-8000}/v1/observations?source=$api_source&start=2000-01-01T00:00:00Z&limit=5" | grep -o "\"source\":\"$api_source\"" | wc -l)
echo "REST API: /v1/health ok, $api_rows $api_source observations on the first page"
(( api_rows > 0 )) || { echo "REST API returned no observations"; false; }

# The export gives the same values as a file: a header and one line per value (the default window, 7 days).
api=http://localhost:${API_PORT:-8000}/v1
export_headers=$(mktemp)
export_lines=$(curl -sf -D "$export_headers" "$api/observations/export?source=$api_source&format=csv" | wc -l)
export_total=$(grep -i '^x-total-count:' "$export_headers" | tr -dc '0-9')
rm -f "$export_headers"
echo "REST API: export of $api_source with $export_total values in $export_lines lines"
(( export_total > 0 && export_lines == export_total + 1 )) || { echo "the CSV export does not match its count"; false; }
parquet=$(mktemp)
curl -sf -o "$parquet" "$api/observations/export?source=$api_source&format=parquet"
[[ "$(head -c 4 "$parquet")" == PAR1 ]] || { echo "the Parquet export is not a Parquet file"; false; }
rm -f "$parquet"

# A mart rebuilt once a day is answered from the cache once it has been asked for. Each of the API's two workers
# keeps its own cache, so a few requests are made and at least one must be a hit.
cache=$(for _ in 1 2 3 4 5 6; do curl -sf -o /dev/null -D - "$api/climate/monthly" | grep -i '^x-cache:' | tr -d '\r' | cut -d' ' -f2; done | tr '\n' ' ')
echo "REST API: /v1/climate/monthly cache $cache"
[[ "$cache" == *HIT* ]] || { echo "the monthly marts are not cached"; false; }

# The catalogue's texts come in the language asked for (ADR 0024): the dbt seed of translations is loaded and the API
# picks it from Accept-Language, with Spanish when none is asked for.
language_of() {
  curl -sf -D - -o /dev/null ${1:+-H "Accept-Language: $1"} "$api/sources/ctm" | grep -i '^content-language:' | tr -d '\r' | cut -d' ' -f2
}
ctm_label() { curl -sf ${1:+-H "Accept-Language: $1"} "$api/sources/ctm" | grep -o '"label":"[^"]*"'; }
echo "REST API: CTM is $(ctm_label ca) in $(language_of ca-ES,ca\;q=0.9), $(ctm_label) in $(language_of)"
[[ "$(language_of ca-ES,ca\;q=0.9)" == ca && "$(ctm_label ca)" == *interurbans* ]] || { echo "the catalogue is not in Catalan"; false; }
[[ "$(language_of)" == es && "$(ctm_label)" == *interurbanos* ]] || { echo "the catalogue is not in Spanish by default"; false; }

# The web serves every page in each language: nginx answers the language paths with the single-page app.
web=http://localhost:${WEB_PORT:-3002}
wait_for "web" "curl -sf $web/healthz"
for path in /es/ /ca/movilidad /en/tiempo-y-entorno /operacion; do
  status=$(curl -s -o /dev/null -w '%{http_code}' "$web$path")
  [[ "$status" == 200 ]] || { echo "the web answered $status for $path"; false; }
done
echo "web: /es/, /ca/movilidad, /en/tiempo-y-entorno and /operacion answer 200"

echo "E2E OK: data in bronze/silver/gold, reruns are idempotent, the REST API serves, exports and caches them in each language, and the web serves every language"
