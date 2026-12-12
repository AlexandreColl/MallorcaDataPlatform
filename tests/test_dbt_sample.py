"""The warehouse sample of dbt/sample (specs/001): small, in step with the DDL and its selection, only catalogue sources
without personal data, and the same bytes when it is recorded again.

The recording test needs a warehouse: it runs with ``WAREHOUSE_INTEGRATION=1`` (CI's dbt job, or the stack's
warehouse locally) and leaves nothing behind, because it works inside a transaction that it rolls back.
"""

import csv
import gzip
import os
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.config import Settings
from core.dbt_sample import LOCAL_TIMEZONE, SAMPLE_DIR, TABLES, Slice, ddl_columns, file_name, load_selection, record
from core.warehouse import Warehouse

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 5_000_000


def read_csv(path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def sample_rows(table):
    header, *rows = read_csv(SAMPLE_DIR / file_name(table))
    return [dict(zip(header, row, strict=True)) for row in rows]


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
