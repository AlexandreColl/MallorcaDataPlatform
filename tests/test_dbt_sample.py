"""The warehouse sample of dbt/sample (specs/001): small, in step with the DDL and its selection, only catalogue sources
without personal data, the same bytes when it is recorded again, every mart built on it has rows, and building it in
two batches gives what one build from scratch gives.

The recording and loading tests need a warehouse: they run with ``WAREHOUSE_INTEGRATION=1`` (CI's dbt job, or the
stack's warehouse locally) and leave nothing behind, because they work inside a transaction that they roll back.
The tests of the marts run with ``SAMPLE_BUILD=1``, after ``dbt build`` on the sample (CI's job ``dbt build (sample)``).
The two batches are built in a database of their own, ``<WAREHOUSE_DB>_batches``, which the test creates and drops:
the warehouse user needs the CREATEDB privilege, as CI's has.
"""

import csv
import dataclasses
import gzip
import json
import os
import subprocess
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from psycopg import sql

from core.config import Settings
from core.dbt_sample import (
    LOCAL_TIMEZONE,
    SAMPLE_DIR,
    TABLES,
    Slice,
    ddl_columns,
    file_name,
    load,
    load_selection,
    record,
)
from core.warehouse import Warehouse

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 5_000_000
DBT_TARGET = Path(os.environ.get("DBT_TARGET_PATH") or ROOT / "dbt" / "target")
DBT = os.environ.get("DBT", "dbt")  # the image has it in its own venv: DBT=/opt/dbt-venv/bin/dbt

# The two batches: the second one is what silver wrote from the cutoff on. In the sample, that is a few hundred rows
# of 7 sources, many of them for hours older than the newest of the first batch, BiciPalma among them.
CUTOFF = datetime(2026, 11, 30, tzinfo=UTC)
INCREMENTALS = ("fct_observations", "agg_daily_metrics", "fct_bike_stations_hourly")
BATCH_ONE = (
    "CREATE SCHEMA batches",
    "CREATE TABLE batches.late (LIKE silver.observations)",
    """
    WITH late AS (DELETE FROM silver.observations WHERE updated_at >= %(cutoff)s RETURNING *)
    INSERT INTO batches.late SELECT * FROM late
    """,
    # what the second batch changes, as the sample has it: a value it corrects, a value it loses and a stop it moves
    """
    CREATE TABLE batches.changed AS
    (
        SELECT 'corrected' AS change, * FROM silver.observations
        WHERE source = 'bicipalma' AND metric = 'bikes_available' AND quality = 'ok'
        ORDER BY entity, ts LIMIT 1
    ) UNION ALL (
        SELECT 'lost', * FROM silver.observations
        WHERE source = 'bicipalma' AND metric = 'docks_available' AND quality = 'ok'
        ORDER BY entity DESC, ts DESC LIMIT 1
    ) UNION ALL (
        SELECT 'moved', * FROM silver.observations
        WHERE source = 'emt_palma' AND entity = (
            SELECT min(entity) FROM silver.observations WHERE source = 'emt_palma' AND lat IS NOT NULL
        )
    )
    """,
    # the hours of the corrected and the lost value were written a day earlier, out of the lookback of the incremental
    # models: only the change of the second batch can bring them back
    """
    UPDATE silver.observations AS o SET updated_at = o.updated_at - interval '1 day'
    FROM batches.changed AS c
    WHERE c.change IN ('corrected', 'lost') AND (o.source, o.entity, o.ts) = (c.source, c.entity, c.ts)
    """,
    # the first batch has another value and the stop some 110 m further north
    """
    UPDATE silver.observations AS o SET value = o.value + 3
    FROM batches.changed AS c
    WHERE c.change = 'corrected' AND (o.source, o.entity, o.metric, o.ts) = (c.source, c.entity, c.metric, c.ts)
    """,
    """
    UPDATE silver.observations AS o SET lat = o.lat + 0.001
    FROM batches.changed AS c
    WHERE c.change = 'moved' AND (o.source, o.entity, o.metric, o.ts) = (c.source, c.entity, c.metric, c.ts)
    """,
)
# The late rows arrive, the corrected value and the stop's position come back and the lost value becomes missing, with
# a newer updated_at, as the pipeline's upsert writes them.
BATCH_TWO = (
    "INSERT INTO silver.observations SELECT * FROM batches.late",
    """
    UPDATE silver.observations AS o SET value = c.value, lat = c.lat, updated_at = now()
    FROM batches.changed AS c
    WHERE c.change IN ('corrected', 'moved')
        AND (o.source, o.entity, o.metric, o.ts) = (c.source, c.entity, c.metric, c.ts)
    """,
    """
    UPDATE silver.observations AS o SET value = NULL, quality = 'missing', updated_at = now()
    FROM batches.changed AS c
    WHERE c.change = 'lost' AND (o.source, o.entity, o.metric, o.ts) = (c.source, c.entity, c.metric, c.ts)
    """,
)


