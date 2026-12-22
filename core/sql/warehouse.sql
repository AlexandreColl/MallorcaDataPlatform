-- Warehouse DDL. Idempotent: safe to run on every pipeline start.

CREATE SCHEMA IF NOT EXISTS landing;   -- per-run staging tables written by Spark (JDBC)
CREATE SCHEMA IF NOT EXISTS silver;    -- clean observations, common schema
CREATE SCHEMA IF NOT EXISTS quality;   -- data-quality check results
CREATE SCHEMA IF NOT EXISTS ops;       -- pipeline audit
CREATE SCHEMA IF NOT EXISTS gold;      -- dbt models

CREATE TABLE IF NOT EXISTS silver.observations (
    source           text             NOT NULL,
    entity           text             NOT NULL,
    metric           text             NOT NULL,
    ts               timestamptz      NOT NULL,
    value            double precision,
    unit             text             NOT NULL,
    quality          text             NOT NULL CHECK (quality IN ('ok', 'suspect', 'missing')),
    quality_reasons  text,
    lat              double precision,
    lon              double precision,
    run_id           text             NOT NULL,
    ingested_at      timestamptz      NOT NULL,
    updated_at       timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (source, entity, metric, ts)
);

CREATE INDEX IF NOT EXISTS ix_observations_metric_ts ON silver.observations (metric, ts);
-- Watermark of the incremental dbt models (fct_observations, agg_daily_metrics).
CREATE INDEX IF NOT EXISTS ix_observations_updated_at ON silver.observations (updated_at);

-- Names of the entities (stops, stations) that silver.observations only knows by identifier (stop_452, B228). Each
-- run upserts the names it read from its own bronze payloads (core/connectors: describe), so a renamed stop is
-- renamed here. A small dimension next to the observations: the Delta lake keeps the observations only.
CREATE TABLE IF NOT EXISTS silver.entities (
    source      text        NOT NULL,
    entity      text        NOT NULL,
    name        text        NOT NULL,
    elevation_m double precision,  -- height above the sea, if the source publishes it (AEMET, the Open-Meteo cell)
    run_id      text        NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, entity)
);
-- Warehouses created before v0.16.0.
ALTER TABLE silver.entities ADD COLUMN IF NOT EXISTS elevation_m double precision;

-- Lines of the transit networks (GTFS routes) with the path each one draws: the main shape of each direction,
-- simplified, as a GeoJSON MultiLineString. Each run replaces the lines of its source (core/connectors: routes); its
-- daily trips are the `scheduled_trips` series of silver.observations, whose entity is `route`.
CREATE TABLE IF NOT EXISTS silver.routes (
    source      text        NOT NULL,
    route       text        NOT NULL,
    short_name  text        NOT NULL,
    name        text        NOT NULL,
    kind        text        NOT NULL,
    color       text,
    geometry    jsonb       NOT NULL,
    run_id      text        NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, route)
);

-- Values flagged by the anomaly detectors (core/anomaly). Flags only: silver.observations is never changed.
-- Each run replaces the rows of its detector, sources and window, so re-scoring is idempotent.
CREATE TABLE IF NOT EXISTS silver.anomalies (
    source       text             NOT NULL,
    entity       text             NOT NULL,
    metric       text             NOT NULL,
    ts           timestamptz      NOT NULL,
    detector     text             NOT NULL,
    value        double precision NOT NULL,
    expected     double precision,             -- what the detector considered normal at that time
    score        double precision NOT NULL,
    threshold    double precision NOT NULL,
    run_id       text             NOT NULL,
    detected_at  timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (source, entity, metric, ts, detector)
);

-- Proposed corrections of station values (core/corrections). silver.observations is never changed: gold shows the
-- corrected value next to the original. An hour without a row in silver.observations has original_quality 'absent'.
-- Each run replaces the rows of its sources and window, so a correction disappears once the real value arrives.
CREATE TABLE IF NOT EXISTS silver.corrections (
    source            text             NOT NULL,
    entity            text             NOT NULL,
    metric            text             NOT NULL,
    ts                timestamptz      NOT NULL,
    unit              text             NOT NULL,
    original_value    double precision,
    original_quality  text             NOT NULL CHECK (original_quality IN ('missing', 'suspect', 'absent')),
    corrected_value   double precision NOT NULL,
    method            text             NOT NULL CHECK (method IN ('interpolation', 'support', 'profile')),
    support_source    text,                      -- method 'support': the series that stood in for the station
    support_entity    text,
    bias              double precision,          -- station minus support at that hour of the day
    confidence        double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    run_id            text             NOT NULL,
    corrected_at      timestamptz      NOT NULL DEFAULT now(),
    PRIMARY KEY (source, entity, metric, ts)
);
-- Warehouses created before v0.17.0 only accept interpolation and support.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'corrections_method_check' AND pg_get_constraintdef(oid) LIKE '%profile%'
    ) THEN
        ALTER TABLE silver.corrections DROP CONSTRAINT IF EXISTS corrections_method_check;
        ALTER TABLE silver.corrections ADD CONSTRAINT corrections_method_check
            CHECK (method IN ('interpolation', 'support', 'profile'));
    END IF;
