"""A small recorded sample of the warehouse, for building and testing the dbt models in CI (specs/001).

``make dbt-sample`` records the rows that ``dbt/sample/selection.yml`` selects from the local warehouse: one gzipped
CSV per table that dbt reads. Each file has the columns of ``core/sql/warehouse.sql`` in its order, rows sorted by
the primary key, timestamps in UTC and a gzip header without a date, so recording the same rows again gives the same
bytes and a new recording shows up in git as the rows that changed.

The selection lists slices of ``silver.observations``: a source between two local days, optionally only some entities
or metrics. The other tables follow from the slices, as ``TABLES`` below says.

``python -m core.dbt_sample`` loads the sample into the empty warehouse of the environment (``WAREHOUSE_*``): the CI
job ``dbt build (sample)`` builds dbt on it.
"""

from __future__ import annotations

import gzip
import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, LiteralString

import yaml
from psycopg import sql

from core.config import PROJECT_ROOT, Settings
from core.warehouse import DDL_PATH, Warehouse

if TYPE_CHECKING:
    from datetime import date
    from pathlib import Path

    import psycopg

log = logging.getLogger(__name__)

SAMPLE_DIR = PROJECT_ROOT / "dbt" / "sample"
SELECTION = SAMPLE_DIR / "selection.yml"
LOCAL_TIMEZONE = "Europe/Madrid"  # the local day of the selection, as dbt's `local_timezone`

# The rows of a sliced source whose window (window_start to window_end) touches one of its slices.
_WINDOW_IN_A_SLICE: LiteralString = (
    "EXISTS (SELECT 1 FROM slice WHERE slice.source = t.source"
    " AND t.window_start <= slice.last_day AND t.window_end >= slice.first_day)"
)

# The tables dbt reads (dbt/models/staging/_sources.yml) with their primary key, which orders the rows, and which of
# their rows the sample keeps. `slice` is one row of the selection, `sampled` the observations it took.
TABLES: dict[str, tuple[tuple[str, ...], LiteralString]] = {
    "silver.observations": (("source", "entity", "metric", "ts"), "TRUE"),
    "silver.entities": (
        ("source", "entity"),
        "EXISTS (SELECT 1 FROM sampled WHERE sampled.source = t.source AND sampled.entity = t.entity)",
    ),
    # the lines of the transit networks: their entity in silver.observations is the route
    "silver.routes": (
        ("source", "route"),
        "EXISTS (SELECT 1 FROM sampled WHERE sampled.source = t.source AND sampled.entity = t.route)",
    ),
    # a correction can fill an hour that has no observation, so it is matched against the slices
    "silver.corrections": (
        ("source", "entity", "metric", "ts"),
        (
            "EXISTS (SELECT 1 FROM slice WHERE slice.source = t.source"
            " AND (slice.entities IS NULL OR t.entity = ANY (slice.entities))"
            " AND (slice.metrics IS NULL OR t.metric = ANY (slice.metrics))"
            " AND t.ts >= slice.since AND t.ts < slice.until)"
        ),
    ),
    "ops.ingestion_runs": (("run_id", "source"), _WINDOW_IN_A_SLICE),
    "quality.check_results": (("run_id", "source", "rule", "target"), _WINDOW_IN_A_SLICE),
    # the detector benchmark of the sampled sources (a few rows per run of `make evaluate`)
    "quality.anomaly_evaluations": (
        ("run_id", "source", "detector", "fault"),
        "EXISTS (SELECT 1 FROM slice WHERE slice.source = t.source)",
    ),
}


@dataclass(frozen=True)
class Slice:
    """The observations of one source between two local days, both included."""

    source: str
    first_day: date
    last_day: date
    entities: tuple[str, ...] | None = None  # None: every entity
    metrics: tuple[str, ...] | None = None  # None: every metric


