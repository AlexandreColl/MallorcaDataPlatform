{#- Hydrological year of a month: September to August, named after the year it ends in (September 2025 to August
    2026 is 2026). The autumn rains refill the aquifers, so the water and climate marts add up rain over it. -#}
{% macro hydrological_year(month) -%}
(extract(year from {{ month }}) + case when extract(month from {{ month }}) >= 9 then 1 else 0 end)::integer
{%- endmacro %}
