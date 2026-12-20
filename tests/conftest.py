import logging
import os

import pytest

# The Delta Lake build of docker/airflow/Dockerfile. The image and CI pass its jars in SPARK_EXTRA_JARS; elsewhere
# Spark downloads it from Maven Central.
DELTA_PACKAGE = "io.delta:delta-spark_4.2_2.13:4.4.1"


@pytest.fixture(scope="session")
def spark():
    pyspark_sql = pytest.importorskip("pyspark.sql")
    from core.lake import DELTA_SPARK_CONFIG  # noqa: PLC0415 - imports pyspark, skipped above when missing

    builder = (
        pyspark_sql.SparkSession.builder.master("local[1]")
        .appName("mdp-tests")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        # Delta rebuilds the table state from its log with 50 tasks by default: one is plenty for a test table.
        .config("spark.databricks.delta.snapshotPartitions", "1")
    )
    jars = os.environ.get("SPARK_EXTRA_JARS", "")
    builder = (
        builder.config("spark.jars", jars) if "delta" in jars else builder.config("spark.jars.packages", DELTA_PACKAGE)
    )
    for key, value in DELTA_SPARK_CONFIG.items():
        builder = builder.config(key, value)
    session = builder.getOrCreate()
    yield session
    session.stop()
    # py4j logs "Closing down clientserver connection" at interpreter exit, after pytest
    # has closed its log streams; silence it to keep the test output clean.
    logging.getLogger("py4j").setLevel(logging.WARNING)


@pytest.fixture
def scratch_database():
    """Creates databases on the warehouse server, dropped at the end: ``scratch_database("x")`` is ``<WAREHOUSE_DB>_x``.

    Returns the settings that reach it. The warehouse user needs the CREATEDB privilege, as CI's has.
    """
    import dataclasses  # noqa: PLC0415 - with the imports below, only for the tests that need a warehouse

    from psycopg import sql  # noqa: PLC0415

    from core.config import Settings  # noqa: PLC0415
    from core.warehouse import Warehouse  # noqa: PLC0415

    settings = Settings.from_env()
    created = []

    def execute(statement, name):
        with Warehouse(settings).connect() as conn:
            conn.autocommit = True
            conn.execute(sql.SQL(statement).format(sql.Identifier(name)))

    def create(suffix):
        name = f"{settings.warehouse_db}_{suffix}"
        execute("DROP DATABASE IF EXISTS {} WITH (FORCE)", name)
        execute("CREATE DATABASE {}", name)
        created.append(name)
        return dataclasses.replace(settings, warehouse_db=name)

    yield create
    for name in created:
        execute("DROP DATABASE {} WITH (FORCE)", name)
