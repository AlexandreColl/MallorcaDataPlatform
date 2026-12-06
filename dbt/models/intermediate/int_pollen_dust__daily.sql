-- Pollen, Saharan dust and UV of every Open-Meteo model point per local day (CAMS Europe, ~11 km), unrounded: the
-- daily means and maxima that fct_pollen_dust_daily publishes and int_dust__daily sums up for the island. Values
-- marked suspect do not count.
with hourly as (
    select
        entity as point,
        local_date,
        metric,
        value
    from {{ ref('stg_open_meteo__observations') }}
    where
        metric in ('olive_pollen', 'grass_pollen', 'dust', 'uv_index')
        and not is_missing
        and not is_suspect
)

select
    point,
    local_date,
    avg(value) filter (where metric = 'olive_pollen') as olive_pollen_mean,
    max(value) filter (where metric = 'olive_pollen') as olive_pollen_max,
    avg(value) filter (where metric = 'grass_pollen') as grass_pollen_mean,
    max(value) filter (where metric = 'grass_pollen') as grass_pollen_max,
    avg(value) filter (where metric = 'dust') as dust_mean_ugm3,
    max(value) filter (where metric = 'dust') as dust_max_ugm3,
    max(value) filter (where metric = 'uv_index') as uv_index_max
from hourly
group by point, local_date
