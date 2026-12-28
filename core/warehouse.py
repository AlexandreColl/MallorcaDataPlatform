"""PostgreSQL warehouse access: DDL, idempotent upserts and audit tables."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

import psycopg
from psycopg import sql

from core.models import COMPARED, KEY, TimeWindow

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import date

    from core.config import Settings
    from core.models import Entity, Route
    from core.quality.rules import RuleResult

DDL_PATH = Path(__file__).parent / "sql" / "warehouse.sql"

SILVER_COLUMNS = (*KEY, *COMPARED, "run_id", "ingested_at")

# The status of a run in ops.ingestion_runs. `failed` is our side (to fix), `unavailable` a source that was down (it
# recovers by itself, ADR 0022). tests/test_run_statuses.py keeps the SQL CHECK, dbt, the API and Grafana in step.
RunStatus = Literal["running", "success", "failed", "unavailable"]
RUN_STATUSES: tuple[RunStatus, ...] = get_args(RunStatus)

# A run still `running` this long after it started will never finish: far longer than any run or backfill chunk takes.
ABANDONED_AFTER = timedelta(hours=12)
INTERRUPTED_ERROR = (
    "Interrupted: the run stopped before finishing"
    f" (still running after {ABANDONED_AFTER.total_seconds() / 3600:.0f} h)"
)


@dataclass(frozen=True)
class RunStats:
    """Row counts recorded when a run finishes successfully."""

    payloads: int
    rows_silver: int
    rows_upserted: int


class Warehouse:
    """Access to the PostgreSQL warehouse used by the pipeline."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection]:
        """Open a connection; the block is one transaction (commit on success)."""
        s = self.settings
        with psycopg.connect(
            host=s.warehouse_host,
            port=s.warehouse_port,
            dbname=s.warehouse_db,
            user=s.warehouse_user,
            password=s.warehouse_password,
        ) as conn:
            yield conn

    def ensure_schema(self) -> None:
        """Apply the idempotent DDL in ``core/sql/warehouse.sql``.

        An advisory lock serialises it because several connector tasks may start at once.
        """
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(7302)")
            conn.execute(DDL_PATH.read_text(encoding="utf-8"))

    def drop_schemas(self) -> None:
        """Drop every schema with what it holds, dbt's included. Only in a development database: one named ``*_dev``.

        Raises:
            ValueError: in any other database, so the platform's warehouse can never be emptied by mistake.
        """
        name = self.settings.warehouse_db
        if not name.endswith("_dev"):
            msg = f"{name} is not a development database: only one whose name ends in _dev can be emptied"
            raise ValueError(msg)
        with self.connect() as conn:
            schemas = conn.execute(
                "SELECT nspname FROM pg_namespace"
                " WHERE nspname NOT LIKE 'pg\\_%' AND nspname NOT IN ('information_schema', 'public')"
            ).fetchall()
            for (schema,) in schemas:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

    @contextmanager
    def lock(self, key: int) -> Iterator[None]:
        """Hold a Postgres advisory lock for the block: one holder at a time across processes and machines."""
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            yield

    def merge_observations(self, landing_table: str) -> int:
        """Upsert a Spark-written landing table into silver.observations.

        Relaunching a window never duplicates rows (primary key) and rows whose
        content did not change are left untouched (IS DISTINCT FROM guard).
        Returns the number of inserted or changed rows.
        """
        cols = sql.SQL(", ").join(map(sql.Identifier, SILVER_COLUMNS))
        select_cols = sql.SQL(", ").join(
            sql.SQL("{c} AT TIME ZONE 'UTC'").format(c=sql.Identifier(c))
            if c in ("ts", "ingested_at")
            else sql.Identifier(c)
            for c in SILVER_COLUMNS
        )
        updates = sql.SQL(", ").join(
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in SILVER_COLUMNS if c not in KEY
        )
        old = sql.SQL(", ").join(sql.SQL("t.{c}").format(c=sql.Identifier(c)) for c in COMPARED)
        new = sql.SQL(", ").join(sql.SQL("EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in COMPARED)
        query = sql.SQL(
            """
            INSERT INTO silver.observations AS t ({cols})
            SELECT {select_cols} FROM landing.{table}
            ON CONFLICT ({key}) DO UPDATE
               SET {updates}, updated_at = now()
             WHERE ({old}) IS DISTINCT FROM ({new})
            """
        ).format(
            cols=cols,
            select_cols=select_cols,
            table=sql.Identifier(landing_table),
            key=sql.SQL(", ").join(map(sql.Identifier, KEY)),
            updates=updates,
            old=old,
            new=new,
        )
        with self.connect() as conn:
            cur = conn.execute(query)
            return cur.rowcount

    def merge_entities(self, entities: list[Entity], run_id: str) -> int:
        """Upsert entity names and heights into silver.entities; an unchanged entity keeps its run and ``updated_at``.

        A missing height (``None``) keeps the stored one, so a payload without heights does not erase them. Returns
        the number of new, renamed or re-measured entities.
        """
        query = """
            INSERT INTO silver.entities AS t (source, entity, name, elevation_m, run_id)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (source, entity) DO UPDATE
               SET name = EXCLUDED.name,
                   elevation_m = coalesce(EXCLUDED.elevation_m, t.elevation_m),
                   run_id = EXCLUDED.run_id,
                   updated_at = now()
             WHERE t.name IS DISTINCT FROM EXCLUDED.name
                OR (EXCLUDED.elevation_m IS NOT NULL AND t.elevation_m IS DISTINCT FROM EXCLUDED.elevation_m)
        """
        rows = [(e.source, e.entity, e.name, e.elevation_m, run_id) for e in entities]
        with self.connect() as conn, conn.cursor() as cur:
            cur.executemany(query, rows)
            return cur.rowcount

    def replace_routes(self, source: str, routes: list[Route], run_id: str) -> int:
        """Make silver.routes hold exactly these lines of ``source``: upsert them and drop the ones that are gone.

        An unchanged line keeps its run and ``updated_at``. Returns the number of new, changed or removed lines.
        """
        upsert = """
            INSERT INTO silver.routes AS t (source, route, short_name, name, kind, color, geometry, run_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (source, route) DO UPDATE
               SET short_name = EXCLUDED.short_name, name = EXCLUDED.name, kind = EXCLUDED.kind,
                   color = EXCLUDED.color, geometry = EXCLUDED.geometry, run_id = EXCLUDED.run_id, updated_at = now()
             WHERE (t.short_name, t.name, t.kind, t.color, t.geometry) IS DISTINCT FROM
                   (EXCLUDED.short_name, EXCLUDED.name, EXCLUDED.kind, EXCLUDED.color, EXCLUDED.geometry)
        """
        rows = [(r.source, r.route, r.short_name, r.name, r.kind, r.color, r.geometry(), run_id) for r in routes]
        with self.connect() as conn, conn.cursor() as cur:
            cur.executemany(upsert, rows)
            changed = cur.rowcount
            cur.execute(
                "DELETE FROM silver.routes WHERE source = %s AND NOT (route = ANY(%s))",
                (source, [r.route for r in routes]),
            )
            return changed + cur.rowcount

    def record_quality(self, run_id: str, source: str, window: TimeWindow, results: list[RuleResult]) -> None:
        """Store the result of every quality check of a run (re-runs overwrite)."""
        with self.connect() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO quality.check_results
                    (run_id, source, rule, target, checked, failed, passed, details,
                     window_start, window_end)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id, source, rule, target) DO UPDATE
                   SET checked = EXCLUDED.checked, failed = EXCLUDED.failed,
                       passed = EXCLUDED.passed, details = EXCLUDED.details
                """,
                [
                    (
                        run_id,
                        source,
                        r.rule,
                        r.target,
                        r.checked,
                        r.failed,
                        r.passed,
                        r.details,
                        window.start,
                        window.end,
                    )
                    for r in results
                ],
            )

    def replace_anomalies(
        self,
        detector: str,
        sources: list[str],
        window: TimeWindow,
        rows: list[tuple],
        run_id: str,
    ) -> int:
        """Replace what ``detector`` flagged for ``sources`` in ``window`` (one transaction). Returns the row count.

        Rows follow ``core.anomaly.runner.ANOMALY_COLUMNS``. A value that is no longer anomalous after
        re-scoring (e.g. its neighbours arrived late) disappears instead of lingering.
        """
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM silver.anomalies WHERE detector = %s AND source = ANY(%s) AND ts >= %s AND ts < %s",
                (detector, sources, window.start_dt(), window.end_dt_exclusive()),
            )
            cur.executemany(
                """
                INSERT INTO silver.anomalies
                    (source, entity, metric, ts, detector, value, expected, score, threshold, run_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [(*row, run_id) for row in rows],
            )
        return len(rows)

    def replace_corrections(self, sources: list[str], window: TimeWindow, rows: list[tuple], run_id: str) -> int:
        """Replace the corrections of ``sources`` in ``window`` (one transaction). Returns the row count.

        Rows follow ``core.corrections.runner.STORED_COLUMNS``. A gap filled by an earlier run whose real values
        have arrived since is no longer corrected, so its rows disappear, also before the window.
        """
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM silver.corrections AS c
                 WHERE c.source = ANY(%s)
                   AND ((c.ts >= %s AND c.ts < %s)
                        OR EXISTS (SELECT 1 FROM silver.observations AS o
                                    WHERE o.source = c.source AND o.entity = c.entity AND o.metric = c.metric
                                      AND o.ts = c.ts AND o.quality = 'ok' AND o.value IS NOT NULL))
                """,
                (sources, window.start_dt(), window.end_dt_exclusive()),
            )
            cur.executemany(
                """
                INSERT INTO silver.corrections
                    (source, entity, metric, unit, ts, original_value, original_quality, corrected_value, method,
                     support_source, support_entity, bias, confidence, run_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [(*row, run_id) for row in rows],
            )
        return len(rows)

    def record_evaluation(self, run_id: str, seed: int, rows: list[dict]) -> None:
        """Store a detector benchmark (rows of ``core.anomaly.evaluation.Evaluation.rows``); re-runs overwrite."""
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM quality.anomaly_evaluations WHERE run_id = %s", (run_id,))
            cur.executemany(
                """
                INSERT INTO quality.anomaly_evaluations
                    (run_id, detector, fault, source, window_start, window_end, seed, series, events,
                     events_detected, points, points_detected, recall, event_recall, false_alarms,
                     baseline_flags, precision)
                VALUES (%(run_id)s, %(detector)s, %(fault)s, %(source)s, %(window_start)s, %(window_end)s,
                        %(seed)s, %(series)s, %(events)s, %(events_detected)s, %(points)s, %(points_detected)s,
                        %(recall)s, %(event_recall)s, %(false_alarms)s, %(baseline_flags)s, %(precision)s)
                """,
                [{**row, "run_id": run_id, "seed": seed} for row in rows],
            )

    def last_loaded_day(self, source: str, region: str) -> date | None:
        """Last day covered by a successful run of ``source`` for ``region`` (None if it never succeeded)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT max(window_end) FROM ops.ingestion_runs"
                " WHERE source = %s AND region = %s AND status = 'success'",
                (source, region),
            ).fetchone()
        return row[0] if row else None

    def loaded_windows(self, run_id: str, sources: list[str]) -> dict[str, TimeWindow]:
        """The days each source loaded in run ``run_id``, with the recovery runs it started (``<run_id>_<day>``).

        One window per source, from the first day it loaded to the last one. A source that loaded nothing in the run
        (down, failed, nothing missing) is left out.
        """
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT source, min(window_start), max(window_end) FROM ops.ingestion_runs
                 WHERE status = 'success' AND source = ANY(%s)
                   AND (run_id = %s OR starts_with(run_id, %s || '_'))
                 GROUP BY source
                """,
                (sources, run_id, run_id),
            ).fetchall()
        return {source: TimeWindow(start, end) for source, start, end in rows}

    def missing_days(self, source: str, region: str, window: TimeWindow) -> list[date]:
        """Days of ``window`` that no successful run of ``source`` for ``region`` has covered yet, oldest first.

        A run that started before a day was over (a manual run of today, a live source read at noon) only loaded part
        of it: the day stays missing, and the next run reads it whole.
        """
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT day::date
                FROM generate_series(%s::date, %s::date, interval '1 day') AS day
                WHERE NOT EXISTS (
                    SELECT 1 FROM ops.ingestion_runs AS r
                    WHERE r.source = %s AND r.region = %s AND r.status = 'success'
                      AND day::date BETWEEN r.window_start AND r.window_end
                      AND r.started_at >= (day::date + 1)::timestamp AT TIME ZONE 'UTC'
                )
                ORDER BY 1
                """,
                (window.start, window.end, source, region),
            ).fetchall()
        return [row[0] for row in rows]

    def start_run(self, run_id: str, source: str, region: str, window: TimeWindow) -> None:
        """Register a run as ``running`` (a retry of the same run resets it, window included).

        An earlier run of the source still ``running`` after :data:`ABANDONED_AFTER` was interrupted (the computer
        was turned off, the worker killed) and nothing will finish it: it is closed as ``failed`` first, so the run
        history does not show it running forever.
        """
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE ops.ingestion_runs
                   SET status = 'failed', finished_at = now(), error = %s
                 WHERE source = %s AND run_id <> %s AND status = 'running' AND started_at < now() - %s
                """,
                (INTERRUPTED_ERROR, source, run_id, ABANDONED_AFTER),
            )
            conn.execute(
                """
                INSERT INTO ops.ingestion_runs
                    (run_id, source, region, window_start, window_end, status)
                VALUES (%s, %s, %s, %s, %s, 'running')
                ON CONFLICT (run_id, source) DO UPDATE
                   SET region = excluded.region, window_start = excluded.window_start,
                       window_end = excluded.window_end, status = 'running', started_at = now(),
                       finished_at = NULL, error = NULL
                """,
                (run_id, source, region, window.start, window.end),
            )

    def finish_run(
        self,
        run_id: str,
        source: str,
        status: RunStatus,
        *,
        stats: RunStats | None = None,
        error: str | None = None,
    ) -> None:
        """Close a run with its final status, row counts and error message."""
        payloads = stats.payloads if stats else None
        rows_silver = stats.rows_silver if stats else None
        rows_upserted = stats.rows_upserted if stats else None
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE ops.ingestion_runs
                   SET status = %s, payloads = %s, rows_silver = %s, rows_upserted = %s,
                       error = %s, finished_at = now()
                 WHERE run_id = %s AND source = %s
                """,
                (status, payloads, rows_silver, rows_upserted, error, run_id, source),
            )
