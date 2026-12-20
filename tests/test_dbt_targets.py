"""The two targets of dbt (specs/002): ``prod`` is the platform's warehouse and ``dev``, the default, a database apart.

The DAG's side is in ``tests/test_dag_integrity.py``, which needs Airflow.
"""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.spec("002/C1")
def test_dbt_builds_in_the_development_database_unless_told_otherwise():
    profile = yaml.safe_load((ROOT / "dbt" / "profiles.yml").read_text(encoding="utf-8"))["mallorca"]
    prod, dev = profile["outputs"]["prod"], profile["outputs"]["dev"]

    assert profile["target"] == "dev"
    assert prod["dbname"] == "{{ env_var('WAREHOUSE_DB', 'warehouse') }}"
    # its own variable: the containers of the platform set WAREHOUSE_DB, and dev must not follow it
    assert dev["dbname"] == "{{ env_var('WAREHOUSE_DEV_DB', 'warehouse_dev') }}"
    assert {**dev, "dbname": None} == {**prod, "dbname": None}  # the same server and schemas, only the database changes


@pytest.mark.spec("002/C2")
@pytest.mark.parametrize("command", ["dbt", "dbt-full-refresh"])
def test_make_builds_the_platform(command):
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    args = re.search(r"^DBT_ARGS = (.*)$", makefile, re.MULTILINE)
    recipe = re.search(rf"^{command}:.*\n\t(.*)$", makefile, re.MULTILINE)

    assert args
    assert "--target prod " in args.group(1)
    assert recipe
    assert recipe.group(1).count("$(DBT) ") == recipe.group(1).count("$(DBT_ARGS)") > 0