def load_selection(path: Path = SELECTION) -> list[Slice]:
    """The slices of ``selection.yml``."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    slices = []
    for item in raw["observations"]:
        entities, metrics = item.get("entities"), item.get("metrics")
        slices.append(
            Slice(
                source=item["source"],
                first_day=item["from"],
                last_day=item["to"],
                entities=tuple(entities) if entities else None,
                metrics=tuple(metrics) if metrics else None,
            )
        )
    return slices


def ddl_columns(table: str) -> list[str]:
    """The columns of a table in ``core/sql/warehouse.sql``, in their order (``ADD COLUMN`` ones last)."""
    ddl = DDL_PATH.read_text(encoding="utf-8")
    body = re.search(rf"CREATE TABLE IF NOT EXISTS {re.escape(table)} \((.*?)\n\);", ddl, re.DOTALL)
    if body is None:
        msg = f"{table} is not in {DDL_PATH.name}"
        raise ValueError(msg)
    # column lines start with a lower-case name; keys, checks and comments start with upper case or `--`
    columns = re.findall(r"^\s+([a-z_][a-z0-9_]*)\s", body.group(1), re.MULTILINE)
    added = re.findall(rf"ALTER TABLE {re.escape(table)} ADD COLUMN IF NOT EXISTS ([a-z_][a-z0-9_]*)", ddl)
    return columns + [c for c in added if c not in columns]


def file_name(table: str) -> str:
    """The sample file of a table: ``silver.observations.csv.gz``."""
    return f"{table}.csv.gz"


def record(conn: psycopg.Connection, slices: list[Slice], out_dir: Path = SAMPLE_DIR) -> dict[str, int]:
    """Write the sample of every table into ``out_dir``. Returns the rows written per table.

    Runs inside the caller's transaction and leaves nothing behind: the temporary tables are dropped at the end.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    # The text form of timestamps and floats depends on the session: fix it, so the files do not depend on who records.
    conn.execute("SET LOCAL TimeZone = 'UTC'")
    conn.execute("SET LOCAL DateStyle = 'ISO, YMD'")
    conn.execute("SET LOCAL extra_float_digits = 1")
    conn.execute(
        "CREATE TEMP TABLE slice (source text, entities text[], metrics text[], first_day date, last_day date,"
        " since timestamptz, until timestamptz)"
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO slice VALUES (%(source)s, %(entities)s, %(metrics)s, %(first)s, %(last)s,"
            " %(first)s::timestamp AT TIME ZONE %(tz)s, (%(last)s::date + 1)::timestamp AT TIME ZONE %(tz)s)",
            [
                {
                    "source": s.source,
                    "entities": list(s.entities) if s.entities else None,
                    "metrics": list(s.metrics) if s.metrics else None,
                    "first": s.first_day,
                    "last": s.last_day,
                    "tz": LOCAL_TIMEZONE,
                }
                for s in slices
            ],
        )
    # DISTINCT: two slices may overlap
    conn.execute(
        """
        CREATE TEMP TABLE sampled AS
        SELECT DISTINCT o.*
        FROM slice
        INNER JOIN silver.observations AS o
            ON o.source = slice.source AND o.ts >= slice.since AND o.ts < slice.until
            AND (slice.entities IS NULL OR o.entity = ANY (slice.entities))
            AND (slice.metrics IS NULL OR o.metric = ANY (slice.metrics))
        """
    )
    rows = {}
    for table, (key, keep) in TABLES.items():
        source = sql.Identifier("sampled") if table == "silver.observations" else sql.Identifier(*table.split("."))
        query = sql.SQL("COPY (SELECT {columns} FROM {source} AS t WHERE {keep} ORDER BY {key}) TO STDOUT {options}")
        copy_sql = query.format(
            columns=sql.SQL(", ").join(sql.Identifier("t", c) for c in ddl_columns(table)),
            source=source,
            keep=sql.SQL(keep),
            key=sql.SQL(", ").join(sql.Identifier("t", c) for c in key),
            options=sql.SQL("WITH (FORMAT csv, HEADER true)"),
        )
        rows[table] = _write(conn, copy_sql, out_dir / file_name(table))
    conn.execute("DROP TABLE sampled, slice")
    return rows


def _write(conn: psycopg.Connection, copy_sql: sql.Composed, path: Path) -> int:
    """Stream a COPY into a gzip file with no date in its header (mtime 0). Returns the rows copied."""
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz,
        conn.cursor() as cur,
    ):
        with cur.copy(copy_sql) as copy:
            for chunk in copy:
                gz.write(chunk)
        return cur.rowcount


def sample_files(sample_dir: Path = SAMPLE_DIR) -> dict[str, Path]:
    """The sample file of every table."""
    return {table: sample_dir / file_name(table) for table in TABLES}


def load(conn: psycopg.Connection, sample_dir: Path = SAMPLE_DIR) -> dict[str, int]:
    """Copy the sample into its tables, inside the caller's transaction. Returns the rows loaded per table.

    The columns come from each file's header, so they do not depend on the column order of the warehouse.
    """
    rows = {}
    for table, path in sample_files(sample_dir).items():
        with gzip.open(path, "rb") as gz, conn.cursor() as cur:
            header = gz.readline().decode("utf-8").strip().split(",")
            copy_sql = sql.SQL("COPY {table} ({columns}) FROM STDIN WITH (FORMAT csv)").format(
                table=sql.Identifier(*table.split(".")),
                columns=sql.SQL(", ").join(sql.Identifier(c) for c in header),
            )
            with cur.copy(copy_sql) as copy:
                while chunk := gz.read(1 << 20):
                    copy.write(chunk)
            rows[table] = cur.rowcount
    return rows


def main() -> int:
    """Load the sample into the warehouse of the environment, which must have no observations yet."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    warehouse = Warehouse(Settings.from_env())
    warehouse.ensure_schema()
    with warehouse.connect() as conn:
        # the sample is recorded from a warehouse: loading it into one that has data would mix them
        if conn.execute("SELECT EXISTS (SELECT 1 FROM silver.observations)").fetchone() == (True,):
            log.error("%s has observations: the sample loads into an empty warehouse", warehouse.settings.warehouse_db)
            return 1
        rows = load(conn)
    for table, count in rows.items():
        log.info("%-28s %8d rows", table, count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
