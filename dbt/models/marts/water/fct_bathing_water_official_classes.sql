-- The official class of each sampling point of Mallorca per season (Ministerio de Sanidad, from the yearly reports
-- that Náyade lists, since 2012), with the class of the previous report and the change. The class is per sampling
-- point, as Spain reports it to the EU; `bathing_water` links a point to its water in Náyade. A point whose name is
-- no longer in Náyade (Palma Nova, Peguera and Cala Portals until 2020, Cala Mandia in 2021) keeps its own entity,
-- with no water and no coordinates.
with classes as (
    select
        entity as sampling_point,
        split_part(entity, '_', 1) as municipality,
        case when entity ~ '^[0-9]{5}_[0-9]+_PM[0-9]+$' then split_part(entity, '_', 2) end as bathing_water,
        extract(year from local_date)::integer as season,
        value::integer as official_class,
        lat,
        lon
    from {{ ref('stg_nayade__observations') }}
    where metric = 'official_class' and not is_missing
),

with_previous as (
    select
        *,
        lag(official_class) over (partition by sampling_point order by season) as previous_official_class,
        lag(season) over (partition by sampling_point order by season) as previous_season
    from classes
)

select
    c.sampling_point,
    c.bathing_water,
    coalesce(e.name, c.sampling_point) as name,
    c.municipality,
    d.name as municipality_name,
    c.lat,
    c.lon,
    c.season,
    c.official_class,
    case c.official_class
        when 4 then 'excellent'
        when 3 then 'good'
        when 2 then 'sufficient'
        when 1 then 'poor'
    end as official_quality,
    -- only against the report of the season before: a point missing from a report has no change that year
    case when c.previous_season = c.season - 1 then c.previous_official_class end as previous_official_class,
    case when c.previous_season = c.season - 1 then c.official_class - c.previous_official_class end
        as official_class_change
from with_previous as c
left join {{ ref('stg_silver__entities') }} as e on e.source = 'nayade' and c.sampling_point = e.entity
left join {{ ref('dim_municipalities') }} as d on c.municipality = d.municipality
