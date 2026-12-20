"""What is being developed stays out of the platform's data (specs/002): the two targets of dbt and the development
environment of ``make dev-db``, ``make dev-dbt`` and ``make dev-run``.

The DAG's side is in ``tests/test_dag_integrity.py``, which needs Airflow. The integration test needs a warehouse
(``WAREHOUSE_INTEGRATION=1``, CI's dbt job) and works in a database of its own. CI's job ``dbt build (sample)`` runs on
a development database: ``core.cli dev-db`` fills it and dbt builds it with the target ``dev``.
"""

import dataclasses
import gzip
import os
import re
from pathlib import Path

import psycopg
import pytest
import yaml
from psycopg import sql

from core import cli
from core.config import Settings
from core.dbt_sample import sample_files
from core.warehouse import Warehouse

ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = (ROOT / "Makefile").read_text(encoding="utf-8")


def profile():
    return yaml.safe_load((ROOT / "dbt" / "profiles.yml").read_text(encoding="utf-8"))["mallorca"]


def variable(name):
    """The definition of a Makefile variable, in one line."""
    found = re.search(rf"^{name} = ((?:.*\\\n)*.*)$", MAKEFILE, re.MULTILINE)
    assert found, name
    return found.group(1).replace("\\\n", "")


def recipe(command):
    """The lines a make command runs."""
    found = re.search(rf"^{command}:.*\n((?:\t.*\n)+)", MAKEFILE, re.MULTILINE)
    assert found, command
    return found.group(1)


def dev_env():
    lines = (ROOT / "config" / "dev.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def rows_by_table(warehouse):
    """The rows of every table of a warehouse, dbt's included."""
    with warehouse.connect() as conn:
        tables = conn.execute(
            "SELECT schemaname, tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchall()
        count = sql.SQL("SELECT count(*) FROM {}")
        return {
            f"{schema}.{table}": conn.execute(count.format(sql.Identifier(schema, table))).fetchone()[0]
            for schema, table in tables
        }


@pytest.mark.spec("002/C1")
def test_dbt_builds_in_the_development_database_unless_told_otherwise():
    prod, dev = profile()["outputs"]["prod"], profile()["outputs"]["dev"]

    assert profile()["target"] == "dev"
    assert prod["dbname"] == "{{ env_var('WAREHOUSE_DB', 'warehouse') }}"
    # its own variable: the containers of the platform set WAREHOUSE_DB, and dev must not follow it
    assert dev["dbname"] == "{{ env_var('WAREHOUSE_DEV_DB', 'warehouse_dev') }}"
    assert {**dev, "dbname": None} == {**prod, "dbname": None}  # the same server and schemas, only the database changes


@pytest.mark.spec("002/C2")
@pytest.mark.parametrize("command", ["dbt", "dbt-full-refresh"])
def test_make_builds_the_platform(command):
    assert "--target prod " in variable("DBT_ARGS")
    assert recipe(command).count("$(DBT) ") == recipe(command).count("$(DBT_ARGS)") > 0


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("WAREHOUSE_INTEGRATION") != "1", reason="needs WAREHOUSE_INTEGRATION=1")
@pytest.mark.spec("002/C3")
def test_dev_db_leaves_the_tables_and_the_sample_whatever_the_database_had(scratch_database, monkeypatch):
    warehouse = Warehouse(scratch_database("test_dev"))
    monkeypatch.setenv("WAREHOUSE_DB", warehouse.settings.warehouse_db)

    assert cli.main(["dev-db"]) == 0
    first = rows_by_table(warehouse)

    # what developing a branch leaves: rows of a new source, a table that changed, marts and dbt's own schemas
    with warehouse.connect() as conn:
        conn.execute("INSERT INTO silver.entities (source, entity, name, run_id) VALUES ('new', 'a', 'A', 'run1')")
        conn.execute("DELETE FROM silver.observations WHERE source = 'aemet'")
        conn.execute("ALTER TABLE silver.routes DROP COLUMN geometry")
        conn.execute("CREATE TABLE gold.fct_draft AS SELECT * FROM silver.entities")
        conn.execute("CREATE SCHEMA dbt_staging")
        conn.execute("CREATE VIEW dbt_staging.stg_draft AS SELECT * FROM gold.fct_draft")
    assert cli.main(["dev-db"]) == 0

    assert rows_by_table(warehouse) == first
    sample = {}
    for table, path in sample_files().items():
        with gzip.open(path, "rb") as f:
            sample[table] = sum(1 for _ in f) - 1  # the header
    assert {table: count for table, count in first.items() if count} == {t: n for t, n in sample.items() if n}
    assert "ops.dbt_runs" in first  # the tables the sample does not fill are there too, empty


@pytest.mark.spec("002/C4")
@pytest.mark.parametrize("name", ["warehouse", "warehouse_dev_old", "dev"])
def test_dev_db_only_empties_a_development_database(name, monkeypatch, capsys):
    monkeypatch.setenv("WAREHOUSE_DB", name)
    monkeypatch.setattr(psycopg, "connect", lambda **_: pytest.fail("it connected"))

    assert cli.main(["dev-db"]) == 1
    assert f"{name} is not a development database" in capsys.readouterr().out


@pytest.mark.spec("002/C5")
def test_the_development_environment_is_a_database_and_two_buckets_of_its_own(monkeypatch):
    for name in dev_env():
        monkeypatch.delenv(name, raising=False)
    platform = Settings.from_env()
    for name, value in dev_env().items():
        monkeypatch.setenv(name, value)
    dev = Settings.from_env()

    names = {"warehouse_db": "warehouse_dev", "bronze_bucket": "bronze-dev", "silver_bucket": "silver-dev"}
    assert dev == dataclasses.replace(platform, **names)  # the rest, as in the platform: the same containers
    assert all(getattr(platform, setting) != value for setting, value in names.items())
    # dbt's target dev builds where the pipeline writes
    assert f"'{dev.warehouse_db}'" in profile()["outputs"]["dev"]["dbname"]


@pytest.mark.spec("002/C5")
@pytest.mark.parametrize("command", ["dev-db", "dev-dbt", "dev-run"])
def test_the_development_commands_run_this_checkout_in_the_development_environment(command):
    # the toolbox mounts the checkout make runs from; --no-deps: it never recreates the containers of the platform
    assert re.search(r"run --rm --no-deps --env-from-file config/dev\.env toolbox$", variable("DEV"))
    python_or_dbt = [line for line in recipe(command).splitlines() if "core.cli" in line or "$(DBT)" in line]
    assert len(python_or_dbt) == 1
    assert python_or_dbt[0].startswith("\t$(DEV) ")
    assert "--target prod" not in recipe(command)
    assert "$(DBT_ARGS)" not in recipe(command)


@pytest.mark.spec("002/C5")
def test_dev_run_loads_only_the_days_it_is_asked_for():
    # the sample brings runs of weeks ago, and catching up from them would download every day since
    assert "--days $(DAYS)" in recipe("dev-run")
    assert "--no-catch-up" in recipe("dev-run")