def read_csv(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def sample_rows(table):
    header, *rows = read_csv(SAMPLE_DIR / file_name(table))
    return [dict(zip(header, row, strict=True)) for row in rows]


def built_marts(run_results, manifest):
    """The marts a dbt build built, as (schema, table) by unique id, except those whose YAML says they may be empty."""
    built = {result["unique_id"] for result in run_results["results"] if result["status"] == "success"}
    marts = {}
    for unique_id in sorted(built):
        node = manifest["nodes"].get(unique_id)
        if node is None or node["resource_type"] != "model" or node["fqn"][1] != "marts":
            continue
        if "may_be_empty" not in {**node.get("meta", {}), **node["config"].get("meta", {})}:
            marts[unique_id] = (node["schema"], node["alias"])
    return marts


def run_dbt(*args, database, target):
    """Run dbt on the project against another database of the warehouse server, writing into ``target``."""
    subprocess.run(  # noqa: S603 - dbt with the test's own arguments
        [DBT, *args, "--profiles-dir", ".", "--target-path", str(target), "--log-path", str(target / "logs")],
        cwd=ROOT / "dbt",
        env={**os.environ, "WAREHOUSE_DB": database, "DBT_TARGET": "prod"},  # prod is the target that reads it
        check=True,
    )


def rows_in_one_only(conn, table, schema, other):
    """How many rows of a table only one of two schemas has.

    Doubles are compared to 9 decimals: the sum behind an average depends on the order in which it reads the rows.
    """
    columns = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns"
        " WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
        (schema, table),
    ).fetchall()
    projection = sql.SQL(", ").join(
        sql.SQL("round({}::numeric, 9)").format(sql.Identifier(name))
        if kind == "double precision"
        else sql.Identifier(name)
        for name, kind in columns
    )
    query = sql.SQL(
        "SELECT count(*) FROM ((SELECT {p} FROM {a} EXCEPT ALL SELECT {p} FROM {b})"
        " UNION ALL (SELECT {p} FROM {b} EXCEPT ALL SELECT {p} FROM {a})) AS d"
    ).format(p=projection, a=sql.Identifier(schema, table), b=sql.Identifier(other, table))
    return conn.execute(query).fetchone()[0]


@pytest.fixture
def batches():
    """A database of its own on the warehouse server, dropped at the end: the settings that reach it."""
    settings = Settings.from_env()
    batches = dataclasses.replace(settings, warehouse_db=f"{settings.warehouse_db}_batches")
    name = sql.Identifier(batches.warehouse_db)
    with Warehouse(settings).connect() as conn:
        conn.autocommit = True
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))
    yield batches
    with Warehouse(settings).connect() as conn:
        conn.autocommit = True
        conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


@pytest.mark.spec("001/C4")
def test_the_sample_takes_less_than_5_mb():
    assert sum((SAMPLE_DIR / file_name(table)).stat().st_size for table in TABLES) < MAX_BYTES


@pytest.mark.spec("001/C4")
@pytest.mark.parametrize("table", TABLES)
def test_the_sample_has_the_columns_of_the_warehouse(table):
    header = read_csv(SAMPLE_DIR / file_name(table))[0]
    assert header == ddl_columns(table)


@pytest.mark.spec("001/C4")
def test_the_sample_only_holds_catalogue_sources_without_personal_data():
    with (ROOT / "dbt" / "seeds" / "dim_sources.csv").open(encoding="utf-8", newline="") as f:
        catalogue = {row["source"]: row["personal_data"] for row in csv.DictReader(f)}
    sampled = {row["source"] for table in TABLES for row in sample_rows(table)}

    assert sampled <= catalogue.keys()
    assert {catalogue[source] for source in sampled} == {"false"}


