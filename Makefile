# Mallorca Data Platform - developer commands.
# Usage examples:
#   make up
#   make run CONNECTORS=open_meteo DAYS=30
#   make run-local CONNECTORS=open_meteo DAYS=1

SHELL := /bin/bash
COMPOSE ?= docker compose
CONNECTORS ?= open_meteo
DAYS ?= 1
REGION ?= mallorca
# true: skip the days a successful run already loaded; false: download the whole window again.
ONLY_MISSING ?= true
# Days per run of `make backfill` (at most the connector's max_days).
CHUNK_DAYS ?= 365

comma := ,
empty :=
space := $(empty) $(empty)
CONNECTORS_JSON := [$(patsubst %,"%",$(subst $(comma),$(space),$(CONNECTORS)))]
CONNECTORS_JSON := $(subst $(space),$(comma),$(CONNECTORS_JSON))
RUN_CONF := {"connectors": $(CONNECTORS_JSON), "days": $(DAYS), "region": "$(REGION)", "only_missing": $(ONLY_MISSING)}

.DEFAULT_GOAL := help
.PHONY: help init build up down clean ps logs run check-checkout run-local poll connectors test lint typecheck sqlfluff sqlfluff-fix format dbt dbt-full-refresh dev-db dev-dbt dev-run psql e2e detect evaluate correct evaluate-corrections silver-history silver-changes silver-maintain backfill new-connector record-fixtures dbt-sample api-role api-test contracts minio-pipeline-user screenshots tf-check tf-fmt

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

init: ## Create .env from .env.example (if missing)
	@test -f .env || (cp .env.example .env && echo "created .env")

build: init ## Build the Airflow/Spark/dbt image
	$(COMPOSE) build

up: init ## Start the whole platform
	$(COMPOSE) up -d --build
	@echo "Airflow  http://localhost:8080"
	@echo "Grafana  http://localhost:3000"
	@echo "MinIO    http://localhost:9001"
	@echo "Web      http://localhost:3002"
	@echo "API      http://localhost:8000/docs"

down: ## Stop the platform (keeps data)
	$(COMPOSE) down

clean: ## Stop and delete all data volumes
	$(COMPOSE) down -v --remove-orphans

ps: ## Service status
	$(COMPOSE) ps

logs: ## Follow logs (SERVICE=airflow-scheduler to filter)
	$(COMPOSE) logs -f $(SERVICE)

run: ## Trigger the DAG (only missing days): make run CONNECTORS=open_meteo,redata DAYS=30 [ONLY_MISSING=false]
	$(COMPOSE) exec airflow-scheduler airflow dags trigger mallorca_pipeline --conf '$(RUN_CONF)'

# What writes in the platform only runs from its branch (MDP_DEPLOY_BRANCH in .env, specs/002). The DAG checks it too.
run-local backfill detect correct evaluate silver-maintain dbt dbt-full-refresh: check-checkout

check-checkout: ## Fail unless the platform's checkout is on the branch it deploys (MDP_DEPLOY_BRANCH)
	$(COMPOSE) exec airflow-scheduler python -m core.cli check-checkout

run-local: ## Run the pipeline without Airflow (CLI inside the image)
	$(COMPOSE) exec airflow-scheduler python -m core.cli run --connectors $(subst $(comma),$(space),$(CONNECTORS)) --days $(DAYS) --region $(REGION)

poll: ## Keep the current state of the live sources in bronze now (the live_poll DAG does it every 5 min)
	$(COMPOSE) exec airflow-scheduler python -m core.cli poll --region $(REGION)

detect: ## Flag anomalies in the recent silver values: make detect DAYS=30 (at least rescore_days)
	$(COMPOSE) exec airflow-scheduler python -m core.cli detect --days $(DAYS)

backfill: ## Load a past date range, one run per year: make backfill CONNECTORS=aemet START=2016-09-01 END=2026-08-31 [CHUNK_DAYS=365]
	$(COMPOSE) exec airflow-scheduler python -m core.cli backfill --connectors $(subst $(comma),$(space),$(CONNECTORS)) --start $(START) --end $(END) --chunk-days $(CHUNK_DAYS) --region $(REGION)

