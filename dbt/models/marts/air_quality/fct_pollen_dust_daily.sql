-- Pollen, Saharan dust and UV of every Open-Meteo model point per local day (CAMS Europe, ~11 km; daily values from
-- int_pollen_dust__daily). The pollen level is that of the daily mean, as the aerobiology networks report it, with
-- the thresholds of the Red Española de Aerobiología (`vars.pollen_levels`). Before November 2023 CAMS served pollen
-- only in its season: the days outside it have no pollen value, not a zero.
select
    point,
    local_date,
    round(olive_pollen_mean::numeric, 1)::double precision as olive_pollen_mean,
    round(olive_pollen_max::numeric, 1)::double precision as olive_pollen_max,
    {{ pollen_level('olive_pollen_mean', 'olive_pollen') }} as olive_pollen_level,
    round(grass_pollen_mean::numeric, 1)::double precision as grass_pollen_mean,
    round(grass_pollen_max::numeric, 1)::double precision as grass_pollen_max,
    {{ pollen_level('grass_pollen_mean', 'grass_pollen') }} as grass_pollen_level,
    round(dust_mean_ugm3::numeric, 1)::double precision as dust_mean_ugm3,
    round(dust_max_ugm3::numeric, 1)::double precision as dust_max_ugm3,
    coalesce(dust_mean_ugm3 >= {{ var('dust_episode_ugm3') }}, false) as is_dust_over_threshold,
    round(uv_index_max::numeric, 1)::double precision as uv_index_max
from {{ ref('int_pollen_dust__daily') }}
