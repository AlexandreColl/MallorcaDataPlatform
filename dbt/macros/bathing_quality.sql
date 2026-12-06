{#- Name of a bathing water class of the Bathing Water Directive (2006/7/EC), as fct_bathing_water_seasons computes
    it and the annual report of Sanidad publishes it: 4 excellent, 3 good, 2 sufficient, 1 poor. -#}
{% macro bathing_quality(class) -%}
case {{ class }}
    when 4 then 'excellent'
    when 3 then 'good'
    when 2 then 'sufficient'
    when 1 then 'poor'
end
{%- endmacro %}
