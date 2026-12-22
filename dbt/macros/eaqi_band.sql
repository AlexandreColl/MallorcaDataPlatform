{#- The band of the European Air Quality Index (1 good ... 6 extremely poor) of one pollutant's hourly value, from the
    upper bounds in `vars.eaqi_bands`: a value on a bound belongs to the band below it. -#}
{% macro eaqi_band(column, pollutant) -%}
{%- set bounds = var('eaqi_bands')[pollutant] -%}
case
    when {{ column }} is null then null
    {%- for bound in bounds %}
    when {{ column }} <= {{ bound }} then {{ loop.index }}
    {%- endfor %}
    else {{ bounds | length + 1 }}
end
{%- endmacro %}
