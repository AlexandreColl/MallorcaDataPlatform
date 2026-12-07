-- Postgres plans a query with the statistics of the tables it reads, and a table that dbt has just rebuilt has none
-- until autovacuum analyses it, up to a minute later. A model that reads it straight away is planned blind: on
-- 2026-12-07 fct_model_bias_daily, started one second after fct_weather_daily was rebuilt, ran for over an hour on a
-- select that takes 3 seconds with statistics. Every model calls this as a post-hook (dbt_project.yml): a table or an
-- incremental model is analysed in the transaction that builds it, before any model downstream starts. A view has
-- nothing to analyse, and an empty hook is not run.
{% macro analyze_if_table() %}
    {%- if config.get('materialized') in ['table', 'incremental'] -%}
        analyze {{ this }}
    {%- endif -%}
{% endmacro %}
