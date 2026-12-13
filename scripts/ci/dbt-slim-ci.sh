#!/usr/bin/env bash
# Slim CI for the dbt jobs of a pull request: build only what it changed (state:modified) plus its children, compared
# with the manifest of develop published by dbt-docs.yml. The warehouse has no marts yet, so `@` also builds every
# parent of those children: a test of a child (a relationship to another model) needs all of its parents to exist.
# `cautious`: a test runs only when every model it reads was built (a relationships test against a model outside the
# selection would query a table that does not exist).
#
# Sets DBT_SELECTION in $GITHUB_ENV and downloads the manifest into dbt/state. Without that manifest (first run,
# expired artifact) it sets nothing, and everything is built.
#   scripts/ci/dbt-slim-ci.sh   (needs GH_TOKEN with actions: read)
set -uo pipefail

run_id=$(gh run list --repo "$GITHUB_REPOSITORY" --workflow dbt-docs.yml --branch develop --status success \
  --limit 1 --json databaseId --jq '.[0].databaseId // empty' 2>/dev/null || true)  # no workflow run yet: full build
if [ -n "$run_id" ] && gh run download "$run_id" --repo "$GITHUB_REPOSITORY" --name dbt-manifest --dir dbt/state; then
  echo "DBT_SELECTION=--select @state:modified --state state --indirect-selection cautious" >> "$GITHUB_ENV"
  echo "Slim CI against develop (run $run_id)"
else
  echo "No manifest of develop: full build"
fi