@pytest.mark.spec("001/C3")
def test_every_slice_of_the_selection_is_in_the_sample():
    # a slice without rows is a selection changed without recording again, or a source that lost its data
    local = ZoneInfo(LOCAL_TIMEZONE)
    days = defaultdict(set)
    for row in sample_rows("silver.observations"):
        day = datetime.fromisoformat(row["ts"]).astimezone(local).date()
        days[row["source"], row["entity"]].add(day)

    empty = [
        s
        for s in load_selection()
        if not any(
            s.first_day <= day <= s.last_day
            for (source, entity), entity_days in days.items()
            if source == s.source and (s.entities is None or entity in s.entities)
            for day in entity_days
        )
    ]
    assert empty == []


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("WAREHOUSE_INTEGRATION") != "1", reason="needs WAREHOUSE_INTEGRATION=1")
@pytest.mark.spec("001/C3")
def test_recording_the_same_rows_twice_gives_the_same_bytes(tmp_path):
    source = "test_dbt_sample"
    # the night of the spring clock change: local midnight, 1:00 and 3:00 of 2026-03-29, then the next day
    hours = [datetime(2026, 3, 28, 23, tzinfo=UTC), datetime(2026, 3, 29, 0, tzinfo=UTC)]
    hours += [datetime(2026, 3, 29, 1, tzinfo=UTC), datetime(2026, 3, 29, 22, tzinfo=UTC)]
    rows = [
        (source, "palma", "temperature_2m", ts, 12.5 + i / 3, "°C", "ok", 39.57, 2.65) for i, ts in enumerate(hours)
    ]
    insert = (
        "INSERT INTO silver.observations (source, entity, metric, ts, value, unit, quality, lat, lon, run_id,"
        " ingested_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'run1', %s, %s)"
    )
    loaded = datetime(2026, 3, 30, 6, 0, 0, 123456, tzinfo=UTC)

    warehouse = Warehouse(Settings.from_env())
    warehouse.ensure_schema()
    with warehouse.connect() as conn:
        conn.execute(
            "INSERT INTO silver.entities (source, entity, name, run_id) VALUES (%s, 'palma', 'Palma', 'run1')",
            (source,),
        )
        conn.execute(
            "INSERT INTO ops.ingestion_runs (run_id, source, region, window_start, window_end, status)"
            " VALUES ('run1', %s, 'mallorca', '2026-03-29', '2026-03-29', 'success')",
            (source,),
        )
        with conn.cursor() as cur:
            cur.executemany(insert, [(*row, loaded, loaded) for row in rows])
        selection = [Slice(source, date(2026, 3, 29), date(2026, 3, 29))]
        record(conn, selection, tmp_path / "first")

        # the same rows written in the other order, read by a session that prints times in another zone
        conn.execute("DELETE FROM silver.observations WHERE source = %s", (source,))
        with conn.cursor() as cur:
            cur.executemany(insert, [(*row, loaded, loaded) for row in reversed(rows)])
        conn.execute("SET TIME ZONE 'Pacific/Auckland'")
        record(conn, selection, tmp_path / "second")
        conn.rollback()

    for table in TABLES:
        assert (tmp_path / "first" / file_name(table)).read_bytes() == (
            tmp_path / "second" / file_name(table)
        ).read_bytes(), table
    observations = read_csv(tmp_path / "first" / file_name("silver.observations"))[1:]
    assert [row[3] for row in observations] == [
        "2026-03-28 23:00:00+00",
        "2026-03-29 00:00:00+00",
        "2026-03-29 01:00:00+00",
    ]  # the local day 2026-03-29 had 23 hours: the next midnight is not in it
    assert len(read_csv(tmp_path / "first" / file_name("silver.entities"))) == 2
    assert len(read_csv(tmp_path / "first" / file_name("ops.ingestion_runs"))) == 2


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("WAREHOUSE_INTEGRATION") != "1", reason="needs WAREHOUSE_INTEGRATION=1")
@pytest.mark.spec("001/C1")
def test_the_loaded_sample_is_the_recorded_one(tmp_path):
    # what CI builds dbt on: loading the sample and recording it again gives the same files
    warehouse = Warehouse(Settings.from_env())
    warehouse.ensure_schema()
    with warehouse.connect() as conn:
        if conn.execute("SELECT EXISTS (SELECT 1 FROM silver.observations)").fetchone() == (True,):
            pytest.skip("needs a warehouse without observations, like CI's")
        loaded = load(conn)
        recorded = record(conn, load_selection(), tmp_path)
        conn.rollback()

    assert loaded == recorded
    for table in TABLES:
        assert (tmp_path / file_name(table)).read_bytes() == (SAMPLE_DIR / file_name(table)).read_bytes(), table


@pytest.mark.spec("001/C2")
def test_the_marts_checked_are_the_built_ones_that_may_not_be_empty():
    def node(fqn, meta=None, config_meta=None):
        return {
            "resource_type": "model",
            "fqn": ["mallorca", *fqn],
            "schema": "gold",
            "alias": fqn[-1],
            "meta": meta or {},
            "config": {"meta": config_meta or {}},
        }

    manifest = {
        "nodes": {
            "model.mallorca.fct_a": node(["marts", "weather", "fct_a"]),
            "model.mallorca.fct_b": node(["marts", "weather", "fct_b"]),
            "model.mallorca.fct_c": node(["marts", "marine", "fct_c"], config_meta={"may_be_empty": "rare events"}),
            "model.mallorca.fct_d": node(["marts", "marine", "fct_d"], meta={"may_be_empty": "rare events"}),
            "model.mallorca.stg_e": node(["staging", "stg_e"]),
            "seed.mallorca.dim_f": {**node(["dim_f"]), "resource_type": "seed"},
        }
    }
    run_results = {
        "results": [
            {"unique_id": "model.mallorca.fct_a", "status": "success"},
            {"unique_id": "model.mallorca.fct_b", "status": "skipped"},
            {"unique_id": "model.mallorca.fct_c", "status": "success"},
            {"unique_id": "model.mallorca.fct_d", "status": "success"},
            {"unique_id": "model.mallorca.stg_e", "status": "success"},
            {"unique_id": "seed.mallorca.dim_f", "status": "success"},
            {"unique_id": "test.mallorca.not_null_fct_a_ts", "status": "pass"},
        ]
    }

    assert built_marts(run_results, manifest) == {"model.mallorca.fct_a": ("gold", "fct_a")}


