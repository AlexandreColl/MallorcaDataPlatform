# Airflow + PySpark (local mode) + dbt in an isolated venv.
ARG AIRFLOW_VERSION=3.4.1
ARG PYTHON_VERSION=3.14
# Resolved here, before any FROM: the Airflow image sets ENV AIRFLOW_VERSION and PYTHON_VERSION (a full
# patch, 3.14.10), and an ENV overrides an ARG of the same name inside a stage. These names are ours alone.
ARG AIRFLOW_PIN=apache-airflow==${AIRFLOW_VERSION}
ARG AIRFLOW_CONSTRAINTS=https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt

FROM apache/airflow:${AIRFLOW_VERSION}-python${PYTHON_VERSION} AS runtime
ARG AIRFLOW_PIN
ARG AIRFLOW_CONSTRAINTS
# The version of the Hadoop client bundled with PySpark 4.3.
ARG HADOOP_AWS_VERSION=3.5.0
# Newer than the SDK Hadoop 3.5.0 is built with (2.35.4), whose bundled Netty has known vulnerabilities.
ARG AWS_SDK_V2_VERSION=2.61.10
# Compile dependency of hadoop-aws >= 3.5.0 (S3 Analytics Accelerator input stream).
ARG S3_ANALYTICS_ACCELERATOR_VERSION=1.3.1
ARG POSTGRES_JDBC_VERSION=42.7.15
# Delta Lake for the silver table: the build for Spark 4.3 (no Python package: it caps PySpark at 4.3.0).
ARG DELTA_VERSION=4.5.0
ARG DBT_POSTGRES_VERSION=1.11.0
# Pinned: dbt-postgres accepts dbt-core>=1.8.0rc1, and that pre-release marker lets pip pick dbt-core betas.
ARG DBT_CORE_VERSION=1.12.8
# dbt-ol: dbt with OpenLineage events per model (used by the DAG only when OPENLINEAGE_URL is set).
ARG OPENLINEAGE_DBT_VERSION=1.56.0

USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends default-jre-headless curl \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/usr/lib/jvm/default-java

# Spark jars for S3A (MinIO/S3), JDBC (PostgreSQL) and Delta Lake.
RUN mkdir -p /opt/spark-jars \
 && curl -fsSL -o /opt/spark-jars/hadoop-aws.jar \
    "https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/${HADOOP_AWS_VERSION}/hadoop-aws-${HADOOP_AWS_VERSION}.jar" \
 && curl -fsSL -o /opt/spark-jars/aws-sdk-bundle.jar \
    "https://repo1.maven.org/maven2/software/amazon/awssdk/bundle/${AWS_SDK_V2_VERSION}/bundle-${AWS_SDK_V2_VERSION}.jar" \
 && curl -fsSL -o /opt/spark-jars/s3-analytics-accelerator.jar \
    "https://repo1.maven.org/maven2/software/amazon/s3/analyticsaccelerator/analyticsaccelerator-s3/${S3_ANALYTICS_ACCELERATOR_VERSION}/analyticsaccelerator-s3-${S3_ANALYTICS_ACCELERATOR_VERSION}.jar" \
 && curl -fsSL -o /opt/spark-jars/postgresql.jar \
    "https://repo1.maven.org/maven2/org/postgresql/postgresql/${POSTGRES_JDBC_VERSION}/postgresql-${POSTGRES_JDBC_VERSION}.jar" \
 && curl -fsSL -o /opt/spark-jars/delta-spark.jar \
    "https://repo1.maven.org/maven2/io/delta/delta-spark_4.3_2.13/${DELTA_VERSION}/delta-spark_4.3_2.13-${DELTA_VERSION}.jar" \
 && curl -fsSL -o /opt/spark-jars/delta-storage.jar \
    "https://repo1.maven.org/maven2/io/delta/delta-storage/${DELTA_VERSION}/delta-storage-${DELTA_VERSION}.jar"
ENV SPARK_EXTRA_JARS=/opt/spark-jars/hadoop-aws.jar,/opt/spark-jars/aws-sdk-bundle.jar,/opt/spark-jars/s3-analytics-accelerator.jar,/opt/spark-jars/postgresql.jar,/opt/spark-jars/delta-spark.jar,/opt/spark-jars/delta-storage.jar

# dbt lives in its own venv so its dependencies never clash with Airflow's.
RUN python -m venv /opt/dbt-venv \
 && /opt/dbt-venv/bin/pip install --no-cache-dir "dbt-core==${DBT_CORE_VERSION}" "dbt-postgres==${DBT_POSTGRES_VERSION}" \
    "openlineage-dbt==${OPENLINEAGE_DBT_VERSION}" \
 && chown -R airflow:0 /opt/dbt-venv \
 && mkdir -p /opt/dbt \
 && chown airflow:0 /opt/dbt

USER airflow
COPY requirements/runtime.txt /tmp/requirements-runtime.txt
RUN pip install --no-cache-dir "${AIRFLOW_PIN}" -r /tmp/requirements-runtime.txt --constraint "${AIRFLOW_CONSTRAINTS}"

ENV MDP_PROJECT_ROOT=/opt/project \
    PYTHONPATH=/opt/project \
    AIRFLOW__CORE__DAGS_FOLDER=/opt/project/dags

# Project code is baked in for releases; docker-compose mounts it over for development.
COPY --chown=airflow:0 core /opt/project/core
COPY --chown=airflow:0 connectors /opt/project/connectors
COPY --chown=airflow:0 config /opt/project/config
COPY --chown=airflow:0 dbt /opt/project/dbt
# dbt packages (dbt/package-lock.yml) are installed outside the project: compose mounts the checkout read-only
# over /opt/project, so they could not be installed there at run time.
# dbt deps deletes and recreates the folder, so it must sit in a directory the airflow user owns.
ENV DBT_PACKAGES_INSTALL_PATH=/opt/dbt/packages
RUN cd /opt/project/dbt && /opt/dbt-venv/bin/dbt deps --log-path /tmp/dbt-deps-logs && rm -rf /tmp/dbt-deps-logs
COPY --chown=airflow:0 dags /opt/project/dags

# Dev image: adds test/lint tooling (used by `make test`, `make lint` and `make typecheck`).
FROM runtime AS dev
ARG AIRFLOW_PIN
ARG AIRFLOW_CONSTRAINTS
# ruff is the version of requirements/dev.txt, the one CI uses; the rest follow Airflow's constraints.
COPY requirements/dev.txt /tmp/requirements-dev.txt
RUN pip install --no-cache-dir "${AIRFLOW_PIN}" pytest pytest-cov "$(grep -oE '^ruff==[0-9.]+' /tmp/requirements-dev.txt)" \
    mypy types-PyYAML mypy-boto3-s3 --constraint "${AIRFLOW_CONSTRAINTS}"
# sqlfluff for `make sqlfluff`, in the dbt venv: its dbt templater compiles the models with the image's own dbt. The
# pins are CI's (requirements/dbt.txt), whose dbt versions equal the image's, so pip only adds sqlfluff.
COPY requirements/dbt.txt /tmp/requirements-dbt.txt
RUN /opt/dbt-venv/bin/pip install --no-cache-dir -r /tmp/requirements-dbt.txt
