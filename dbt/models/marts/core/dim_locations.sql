-- One row per source and entity: its latest coordinates, its name and height, and when it has data (computed in
-- int_locations). The shared location dimension of the marts, the snapshot, Grafana and the API.
select
    source,
    entity,
    name,
    elevation_m,
    lat,
    lon,
    first_seen,
    last_seen,
    n_metrics
from {{ ref('int_locations') }}
