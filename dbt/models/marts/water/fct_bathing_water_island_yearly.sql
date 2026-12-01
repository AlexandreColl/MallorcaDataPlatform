-- The bathing waters of Mallorca as a whole per season (Náyade): how many were classified in each class of the
-- Bathing Water Directive (see fct_bathing_water_seasons, where the classes are computed), the share of excellent
-- ones among those classified, and the samples that came with advice against bathing and the restrictions. Next to
-- them, the official classes of the sampling points in the ministry's report of the season (since 2012): a season
-- has a row if it has samples (since 2023) or a report (up to the latest published).
with official as (
    select
        season,
        count(*) as official_points,
        count(*) filter (where official_class = 4) as official_excellent,
        count(*) filter (where official_class = 3) as official_good,
        count(*) filter (where official_class = 2) as official_sufficient,
        count(*) filter (where official_class = 1) as official_poor
    from {{ ref('fct_bathing_water_official_classes') }}
    group by season
),

matches as (
    select
        season,
        count(*) filter (where matches_official is not null) as compared,
        count(*) filter (where matches_official) as matching
    from {{ ref('fct_bathing_water_seasons') }}
    group by season
),

island as (
    select
        season,
        count(*) as bathing_waters,
        count(quality_class) as classified,
        count(*) filter (where quality_class = 4) as excellent,
        count(*) filter (where quality_class = 3) as good,
        count(*) filter (where quality_class = 2) as sufficient,
        count(*) filter (where quality_class = 1) as poor,
        count(*) filter (where quality_class_change < 0) as downgraded,
        count(*) filter (where quality_class_change > 0) as upgraded,
        sum(samples) as samples,
        sum(samples_not_fit) as samples_not_fit,
        sum(restrictions) as restrictions,
        sum(bans) as bans,
        sum(restricted_days) as restricted_days,
        max(worst_e_coli) as worst_e_coli,
        max(worst_enterococci) as worst_enterococci
    from {{ ref('fct_bathing_water_seasons') }}
    group by season
)

select
    coalesce(i.season, o.season) as season,
    coalesce(i.bathing_waters, 0)::integer as bathing_waters,
    coalesce(i.classified, 0)::integer as classified,
    coalesce(i.excellent, 0)::integer as excellent,
    coalesce(i.good, 0)::integer as good,
    coalesce(i.sufficient, 0)::integer as sufficient,
    coalesce(i.poor, 0)::integer as poor,
    round(i.excellent::numeric / nullif(i.classified, 0), 3)::numeric(6, 3) as excellent_share,
    coalesce(i.downgraded, 0)::integer as downgraded,
    coalesce(i.upgraded, 0)::integer as upgraded,
    coalesce(i.samples, 0)::integer as samples,
    coalesce(i.samples_not_fit, 0)::integer as samples_not_fit,
    round(i.samples_not_fit::numeric / nullif(i.samples, 0), 4)::numeric(6, 4) as samples_not_fit_share,
    coalesce(i.restrictions, 0)::integer as restrictions,
    coalesce(i.bans, 0)::integer as bans,
    coalesce(i.restricted_days, 0)::integer as restricted_days,
    i.worst_e_coli::integer as worst_e_coli,
    i.worst_enterococci::integer as worst_enterococci,
    coalesce(o.official_points, 0)::integer as official_points,
    coalesce(o.official_excellent, 0)::integer as official_excellent,
    coalesce(o.official_good, 0)::integer as official_good,
    coalesce(o.official_sufficient, 0)::integer as official_sufficient,
    coalesce(o.official_poor, 0)::integer as official_poor,
    round(o.official_excellent::numeric / nullif(o.official_points, 0), 3)::numeric(6, 3) as official_excellent_share,
    coalesce(m.compared, 0)::integer as compared_with_official,
    coalesce(m.matching, 0)::integer as matching_official
from island as i
full outer join official as o on i.season = o.season
left join matches as m on coalesce(i.season, o.season) = m.season