END
$$;

-- Fault-injection benchmark of the detectors (core/anomaly/evaluation.py): one row per detector and fault kind,
-- plus fault = 'all' with the totals and the precision.
CREATE TABLE IF NOT EXISTS quality.anomaly_evaluations (
    run_id           text        NOT NULL,
    detector         text        NOT NULL,
    fault            text        NOT NULL,
    source           text        NOT NULL,
    window_start     date        NOT NULL,
    window_end       date        NOT NULL,
    seed             integer     NOT NULL,
    series           integer     NOT NULL,
    events           integer     NOT NULL,
    events_detected  integer     NOT NULL,
    points           integer     NOT NULL,
    points_detected  integer     NOT NULL,
    recall           double precision,
    event_recall     double precision,
    false_alarms     integer,                  -- new flags on clean values ('all' row only)
    baseline_flags   integer,                  -- flags on the clean series: real events, not judged
    precision        double precision,
    evaluated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, source, detector, fault)
);
-- Warehouses created before the benchmark covered several sources keyed it without the source.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'anomaly_evaluations_pkey' AND pg_get_constraintdef(oid) LIKE '%source%'
    ) THEN
        ALTER TABLE quality.anomaly_evaluations DROP CONSTRAINT IF EXISTS anomaly_evaluations_pkey;
        ALTER TABLE quality.anomaly_evaluations ADD PRIMARY KEY (run_id, source, detector, fault);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS quality.check_results (
    run_id        text        NOT NULL,
    source        text        NOT NULL,
    rule          text        NOT NULL,
    target        text        NOT NULL,
    checked       bigint      NOT NULL,
    failed        bigint      NOT NULL,
    passed        boolean     NOT NULL,
    details       text,
    window_start  date        NOT NULL,
    window_end    date        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, source, rule, target)
);

CREATE TABLE IF NOT EXISTS ops.ingestion_runs (
    run_id         text        NOT NULL,
    source         text        NOT NULL,
    region         text        NOT NULL,
    window_start   date        NOT NULL,
    window_end     date        NOT NULL,
    -- failed: our side (a bug, a changed format, a rejected key). unavailable: the source was down (unreachable, 5xx
    -- after the retries, or not publishing yet); nothing to fix, the next run catches up the missed days.
    status         text        NOT NULL CONSTRAINT ingestion_runs_status_check
                               CHECK (status IN ('running', 'success', 'failed', 'unavailable')),
    payloads       integer,
    rows_silver    integer,
    rows_upserted  integer,
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    error          text,
    PRIMARY KEY (run_id, source)
);
-- One row per `dbt build`, written by dbt itself when it ends (dbt/macros/record_dbt_run.sql, on-run-end), so the alerts
-- see a failed test or a model that stopped being built. A build that dies before it ends (no connection, a compilation
-- error) leaves no row: the alert on the age of the last complete build covers it.
CREATE TABLE IF NOT EXISTS ops.dbt_runs (
    invocation_id  text        PRIMARY KEY,
    full_build     boolean     NOT NULL,  -- false: only a selection of the project was built (--select, --exclude...)
    succeeded      boolean     NOT NULL,  -- no node failed (warnings do not count)
    passed         integer     NOT NULL,
    warned         integer     NOT NULL,
    failed         integer     NOT NULL,
    skipped        integer     NOT NULL,  -- nodes not built because something before them failed
    -- The nodes that failed or warned: [{"node", "type", "status", "failures", "message"}].
    problems       jsonb       NOT NULL,
    started_at     timestamptz NOT NULL,
    finished_at    timestamptz NOT NULL DEFAULT now()
);

-- Warehouses created before v0.16.2 only accept running, success and failed.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ingestion_runs_status_check' AND pg_get_constraintdef(oid) LIKE '%unavailable%'
    ) THEN
        ALTER TABLE ops.ingestion_runs DROP CONSTRAINT IF EXISTS ingestion_runs_status_check;
        ALTER TABLE ops.ingestion_runs ADD CONSTRAINT ingestion_runs_status_check
            CHECK (status IN ('running', 'success', 'failed', 'unavailable'));
    END IF;
END
$$;
