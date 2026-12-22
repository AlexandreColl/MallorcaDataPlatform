-- One row per source and entity: its latest coordinates, its name and height, and when it has data. dim_locations
-- publishes it; the station and buoy pairings read it here, so no intermediate model depends on a mart.
--
-- The coordinates are the ones of the newest value that has them, not an average: a relocated station moves at once,
-- and snap_locations records one change instead of a position that drifts every day while the old values age out.
-- An average also added float noise that the rounding turned into changes of a millionth of a degree.
--
-- A table, unlike the other intermediate models: it is one pass over all of silver (some 13 s on 17 million rows),
-- which a view would repeat for every model that reads it.
{{ config(materialized='table') }}

with series as (
    -- one pass over silver: each series with its span and the last time it came with coordinates
    select
        source,
        entity,
        metric,
        min(ts) as first_seen,
        max(ts) as last_seen,
        max(ts) filter (where lat is not null and lon is not null) as last_located
    from {{ ref('stg_silver__observations') }}
    where source not in {{ event_sources() }}  -- each earthquake is an event, not a location: see fct_earthquakes
    group by source, entity, metric
),

coverage as (
    select
        source,
        entity,
        min(first_seen) as first_seen,
        max(last_seen) as last_seen,
        count(*) as n_metrics
    from series
    group by source, entity
),

latest_located as (
    -- the series of each entity located most recently: its value at that time holds the current coordinates
    select distinct on (source, entity)
        source,
        entity,
        metric,
        last_located
    from series
    where last_located is not null
    order by source asc, entity asc, last_located desc, metric asc
),

positions as (
    select
        ll.source,
        ll.entity,
        -- 6 decimals is ~0.1 m: what a source publishes, without the binary tail of a double
        round(o.lat::numeric, 6)::double precision as lat,
        round(o.lon::numeric, 6)::double precision as lon
    from latest_located as ll
    cross join lateral (
        -- one lookup by the primary key of silver.observations
        select
            obs.lat,
            obs.lon
        from {{ ref('stg_silver__observations') }} as obs
        where
            obs.source = ll.source
            and obs.entity = ll.entity
            and obs.metric = ll.metric
            and obs.ts = ll.last_located
    ) as o
)

select
    c.source,
    c.entity,
    e.name,
    e.elevation_m,
    p.lat,
    p.lon,
    c.first_seen,
    c.last_seen,
    c.n_metrics
from coverage as c
left join positions as p on c.source = p.source and c.entity = p.entity
left join {{ ref('stg_silver__entities') }} as e on c.source = e.source and c.entity = e.entity
