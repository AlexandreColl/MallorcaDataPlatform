-- Hourly air quality per location with the band of the European Air Quality Index (1 = good ... 6 = extremely poor):
-- the band of the worst pollutant among PM2.5, PM10, NO2, O3 and SO2. The bands are those the EEA revised in 2024
-- (`eaqi_bands` in dbt_project.yml), on hourly values for every pollutant. A location that does not measure a
-- pollutant (the model has no SO2) is banded on the others.
with pivoted as (
    select
        source,
        entity,
        ts,
        max(value) filter (where metric = 'pm2_5') as pm2_5,
        max(value) filter (where metric = 'pm10') as pm10,
        max(value) filter (where metric = 'nitrogen_dioxide') as no2,
        max(value) filter (where metric = 'ozone') as o3,
        max(value) filter (where metric = 'sulphur_dioxide') as so2,
        max(value) filter (where metric = 'european_aqi') as european_aqi_model,
        bool_or(is_suspect) as has_suspect
    from {{ ref('fct_observations') }}
    where
        metric in ('pm2_5', 'pm10', 'nitrogen_dioxide', 'ozone', 'sulphur_dioxide', 'european_aqi')
        -- The GOIB history (two million station hours up to 2021) would make this table rebuild slowly every run;
        -- it is read monthly in fct_air_quality_monthly.
        and source <> 'goib_air_quality'
    group by source, entity, ts
),

banded as (
    select
        *,
        greatest(
            {{ eaqi_band('pm2_5', 'pm2_5') }},
            {{ eaqi_band('pm10', 'pm10') }},
            {{ eaqi_band('no2', 'no2') }},
            {{ eaqi_band('o3', 'o3') }},
            {{ eaqi_band('so2', 'so2') }}
        ) as eaqi_band
    from pivoted
)

select
    source,
    entity,
    ts,
    pm2_5,
    pm10,
    no2,
    o3,
    so2,
    european_aqi_model,
    eaqi_band,
    case eaqi_band
        when 1 then 'good' when 2 then 'fair' when 3 then 'moderate'
        when 4 then 'poor' when 5 then 'very poor' when 6 then 'extremely poor'
    end as eaqi_label,
    has_suspect
from banded
