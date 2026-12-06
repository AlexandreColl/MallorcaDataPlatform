{#- The municipal register (padrón) that applies to a year: that year's or, when it is not out yet, the latest one
    before it. A lateral subquery with `year` (of the register) and `population`, of one municipality or, without
    one, of the whole island. Join it with `left join {{ register_of_year(...) }} as p on true`. -#}
{% macro register_of_year(year, municipality=none) -%}
lateral (
    select
        y.year,
        sum(y.population)::integer as population
    from {{ ref('fct_population_yearly') }} as y
    where
        y.year <= {{ year }}
        {%- if municipality is not none %}
        and y.municipality = {{ municipality }}
        {%- endif %}
    group by y.year
    order by y.year desc
    limit 1
)
{%- endmacro %}