api-role: ## Create or update the read-only API role on an existing postgres volume (idempotent)
	$(COMPOSE) exec -T postgres bash /docker-entrypoint-initdb.d/02-api-reader.sh

minio-pipeline-user: ## Create the local twin of the AWS pipeline role in MinIO, for S3_CREDENTIALS=role (idempotent)
	$(COMPOSE) cp docker/minio/pipeline-policy.json minio:/tmp/pipeline-policy.json
	$(COMPOSE) exec -T minio sh -s < docker/minio/pipeline-user.sh

api-test: ## Unit tests of the REST API (no database needed)
	$(COMPOSE) run --rm toolbox pytest api

contracts: ## Write the generated contracts: api/openapi.json, web/src/api.gen.ts and connectors/connector.schema.json
	$(COMPOSE) --profile tools run --rm toolbox sh -c "python -m api.contract && python -m api.typescript && python -m core.connectors.schema"

evaluate: ## Measure the anomaly detectors against injected faults (precision and recall)
	$(COMPOSE) exec airflow-scheduler python -m core.cli evaluate

correct: ## Correct gaps and suspect values of the station series: make correct DAYS=30 (at least window_days)
	$(COMPOSE) exec airflow-scheduler python -m core.cli correct --days $(DAYS)

evaluate-corrections: ## Measure the corrections on hidden station values (error per method and gap length)
	$(COMPOSE) exec airflow-scheduler python -m core.cli evaluate-corrections

silver-history: ## Commits of the silver Delta table (version, operation, rows inserted and updated)
	$(COMPOSE) exec airflow-scheduler python -m core.cli silver-history

silver-changes: ## Silver rows changed since a past version (time travel): make silver-changes VERSION=12
	$(COMPOSE) exec airflow-scheduler python -m core.cli silver-changes --version $(VERSION)

silver-maintain: ## Compact the silver Delta table and delete files older than a week of time travel
	$(COMPOSE) exec airflow-scheduler python -m core.cli silver-maintain

new-connector: ## Write the folder of a new connector, ready to fill in: make new-connector NAME=water_quality
	$(COMPOSE) --profile tools run --rm toolbox python -m core.cli new-connector $(NAME)

record-fixtures: ## Record a connector's real API responses as its test fixtures: make record-fixtures CONNECTOR=redata [DAYS=1]
	$(COMPOSE) --profile tools run --rm toolbox python -m core.cli record-fixtures $(CONNECTOR) --days $(DAYS) --region $(REGION)

dbt-sample: ## Record the warehouse sample that CI builds and tests dbt on (rows chosen in dbt/sample/selection.yml)
	$(COMPOSE) --profile tools run --rm toolbox python -m core.cli record-dbt-sample

connectors: ## List available connectors and regions
	$(COMPOSE) exec airflow-scheduler python -m core.cli list

test: ## Run unit tests (+ DAG integrity) inside the dev image
	$(COMPOSE) --profile tools run --rm toolbox pytest

lint: ## Lint and format check, report only (same as CI)
	$(COMPOSE) --profile tools run --rm toolbox bash -c "ruff check --no-fix . && ruff format --check ."

typecheck: ## Type-check core and api with mypy (same as CI)
	$(COMPOSE) --profile tools run --rm toolbox mypy

# sqlfluff's dbt templater compiles every model with dbt against the platform's warehouse, which must be up (`make up`)
# and is only read. dbt writes its target and logs to /tmp, like DBT_ARGS: the container's user cannot write into the
# mounted checkout.
SQLFLUFF = $(COMPOSE) --profile tools run --rm -w /opt/project/dbt \
	-e DBT_TARGET=prod -e DBT_TARGET_PATH=/tmp/dbt/target -e DBT_LOG_PATH=/tmp/dbt/logs toolbox /opt/dbt-venv/bin/sqlfluff

sqlfluff: ## Lint the dbt models with sqlfluff (same as CI). One model: make sqlfluff SQL=models/marts/x.sql
	$(SQLFLUFF) lint $(or $(SQL),models)

sqlfluff-fix: ## Apply sqlfluff's fixes to the dbt models (or SQL=one file)
	$(SQLFLUFF) fix $(or $(SQL),models)