@pytest.mark.skipif(os.environ.get("SAMPLE_BUILD") != "1", reason="needs SAMPLE_BUILD=1, after dbt build on the sample")
@pytest.mark.spec("001/C2")
def test_every_mart_built_on_the_sample_has_rows():
    run_results = json.loads((DBT_TARGET / "run_results.json").read_text(encoding="utf-8"))
    manifest = json.loads((DBT_TARGET / "manifest.json").read_text(encoding="utf-8"))
    marts = built_marts(run_results, manifest)
    if not marts:
        pytest.skip("the build built no mart (slim CI on a change outside the marts)")

    has_rows = sql.SQL("SELECT EXISTS (SELECT 1 FROM {})")
    with Warehouse(Settings.from_env()).connect() as conn:
        empty = [
            unique_id
            for unique_id, (schema, table) in marts.items()
            if conn.execute(has_rows.format(sql.Identifier(schema, table))).fetchone() == (False,)
        ]
    # a mart that can be empty with the sample says why in its YAML: config: {meta: {may_be_empty: "<reason>"}}
    assert empty == [], f"{len(empty)} of {len(marts)} marts built on the sample are empty"


@pytest.mark.skipif(os.environ.get("SAMPLE_BUILD") != "1", reason="needs SAMPLE_BUILD=1, after dbt build on the sample")
@pytest.mark.spec("001/C5", "001/C6")
def test_building_the_sample_in_two_batches_gives_what_one_build_from_scratch_gives(batches, tmp_path):
    lineage = [*(f"+{model}" for model in INCREMENTALS), "+snap_locations"]
    build = ["build", "--select", *lineage, "--exclude-resource-type", "test", "--exclude-resource-type", "unit_test"]
    warehouse = Warehouse(batches)
    warehouse.ensure_schema()
    with warehouse.connect() as conn:
        conn.autocommit = True  # each step is committed before dbt reads it
        load(conn)
        for statement in BATCH_ONE:
            conn.execute(statement, {"cutoff": CUTOFF})
        late = conn.execute(
            "SELECT count(DISTINCT source), count(*) FILTER (WHERE source = 'bicipalma'),"
            " count(*) FILTER (WHERE ts < (SELECT max(ts) FROM silver.observations)) FROM batches.late"
        ).fetchone()
        changes = conn.execute("SELECT DISTINCT change FROM batches.changed ORDER BY change").fetchall()
        run_dbt(*build, database=batches.warehouse_db, target=tmp_path)

        for statement in BATCH_TWO:
            conn.execute(statement)
        run_dbt(*build, database=batches.warehouse_db, target=tmp_path)
        run_dbt("test", "--select", "snap_locations", database=batches.warehouse_db, target=tmp_path)  # C6

        # the incremental models as the two batches left them, then built again from scratch
        for model in INCREMENTALS:
            conn.execute(
                sql.SQL("CREATE TABLE {} AS TABLE {}").format(
                    sql.Identifier("batches", model), sql.Identifier("gold", model)
                )
            )
        run_dbt("run", "--full-refresh", "--select", *INCREMENTALS, database=batches.warehouse_db, target=tmp_path)
        differences = {model: rows_in_one_only(conn, model, "batches", "gold") for model in INCREMENTALS}
        versions = conn.execute(
            "SELECT lat, dbt_valid_to IS NULL FROM snapshots.snap_locations WHERE source = 'emt_palma'"
            " AND entity = (SELECT DISTINCT entity FROM batches.changed WHERE change = 'moved') ORDER BY dbt_valid_from"
        ).fetchall()

    # the second batch has what C5 asks for: late rows of several sources, BiciPalma among them, and the three changes
    sources, bike_rows, older_hours = late
    assert sources >= 3
    assert bike_rows > 0
    assert older_hours > 0
    assert changes == [("corrected",), ("lost",), ("moved",)]
    assert differences == dict.fromkeys(INCREMENTALS, 0)
    # the moved stop: its first position closed, the second one current
    assert [current for _, current in versions] == [False, True]
    assert versions[0][0] - versions[1][0] == pytest.approx(0.001)
