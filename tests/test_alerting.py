"""The Grafana alert rules: well formed, and their SQL runs against the warehouse."""

import json
import os
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ALERTING = ROOT / "dashboards" / "provisioning" / "alerting" / "alerting.yml"
RULES = {
    rule["uid"]: rule
    for group in yaml.safe_load(ALERTING.read_text(encoding="utf-8"))["groups"]
    for rule in group["rules"]
}
needs_warehouse = pytest.mark.skipif(
    os.environ.get("WAREHOUSE_INTEGRATION") != "1", reason="needs WAREHOUSE_INTEGRATION=1 and a warehouse with gold"
)


def _sql(uid):
    (query,) = [d["model"]["rawSql"] for d in RULES[uid]["data"] if "rawSql" in d["model"]]
    return query


@pytest.fixture
def conn():
    """A connection whose changes are rolled back: the rows a test writes never stay."""
    from core.config import Settings  # noqa: PLC0415
    from core.warehouse import Warehouse  # noqa: PLC0415

    warehouse = Warehouse(Settings.from_env())
    warehouse.ensure_schema()
    with warehouse.connect() as connection:
        yield connection
        connection.rollback()


def _record(conn, invocation_id, *problems, succeeded=True, full=True, hours_ago=0):
    conn.execute(
        """
        INSERT INTO ops.dbt_runs (invocation_id, full_build, succeeded, passed, warned, failed, skipped, problems,
                                  started_at, finished_at)
        VALUES (%s, %s, %s, 1, 0, 0, 0, %s::jsonb, now(), now() - make_interval(hours => %s))
        """,
        (invocation_id, full, succeeded, json.dumps(problems), hours_ago),
    )


def test_every_rule_has_its_own_title_and_a_condition():
    assert len({r["title"] for r in RULES.values()}) == len(RULES)
    for uid, rule in RULES.items():
        assert rule["condition"] in {d["refId"] for d in rule["data"]}, uid


@pytest.mark.integration
@needs_warehouse
@pytest.mark.parametrize("uid", sorted(RULES))
def test_the_query_of_every_rule_runs(conn, uid):
    conn.execute(_sql(uid))


@pytest.mark.integration
@needs_warehouse
def test_the_last_complete_build_decides_the_dbt_alerts(conn):
    conn.execute("DELETE FROM ops.dbt_runs")
    failed = {"node": "fct_weather_daily", "status": "fail"}
    warned = {"node": "assert_every_source_is_described", "status": "warn"}
    _record(conn, "t1", failed, warned, succeeded=False, hours_ago=3)

    assert conn.execute(_sql("mdp-dbt-failed")).fetchall() == [("fct_weather_daily", 1)]
    assert conn.execute(_sql("mdp-dbt-warned")).fetchall() == [("assert_every_source_is_described", 1)]

    _record(conn, "t2", full=False, hours_ago=2)  # a build of one model says nothing about the rest
    assert conn.execute(_sql("mdp-dbt-failed")).fetchall() == [("fct_weather_daily", 1)]

    _record(conn, "t3", hours_ago=1)
    assert conn.execute(_sql("mdp-dbt-failed")).fetchall() == []
    assert conn.execute(_sql("mdp-dbt-warned")).fetchall() == []


@pytest.mark.integration
@needs_warehouse
def test_gold_is_stale_while_sources_load_without_a_good_build(conn):
    conn.execute("DELETE FROM ops.dbt_runs")
    conn.execute("DELETE FROM ops.ingestion_runs")
    assert conn.execute(_sql("mdp-dbt-stale")).fetchall() == []  # a new installation: nothing loaded yet

    conn.execute(
        """
        INSERT INTO ops.ingestion_runs
            (run_id, source, region, window_start, window_end, status, started_at, finished_at)
        VALUES ('t', 'open_meteo', 'mallorca', current_date, current_date, 'success',
                now() - interval '50 hours', now() - interval '50 hours')
        """
    )
    ((never_built,),) = conn.execute(_sql("mdp-dbt-stale")).fetchall()
    assert never_built == 50

    _record(conn, "t1", hours_ago=40)
    _record(conn, "t2", succeeded=False, hours_ago=1)  # a failed build does not count
    _record(conn, "t3", full=False, hours_ago=1)  # nor does a partial one
    ((hours,),) = conn.execute(_sql("mdp-dbt-stale")).fetchall()
    assert hours == 40