format: ## Apply ruff fixes (including unsafe ones) and format
	$(COMPOSE) --profile tools run --rm toolbox bash -c "ruff check . && ruff format ."

DBT = cd /opt/project/dbt && /opt/dbt-venv/bin/dbt
DBT_DIRS = --profiles-dir . --target-path /tmp/dbt/target --log-path /tmp/dbt/logs
# The target of the platform: without it, dbt builds in the development database (dbt/profiles.yml).
DBT_ARGS = --target prod $(DBT_DIRS)

dbt: ## Run dbt source freshness (warnings only) and dbt build against the warehouse
	$(COMPOSE) exec airflow-scheduler bash -c "($(DBT) source freshness $(DBT_ARGS) || true) && $(DBT) build $(DBT_ARGS)"

dbt-full-refresh: ## Rebuild every dbt model from scratch (incremental ones included)
	$(COMPOSE) exec airflow-scheduler bash -c "$(DBT) build --full-refresh $(DBT_ARGS)"

# The development environment (specs/002): a database and two buckets of its own, named in config/dev.env, in the
# containers of the platform, which must be running. The toolbox mounts the checkout make runs from, so a branch can
# be developed in another checkout than the platform's; --no-deps never recreates the platform's containers from it.
DEV = $(COMPOSE) --profile tools run --rm --no-deps --env-from-file config/dev.env toolbox
DEV_DB = $(shell sed -n 's/^WAREHOUSE_DB=//p' config/dev.env)

dev-db: ## Create the development database, or empty it, and load the warehouse sample of dbt/sample
	$(COMPOSE) exec -T postgres sh -c 'psql -U postgres -d $(DEV_DB) -c "" 2> /dev/null || createdb -U postgres -O "$$WAREHOUSE_USER" $(DEV_DB)'
	$(DEV) python -m core.cli dev-db

dev-dbt: ## dbt build in the development database: make dev-dbt [SELECT=+fct_weather_daily]
	$(DEV) bash -c "$(DBT) build --target dev $(DBT_DIRS) $(if $(SELECT),--select $(SELECT))"

dev-run: ## Run connectors with their real APIs into the development environment: make dev-run CONNECTORS=open_meteo DAYS=2
	$(DEV) python -m core.cli run --connectors $(subst $(comma),$(space),$(CONNECTORS)) --days $(DAYS) --region $(REGION) --no-catch-up

psql: ## Open psql on the warehouse
	$(COMPOSE) exec postgres psql -U postgres -d warehouse

# Terraform and tflint run in their official images: nothing to install, and no AWS account or credentials needed.
TF_DIR = $(CURDIR)/infra/terraform
TERRAFORM = docker run --rm -v "$(TF_DIR)":/tf -w /tf -v mdp-tf-plugins:/plugins -e TF_PLUGIN_CACHE_DIR=/plugins \
	hashicorp/terraform:1.16.6
TFLINT = docker run --rm -v "$(TF_DIR)":/data -w /data -v mdp-tflint-plugins:/plugins -e TFLINT_PLUGIN_DIR=/plugins \
	ghcr.io/terraform-linters/tflint:v0.64.0

tf-check: ## Terraform fmt, validate, tflint and tests against a mocked AWS (no account, no cost; same as CI)
	$(TERRAFORM) fmt -check -recursive
	$(TERRAFORM) init -backend=false -input=false
	$(TERRAFORM) validate
	$(TFLINT) --init
	$(TFLINT) --recursive
	$(TERRAFORM) test

tf-fmt: ## Format the Terraform files
	$(TERRAFORM) fmt -recursive

screenshots: ## Screenshot the web and Grafana dashboards into docs/img (Playwright in Docker, stack running)
	docker run --rm --network host -v "$(CURDIR)":/work -w /work mcr.microsoft.com/playwright/python:v1.55.0-noble \
		bash -c "pip install -q playwright==1.55.0 && python scripts/web_screenshots.py docs/img/web && python scripts/grafana_screenshots.py docs/img/grafana"

e2e: ## End-to-end check of the running platform, not of this branch: run the DAG twice and assert idempotency
	./scripts/e2e.sh
