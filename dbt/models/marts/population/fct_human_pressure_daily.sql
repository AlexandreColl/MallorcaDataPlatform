-- People actually present in Mallorca each day (Ibestat Human Pressure Indicator) against the people registered
-- there (INE municipal register on 1 January of that year, or the latest register before it). The difference is the
-- visitors present that day net of the residents who are away; the ratio is the island's load over its residents.
with pressure as (
    select
        local_date,
        extract(year from local_date)::int as year,
        value as people_present
    from {{ ref('stg_ibestat_iph__observations') }}
    where entity = 'mallorca' and not is_missing
)

select
    p.local_date,
    d.iso_day_of_week,
    d.is_weekend,
    p.people_present::int as people_present,
    r.year as register_year,
    r.population as residents,
    (p.people_present - r.population)::int as people_over_residents,
    (p.people_present / nullif(r.population, 0))::numeric(6, 3) as pressure_ratio
from pressure as p
left join {{ ref('dim_date') }} as d on p.local_date = d.date_day
left join {{ register_of_year("p.year") }} as r on true
