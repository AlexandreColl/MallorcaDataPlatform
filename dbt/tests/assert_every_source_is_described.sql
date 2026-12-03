-- Every source in silver needs a row in the dim_sources seed (label and kind used by Grafana).
-- It warns instead of failing: a source without its row is missing from the catalogue, but its absence must not skip
-- the marts of the other sources. The warning reaches Grafana (ops.dbt_runs), and tests/test_freshness_sla.py fails
-- in CI when a connector has no row.
{{ config(severity='warn') }}

select distinct source
from {{ ref('stg_silver__observations') }}
where source not in (select source from {{ ref('dim_sources') }})
