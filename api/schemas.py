"""Response models. They mirror the contracted dbt marts, so a contract change shows up here as well."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

# The status of a connector run (core.warehouse.RunStatus: the API image does not ship the pipeline).
RunStatus = Literal["running", "success", "failed", "unavailable"]
# The anomaly detectors (core.anomaly.runner.DETECTORS) and the correction methods (core.corrections.methods.METHODS):
# the API image has no `core`, so tests/test_names.py checks that these lists match.
Detector = Literal["robust_zscore", "seasonal_residual", "isolation_forest", "vote"]
CorrectionMethod = Literal["interpolation", "support", "profile"]
# The two transit networks: EMT Palma (the city buses) and CTM (the island: TIB buses, train and metro).
Network = Literal["emt_palma", "ctm"]
# A [lon, lat] point of a GeoJSON path or polygon.
Point = tuple[float, float]

NAME = "The name the source publishes (silver.entities); null when the identifier already reads as a name."


class Health(BaseModel):
    """Liveness of the API and of its warehouse connection."""

    status: str = Field(examples=["ok"])
    database: str = Field(examples=["ok"], description="`ok` or `unavailable`")
    version: str = Field(examples=["0.21.0"])


class Governance(BaseModel):
    """Who owns a source and under which terms it is used (the catalogue of sources, docs/data-governance.md)."""

    domain: str = Field(examples=["weather"], description="Subject area: weather, air, sea, mobility...")
    owner: str = Field(examples=["AEMET (Agencia Estatal de Meteorología)"], description="Publisher owning the data.")
    license: str = Field(examples=["CC BY 4.0"], description="Licence or reuse terms as the publisher states them.")
    terms_url: str = Field(examples=["https://www.aemet.es/es/nota_legal"])
    access: Literal["open", "api_key"]
    personal_data: bool = Field(description="Whether the source holds data about identifiable people.")
    classification: Literal["public", "internal", "restricted"]
    lifecycle: Literal["active", "history"] = Field(description="`history`: a closed series, no SLA on its age.")


class Sla(BaseModel):
    """The SLA agreed for a source and whether it is met now. Null means unknown (no target or nothing to judge)."""

    data_age_hours: int | None = Field(examples=[120], description="Maximum age of the newest value, in hours.")
    success_rate: float = Field(examples=[0.9], description="Minimum share of successful runs in 7 days (0-1).")
    age_met: bool | None
    success_met: bool | None
    met: bool | None = Field(description="False if either part is breached, true if a known part is met.")


class Source(BaseModel):
    """One data source, its health, its governance and its SLA (gold.source_health)."""

    source: str = Field(examples=["aemet"])
    label: str | None = Field(examples=["AEMET (estaciones oficiales)"])
    kind: str | None = Field(examples=["observation"])
    last_status: RunStatus | None = Field(
        examples=["success"],
        description="running, success, failed (our side) or unavailable (the source was down).",
    )
    last_run_at: datetime | None
    last_success_at: datetime | None
    last_loaded_day: date | None
    runs_7d: int
    failed_7d: int = Field(default=0, description="Runs in 7 days that failed on our side.")
    unavailable_7d: int = Field(default=0, description="Runs in 7 days whose source was down.")
    failure_rate_7d: float | None = Field(description="Share of the runs in 7 days that did not load (0-1).")
    latest_observation_ts: datetime | None
    data_age_hours: float | None
    observations: int
    governance: Governance
    sla: Sla

    @classmethod
    def from_row(cls, row: dict) -> Source:
        """Nest the flat columns of gold.source_health into ``governance`` and ``sla``."""
        governance = {name: row[name] for name in Governance.model_fields}
        sla = {
            "data_age_hours": row["sla_data_age_hours"],
            "success_rate": row["sla_success_rate"],
            "age_met": row["sla_age_met"],
            "success_met": row["sla_success_met"],
            "met": row["sla_met"],
        }
        flat = {name: row[name] for name in cls.model_fields if name not in {"governance", "sla"}}
        return cls(**flat, governance=Governance(**governance), sla=Sla(**sla))


class Location(BaseModel):
    """A place a source measures at (gold.dim_locations with its source from gold.dim_sources)."""

    source: str = Field(examples=["aemet"])
    label: str | None = Field(examples=["AEMET (estaciones oficiales)"])
    kind: str | None = Field(examples=["observation"], description="`observation`, `model`, `schedule`...")
    entity: str = Field(examples=["B278"])
    name: str | None = Field(default=None, examples=["Palma de Mallorca, Aeropuerto"], description=NAME)
    lat: float
    lon: float
    first_seen: datetime | None
    last_seen: datetime | None
    n_metrics: int


class Observation(BaseModel):
    """One value of a series in the common schema (gold.fct_observations)."""

    source: str = Field(examples=["aemet"])
    entity: str = Field(examples=["B278"])
    metric: str = Field(examples=["temperature_2m_mean"])
    ts: datetime
    value: float | None
    unit: str | None = Field(examples=["degC"])
    quality: str = Field(examples=["ok"], description="`ok`, `suspect` or `missing`")
    lat: float | None = None
    lon: float | None = None


class Series(BaseModel):
    """One daily series of a source: its entity, metric and coverage (gold.agg_daily_metrics)."""

    source: str = Field(examples=["aemet"])
    entity: str = Field(examples=["B278"])
    name: str | None = Field(default=None, examples=["Palma, Puerto"], description=NAME)
    metric: str = Field(examples=["temperature_2m_mean"])
    unit: str | None = Field(examples=["degC"])
    first_day: date
    last_day: date
    days: int = Field(description="Local days with at least one sample.")


class SeriesDay(BaseModel):
    """One local day of a series: its statistics, completeness and flagged values (gold.agg_daily_metrics)."""

    local_date: date
    samples: int = Field(description="Samples of the day, missing included.")
    valid: int = Field(description="Samples with a value.")
    suspect: int = Field(description="Samples a quality rule labelled suspect.")
    min_value: float | None = Field(description="Of the samples labelled ok.")
    avg_value: float | None
    max_value: float | None
    completeness: float | None = Field(description="Share of samples with a value (0-1).")
    anomalies: int = Field(description="Instants of the day flagged by an anomaly detector (silver.anomalies).")


class Anomaly(BaseModel):
    """A value flagged by an anomaly detector (silver.anomalies). Flags never change the observation."""

    source: str
    entity: str
    metric: str
    ts: datetime
    detector: Detector = Field(examples=["robust_zscore"])
    value: float | None
    expected: float | None
    score: float | None
    threshold: float | None


class Correction(BaseModel):
    """A proposed value for a station hour without a valid one (gold.fct_observations_corrected).

    Corrections never change the observation: the original value and quality come with the corrected one.
    """

    source: str = Field(examples=["socib"])
    entity: str = Field(examples=["parcbit"])
    name: str | None = Field(default=None, examples=["Parc Bit (Palma)"], description=NAME)
    metric: str = Field(examples=["temperature_2m"])
    ts: datetime
    unit: str | None = Field(examples=["degC"])
    original_quality: str = Field(examples=["missing"], description="`missing`, `suspect` or `absent` (no row)")
    original_value: float | None = Field(description="The suspect value; empty when it was missing or absent.")
    corrected_value: float
    method: CorrectionMethod = Field(
        examples=["support"], description="`interpolation` (gaps up to 3 h), `support` or `profile` (weekly cycle)"
    )
    support_source: str | None = Field(examples=["open_meteo"], description="Method `support`: the series used.")
    support_entity: str | None = Field(examples=["llucmajor"])
    bias: float | None = Field(description="Station minus support at that hour of the day, added to the support.")
    confidence: float = Field(ge=0, le=1, description="From the correlation, the distance and the gap length.")


class Page[T](BaseModel):
    """A page of results. Ask for the next one with ``offset=next_offset`` while it is not null."""

    items: list[T]
    limit: int
    offset: int
    next_offset: int | None = Field(description="Offset of the next page, or null on the last one.")


class WaterReservesMonth(BaseModel):
    """Groundwater reserves of Mallorca in one month (gold.fct_water_reserves_monthly)."""

    month: date
    hydrological_year: int = Field(description="September to August, named after the year it ends in.")
    reserves_pct: float = Field(description="Share of a full aquifer, island-wide.")
    change_1m_pts: float | None
    change_12m_pts: float | None
    same_month_mean_pct: float | None
    anomaly_pts: float | None = Field(description="Reserves minus the mean of the same calendar month.")
    aquifers: int | None
    aquifers_below_30_pct: int | None
    lowest_aquifer: str | None
    lowest_aquifer_pct: float | None


class Aquifer(BaseModel):
    """One groundwater body of Mallorca in the latest published month."""

    entity: str = Field(examples=["aquifer_1805m1"])
    code: str = Field(examples=["1805M1"])
    aquifer: str = Field(examples=["Pollença"])
    hydrogeological_unit: str = Field(examples=["Almadrava"])
    month: date
    reserves_pct: float | None
    change_12m_pts: float | None


class BathingWaterSeason(BaseModel):
    """One bathing water of Mallorca in one season (gold.fct_bathing_water_seasons, Náyade)."""

    bathing_water: str = Field(examples=["1038"], description="Náyade id of the bathing water.")
    name: str | None = Field(examples=["Playa dels Tamarells (Port de Pollença)"])
    municipality: str = Field(examples=["07042"], description="INE municipality code.")
    municipality_name: str | None = Field(examples=["Pollença"])
    sampling_points: int
    lat: float
    lon: float
    season: int = Field(examples=[2026])
    samples: int = Field(description="Point-days with a result that season.")
    last_sample_date: date | None
    worst_e_coli: int | None = Field(examples=[1291], description="Highest E. coli of the season (cfu/100 ml).")
    worst_enterococci: int | None = Field(description="Highest intestinal enterococci of the season (cfu/100 ml).")
    samples_not_fit: int = Field(description="Samples that came with advice against bathing or a ban.")
    restrictions: int
    bans: int
    restricted_days: int
    assessed_samples: int = Field(description="Samples of the four seasons the class is computed on.")
    assessed_seasons: int
    p95_e_coli: float | None
    p95_enterococci: float | None
    p90_e_coli: float | None
    p90_enterococci: float | None
    quality_class: int | None = Field(
        examples=[4],
        description="Directive 2006/7/EC: 4 excellent, 3 good, 2 sufficient, 1 poor; null below 16 samples.",
    )
    quality: str | None = Field(examples=["excellent"])
    previous_quality_class: int | None
    quality_class_change: int | None = Field(description="Against the previous season: +1 one class better.")
    official_season: int | None = Field(description="Season of the latest official report up to this one.")
    official_quality_class: int | None = Field(
        examples=[3], description="Worst official class of the water's points in that report (Ministerio de Sanidad)."
    )
    official_quality: str | None
    matches_official: bool | None = Field(description="The computed class equals the official one of the season.")


class BathingWaterYear(BaseModel):
    """The bathing waters of Mallorca as a whole in one season (gold.fct_bathing_water_island_yearly, Náyade)."""

    season: int
    bathing_waters: int
    classified: int = Field(description="Waters with at least 16 samples in their four-season set.")
    excellent: int
    good: int
    sufficient: int
    poor: int
    excellent_share: float | None = Field(examples=[0.92], description="Excellent / classified.")
    downgraded: int
    upgraded: int
    samples: int
    samples_not_fit: int
    samples_not_fit_share: float | None
    restrictions: int
    bans: int
    restricted_days: int
    worst_e_coli: int | None
    worst_enterococci: int | None
    official_points: int = Field(description="Sampling points in the official report of the season (since 2012).")
    official_excellent: int
    official_good: int
    official_sufficient: int
    official_poor: int
    official_excellent_share: float | None = Field(examples=[0.699], description="Excellent official points / points.")
    compared_with_official: int = Field(description="Waters with a computed and an official class of the season.")
    matching_official: int


class ClimateMonth(BaseModel):
    """Climate of Mallorca in one month from the AEMET stations (gold.fct_climate_monthly)."""

    month: date
    hydrological_year: int
    rain_stations: int
    rain_mm: float | None
    rain_same_month_mean_mm: float | None
    rain_anomaly: float | None = Field(description="Against the mean of the same month (0.2 = 20 % more).")
    rain_hydrological_year_mm: float | None
    rain_hydrological_year_mean_mm: float | None
    wet_days: float | None
    temperature_stations: int
    temperature_mean_c: float | None
    temperature_anomaly_c: float | None
    temperature_max_c: float | None
    hot_days: float | None
    same_month_years: int


class TourismMonth(BaseModel):
    """Balearic tourism in one month (gold.fct_tourism_monthly, Dataestur; cruises: the five APB ports together)."""

    month: date
    international_tourists: float | None
    international_spending_eur: float | None
    international_tourist_nights: float | None
    spending_per_tourist_eur: float | None
    hotel_guests: float | None
    hotel_nights: float | None
    hotel_average_stay_nights: float | None
    hotel_bed_occupancy_pct: float | None
    hotels_open: float | None
    hotel_staff: float | None
    airport_passengers: float | None
    cruise_passengers: float | None = Field(description="Cruise passengers of the Balearic port authority")
    cruise_calls: float | None
    cruise_passengers_per_call: float | None
    port_passengers: float | None = Field(description="All passengers of the port authority: ferries and cruises")
    international_tourists_yoy: float | None
    airport_passengers_yoy: float | None
    cruise_passengers_yoy: float | None


class ElectricityDay(BaseModel):
    """The Balearic electric system on one local day (gold.fct_electricity_daily, Red Eléctrica): energy in MWh.

    Generation below demand is what came through the link with the mainland.
    """

    local_date: date
    demand_mwh: float | None = Field(examples=[16250.4])
    demand_hours: int = Field(
        description="Hours with a demand value: 24 on a complete day, 23 or 25 when the clocks change."
    )
    peak_hour_demand_mwh: float | None = Field(description="Highest hourly demand of the day.")
    generation_total_mwh: float | None = Field(description="Electricity generated in the islands.")
    combined_cycle_mwh: float | None
    gas_turbine_mwh: float | None
    diesel_engines_mwh: float | None
    cogeneration_mwh: float | None
    non_renewable_waste_mwh: float | None
    renewable_waste_mwh: float | None
    solar_pv_mwh: float | None
    other_renewables_mwh: float | None
    co2_emissions_t: float | None = Field(description="CO2 emitted by the generation of the day, in tonnes.")
    co2_intensity_t_per_mwh: float | None = Field(description="Tonnes of CO2 per MWh generated.")
    renewable_share: float | None = Field(
        examples=[0.18], description="Share of solar, renewable waste and other renewables in the generation (0 to 1)."
    )
    net_import_mwh: float | None = Field(description="Demand minus generation: what came through the link.")


class ResourcesMonth(BaseModel):
    """Tourism, water, climate and electricity in one month, with anomalies (gold.fct_resources_monthly)."""

    month: date
    hydrological_year: int
    international_tourists: float | None
    tourists_anomaly: float | None
    international_spending_eur: float | None
    airport_passengers: float | None
    cruise_passengers: float | None
    cruise_passengers_anomaly: float | None
    hotel_bed_occupancy_pct: float | None
    electricity_demand_gwh: float | None
    electricity_demand_anomaly: float | None
    reserves_pct: float | None
    reserves_change_1m_pts: float | None
    reserves_anomaly_pts: float | None
    rain_mm: float | None
    rain_hydrological_year_mm: float | None
    rain_anomaly: float | None
    temperature_mean_c: float | None
    temperature_anomaly_c: float | None
    hot_days: float | None
    unemployed: int | None = Field(examples=[21480], description="People registered as unemployed (SEPE).")
    unemployed_per_1000_inhabitants: float | None
    unemployed_anomaly: float | None = Field(description="Against the mean of the same calendar month.")


class MobilityDay(BaseModel):
    """Scheduled public transport of one network in one day (gold.fct_bus_network_daily, fct_island_transit_daily)."""

    network: Network = Field(examples=["emt_palma"], description="`emt_palma` (Palma buses) or `ctm` (the island)")
    local_date: date
    is_weekend: bool
    stops: int
    stops_with_service: int
    scheduled_stop_calls: float | None = Field(description="Vehicles calling at a stop, summed over every stop.")
    avg_lines_per_served_stop: float | None
    busiest_stop: str | None
    busiest_stop_name: str | None = None
    busiest_stop_departures: float | None


class StopService(BaseModel):
    """The scheduled service of one stop on the latest day of its network."""

    network: Network = Field(examples=["ctm"])
    stop: str = Field(examples=["stop_1024"])
    name: str | None = Field(default=None, examples=["Jacint Verdaguer Estació (302)"], description=NAME)
    lat: float
    lon: float
    local_date: date
    departures: float | None
    lines: float | None


class BikeStation(BaseModel):
    """One BiciPalma station on the latest day with values (gold.fct_bike_stations_daily)."""

    station: str = Field(examples=["station_91733840"], description="GBFS `station_id` of the operator (Nextbike).")
    name: str | None = Field(default=None, examples=["01 PARC DE SES VELES"], description=NAME)
    lat: float
    lon: float
    local_date: date
    hours_observed: int = Field(description="Hours with at least one 5-minute snapshot.")
    bikes_available: float | None = Field(description="Mean free bikes over the day.")
    bikes_available_min: int | None
    bikes_available_max: int | None
    ebikes_available: float | None = Field(description="Mean free bikes with electric assist.")
    docks_available: float | None = Field(description="Mean free docks.")
    occupancy_pct: float | None = Field(description="Mean of bikes / (bikes + free docks), in %.")
    working_docks: int | None = Field(description="Bikes plus free docks at the hour they added up most.")
    hours_empty: int = Field(description="Hours in which the station ran out of bikes at some moment.")
    hours_full: int = Field(description="Hours in which it ran out of free docks.")
    largest_hourly_swing: int | None = Field(description="Largest maximum minus minimum of bikes in one hour.")


class BikesHour(BaseModel):
    """The whole BiciPalma system in one UTC hour (gold.fct_bike_stations_hourly, added up)."""

    ts: datetime = Field(description="Start of the UTC hour.")
    local_date: date
    local_hour: int = Field(description="Hour of the day in Mallorca.")
    stations: int = Field(description="Stations with a snapshot in the hour.")
    bikes_available: float | None = Field(description="Free bikes: the stations' hourly means, added up.")
    ebikes_available: float | None
    docks_available: float | None
    occupancy_pct: float | None = Field(description="Bikes / (bikes + free docks) of the whole system, in %.")
    stations_empty: int = Field(description="Stations that ran out of bikes at some moment of the hour.")
    stations_full: int = Field(description="Stations that ran out of free docks.")


class RouteGeometry(BaseModel):
    """The path of a line as a GeoJSON MultiLineString of [lon, lat] points: one polyline per direction."""

    type: Literal["MultiLineString"]
    coordinates: list[list[Point]]


class TransitRoute(BaseModel):
    """One line of a transit network with its path and its departures on the latest day of the network."""

    network: Network = Field(examples=["ctm"])
    route: str = Field(examples=["route_234"], description="Entity of the line's `scheduled_trips` series.")
    short_name: str = Field(examples=["101"])
    name: str = Field(examples=["101 · Port d'Andratx - Palma"])
    kind: str = Field(examples=["bus"], description="bus, train, metro or tram.")
    color: str | None = Field(default=None, examples=["#ea2423"], description="The colour the operator gives the line.")
    local_date: date | None
    trips: float | None = Field(description="Departures of the line that day.")
    geometry: RouteGeometry


class WeatherSourceDay(BaseModel):
    """Island-wide weather of one source in one day: the mean of its stations or points (gold.fct_weather_daily)."""

    source: str = Field(examples=["aemet"])
    source_label: str | None
    source_kind: str | None = Field(examples=["observation"], description="`observation` or `model`")
    local_date: date
    entities: int
    temperature_mean: float | None
    temperature_max: float | None
    temperature_min: float | None
    precipitation_mean: float | None
    wind_gust_max: float | None


class StationDay(BaseModel):
    """The weather of one station or model point on the latest day of its source (gold.fct_weather_daily)."""

    source: str = Field(examples=["aemet"])
    entity: str = Field(examples=["B228"])
    name: str | None = Field(default=None, examples=["Palma, Puerto"], description=NAME)
    lat: float
    lon: float
    local_date: date
    temperature_mean: float
    temperature_max: float | None
    temperature_min: float | None
    precipitation_sum: float | None
    wind_gust_max: float | None


class WeatherWarning(BaseModel):
    """An AEMET warning: one zone and phenomenon at one level for a period (gold.fct_weather_warnings)."""

    warning_id: str
    zone: str = Field(examples=["645403"])
    zone_name: str | None = Field(examples=["Interior de Mallorca"])
    zone_kind: str | None = Field(examples=["land"], description="`land` or `coast`")
    phenomenon: str = Field(examples=["rain"], description="`rain`, `storms`, `wind`, `coastal`, `max_temperature`...")
    level: int = Field(ge=1, le=3, description="1 yellow, 2 orange, 3 red.")
    start_ts: datetime
    end_ts: datetime


class WarningZone(BaseModel):
    """An AEMET warning zone of Mallorca with its polygon (gold.dim_warning_zones)."""

    zone: str = Field(examples=["645403"])
    name: str = Field(examples=["Interior de Mallorca"])
    kind: Literal["land", "coast"] = Field(examples=["land"], description="`land` or `coast`")
    polygon: list[Point] = Field(description="[lon, lat] vertices.")


class PopulationYear(BaseModel):
    """Population of a municipality of Mallorca on 1 January (gold.fct_population_yearly, INE municipal register)."""

    municipality: str = Field(examples=["07040"], description="INE municipality code.")
    municipality_name: str | None = Field(examples=["Palma"])
    year: int = Field(examples=[2025])
    population: int | None
    population_men: int | None
    population_women: int | None
    density_per_km2: float | None = Field(description="Inhabitants per km2.")
    population_change: int | None = Field(description="Change against the previous register (1996 for 1998).")
    population_change_pct: float | None = Field(description="Relative change (0.01 = +1 %).")


class TouristDwellings(BaseModel):
    """Tourist dwellings of a municipality of Mallorca in one reference month (gold.fct_tourist_dwellings, INE)."""

    municipality: str = Field(examples=["07042"], description="INE municipality code.")
    municipality_name: str | None = Field(examples=["Pollença"])
    reference_month: date = Field(examples=["2026-05-01"], description="Month the listings were counted in.")
    tourist_dwellings: int | None = Field(examples=[2344])
    tourist_beds: int | None = Field(examples=[14306])
    beds_per_dwelling: float | None = Field(examples=[6.1])
    population_year: int | None = Field(description="Register the ratios use (the latest up to the month).")
    dwellings_per_1000_inhabitants: float | None
    beds_per_100_inhabitants: float | None
    previous_month: date | None = Field(description="Reference month of the previous count.")
    dwellings_change: int | None = Field(description="Change against the previous count.")
    dwellings_change_pct: float | None = Field(description="Relative change (0.01 = +1 %).")


class UnemploymentMonth(BaseModel):
    """Registered unemployment of Mallorca in one month (gold.fct_unemployment_island_monthly, SEPE)."""

    month: date
    season: str | None = Field(
        examples=["winter"], description="`summer` (June-September), `winter` (November-February)."
    )
    municipalities: int
    suppressed_municipalities: int = Field(description="Municipalities whose total was published as `<5`.")
    unemployed: int | None = Field(examples=[24876])
    unemployed_men: int | None
    unemployed_women: int | None
    unemployed_under_25: int | None
    unemployed_45_plus: int | None
    unemployed_agriculture: int | None
    unemployed_industry: int | None
    unemployed_construction: int | None
    unemployed_services: int | None
    unemployed_no_previous_job: int | None
    services_share: float | None = Field(description="Share of the unemployed whose last job was in services.")
    population: int | None
    unemployed_per_1000_inhabitants: float | None
    unemployed_yoy: float | None = Field(description="Against the same month a year earlier (0.01 = +1 %).")
    same_month_mean: float | None
    unemployed_anomaly: float | None = Field(description="Against the mean of the same calendar month.")


class MunicipalUnemployment(BaseModel):
    """Registered unemployment of a municipality of Mallorca in one month (gold.fct_unemployment_monthly, SEPE)."""

    municipality: str = Field(examples=["07042"], description="INE municipality code.")
    municipality_name: str | None = Field(examples=["Pollença"])
    month: date
    season: str | None
    is_suppressed: bool = Field(description="The total was published as `<5` (1 to 4 people): `unemployed` is null.")
    unemployed: int | None = Field(examples=[275])
    unemployed_men: int | None
    unemployed_women: int | None
    unemployed_under_25: int | None
    unemployed_45_plus: int | None
    unemployed_agriculture: int | None
    unemployed_industry: int | None
    unemployed_construction: int | None
    unemployed_services: int | None
    unemployed_no_previous_job: int | None
    population_year: int | None = Field(description="Register the ratio uses (the latest up to the month).")
    population: int | None
    unemployed_per_1000_inhabitants: float | None = Field(examples=[15.6])
    unemployed_yoy: float | None
    unemployed_anomaly: float | None


class UnemploymentSeasonality(BaseModel):
    """Winter against summer unemployment in one year (gold.agg_unemployment_seasonality, SEPE)."""

    area: str = Field(examples=["mallorca"], description="`mallorca` or the INE code of a municipality.")
    area_name: str | None
    year: int
    summer_months: int
    winter_months: int
    summer_mean: float | None = Field(description="Mean of June to September.")
    winter_mean: float | None = Field(description="Mean of January, February, November and December.")
    lowest_month: int | None
    highest_month: int | None
    winter_summer_ratio: float | None = Field(
        examples=[1.6], description="Winter mean over summer mean; null for incomplete years."
    )


class HumanPressureDay(BaseModel):
    """People actually present in Mallorca on one day (gold.fct_human_pressure_daily, Ibestat IPH)."""

    local_date: date
    is_weekend: bool | None
    people_present: int = Field(examples=[1401167], description="Human Pressure Indicator: residents plus visitors.")
    residents: int | None = Field(examples=[960270], description="Population in the INE register of that year.")
    register_year: int | None = Field(examples=[2026], description="Year of the register (or the latest before).")
    people_over_residents: int | None = Field(description="People present minus residents.")
    pressure_ratio: float | None = Field(examples=[1.459], description="People present over residents.")


class Municipality(BaseModel):
    """A municipality of Mallorca with its boundary (gold.dim_municipalities, IGN)."""

    municipality: str = Field(examples=["07040"])
    name: str = Field(examples=["Palma"])
    lat: float
    lon: float
    area_km2: float
    polygon: list[list[Point]] = Field(description="Rings of [lon, lat] vertices; the largest first.")


class WeatherEpisode(BaseModel):
    """Consecutive days of heavy rain, strong wind or high waves on the island (gold.fct_weather_episodes)."""

    episode_id: str
    start_date: date
    end_date: date
    days: int
    episode_type: str = Field(examples=["rain + wind + sea"])
    peak_rain_mm: float | None
    peak_rain_station: str | None
    peak_rain_day: date | None
    max_stations_over_rain_threshold: int | None
    peak_gust_kmh: float | None
    peak_wave_m: float | None


class ModelBias(BaseModel):
    """Error of the weather model against one station (gold.agg_model_bias_by_station): model minus station.

    The ``_adjusted`` temperature errors compare the model at the height of the station (6.5 °C per km), so a
    mountain station measures the model and not the altitude.
    """

    station_source: str
    station: str
    station_name: str | None = Field(default=None, examples=["Escorca, Son Torrella"], description=NAME)
    model_point: str
    distance_km: float | None
    elevation_diff_m: float | None = Field(
        default=None, examples=[340.0], description="Height of the station minus that of the model cell, in metres."
    )
    days_compared: int
    temperature_bias_c: float | None
    temperature_mae_c: float | None
    temperature_rmse_c: float | None
    temperature_bias_adjusted_c: float | None = None
    temperature_mae_adjusted_c: float | None = None
    temperature_rmse_adjusted_c: float | None = None
    precipitation_bias_total_mm: float | None
    rain_day_agreement: float | None
    wind_speed_bias_kmh: float | None
    first_day: date | None
    last_day: date | None


class WaveModelBias(BaseModel):
    """Error of the wave model against one SOCIB buoy (gold.agg_wave_model_bias_by_buoy): model minus buoy."""

    buoy: str = Field(examples=["bahia_de_palma_buoy"])
    buoy_name: str | None = Field(default=None, examples=["Boya de la bahía de Palma"], description=NAME)
    model_point: str = Field(examples=["bahia_de_palma"])
    model_point_name: str | None = Field(default=None, examples=["Bahía de Palma"], description=NAME)
    distance_km: float | None
    hours_compared: int
    wave_height_buoy_mean_m: float | None
    wave_height_model_mean_m: float | None
    wave_height_bias_m: float | None = Field(description="Mean of model minus buoy, in metres.")
    wave_height_mae_m: float | None
    wave_height_rmse_m: float | None
    wave_height_correlation: float | None = Field(description="Pearson r of the hourly significant wave heights.")
    model_ratio: float | None = Field(description="Mean model height over mean buoy height.")
    first_ts: datetime | None
    last_ts: datetime | None


class SeaTemperatureModelBias(BaseModel):
    """Error of the sea temperature model against the satellite at one coastal point: model minus satellite.

    gold.agg_sst_model_bias_by_point compares the daily mean of Open-Meteo Marine with NOAA OISST on the same UTC day.
    """

    point: str = Field(examples=["bahia_de_palma"])
    name: str | None = Field(default=None, examples=["Bahía de Palma"], description=NAME)
    days_compared: int
    sst_satellite_mean_c: float | None
    sst_model_mean_c: float | None
    sst_bias_c: float | None = Field(description="Mean of model minus satellite, in °C: positive, the model is warmer.")
    sst_mae_c: float | None
    sst_rmse_c: float | None
    sst_correlation: float | None = Field(description="Pearson r of the daily temperatures.")
    first_day: date | None
    last_day: date | None


class AirQualityNow(BaseModel):
    """The latest hour of one air quality station or model point (gold.air_quality_hourly)."""

    source: str = Field(examples=["eea_air_quality"])
    entity: str = Field(examples=["bellver"])
    name: str | None = Field(default=None, examples=["Bellver (Palma)"], description=NAME)
    lat: float | None
    lon: float | None
    ts: datetime
    pm2_5: float | None
    pm10: float | None
    no2: float | None
    o3: float | None
    so2: float | None = Field(description="Only some stations measure it; the model has none.")
    eaqi_band: int = Field(description="European AQI band, 1 (good) to 6 (extremely poor), from the worst pollutant.")
    eaqi_label: str | None = Field(examples=["fair"])


class SeaHour(BaseModel):
    """Sea conditions at one coastal point in one hour (gold.fct_sea_conditions_hourly)."""

    point: str
    name: str | None = Field(default=None, examples=["Bahía de Palma"], description=NAME)
    lat: float | None
    lon: float | None
    ts: datetime
    wave_height_m: float | None
    wave_period_s: float | None
    swell_height_m: float | None
    sea_temperature_c: float | None


class SeaTemperatureDay(BaseModel):
    """Satellite sea surface temperature at one coastal point on one day (gold.fct_sea_temperature_daily, OISST)."""

    point: str
    name: str | None = Field(default=None, examples=["Bahía de Palma"], description=NAME)
    lat: float | None = Field(description="Centre of the 0.25 degree cell.")
    lon: float | None
    day: date = Field(description="UTC day the analysis describes.")
    sst_c: float | None = Field(examples=[21.54])
    is_preliminary: bool = Field(description="True until the final value replaces it, about 16 days later.")
    sst_climatology_c: float | None = Field(description="1991-2020 mean of the same day of the year, smoothed.")
    sst_p90_c: float | None = Field(description="90th percentile of the same day of the year: the heatwave threshold.")
    sst_anomaly_c: float | None
    is_marine_heatwave: bool = Field(description="Part of a marine heatwave (Hobday et al., 2016).")
    heatwave_id: str | None


class MarineHeatwave(BaseModel):
    """One marine heatwave at a coastal point: 5 or more days above the 90th percentile (gold.fct_marine_heatwaves)."""

    heatwave_id: str
    point: str
    name: str | None = Field(default=None, examples=["Bahía de Palma"], description=NAME)
    start_date: date
    end_date: date
    days: int
    peak_day: date | None
    peak_sst_c: float | None
    max_intensity_c: float | None = Field(description="Highest anomaly against the climatology (°C).")
    mean_intensity_c: float | None
    cumulative_intensity_c_days: float | None = Field(description="Sum of the daily anomalies (°C x days).")
    category: Literal["moderate", "strong", "severe", "extreme"] = Field(description="Hobday et al. (2018).")
    has_preliminary_days: bool


PollenLevel = Literal["none", "low", "moderate", "high"]


class PollenDustDay(BaseModel):
    """Pollen, Saharan dust and UV of one model point on one local day (gold.fct_pollen_dust_daily, CAMS)."""

    point: str
    name: str | None = Field(default=None, examples=["Palma"], description=NAME)
    local_date: date
    olive_pollen_mean: float | None = Field(description="Daily mean of olive pollen (grains/m³).")
    olive_pollen_max: float | None = Field(description="Highest hour of the day (grains/m³).")
    olive_pollen_level: PollenLevel | None = Field(
        description="Level of the daily mean (Red Española de Aerobiología): low 1-50, moderate 51-200, high > 200."
    )
    grass_pollen_mean: float | None = Field(description="Daily mean of grass pollen (grains/m³).")
    grass_pollen_max: float | None
    grass_pollen_level: PollenLevel | None = Field(
        description="Level of the daily mean (Red Española de Aerobiología): low 1-25, moderate 26-50, high > 50."
    )
    dust_mean_ugm3: float | None = Field(description="Daily mean of Saharan dust near the ground (µg/m³).")
    dust_max_ugm3: float | None
    is_dust_over_threshold: bool = Field(description="The point alone reaches the dust episode threshold (25 µg/m³).")
    uv_index_max: float | None = Field(description="Highest UV index of the day (since August 2022).")


class DustEpisode(BaseModel):
    """A Saharan dust episode and the PM10 of the official stations during it (gold.fct_dust_episodes)."""

    episode_id: str
    start_date: date
    end_date: date
    days: int
    peak_day: date
    peak_point: str
    peak_point_name: str | None = Field(default=None, examples=["Palma"], description=NAME)
    peak_dust_ugm3: float | None = Field(description="Highest daily mean dust of a model point (µg/m³).")
    mean_dust_ugm3: float | None = Field(description="Mean dust of the island over the episode (µg/m³).")
    max_hourly_dust_ugm3: float | None
    stations: int = Field(description="EEA stations with PM10 both in the episode and on the days around it.")
    station_pm10_ugm3: float | None = Field(description="Their mean PM10 during the episode (µg/m³).")
    baseline_pm10_ugm3: float | None = Field(description="Their mean PM10 on the days without dust within 15 days.")
    pm10_excess_ugm3: float | None = Field(description="How much higher the station PM10 is during the episode.")
    model_pm10_ugm3: float | None = Field(description="CAMS PM10 at the nearest model points during the episode.")
    model_bias_ugm3: float | None = Field(description="CAMS minus stations during the episode (positive = higher).")


class DustPm10Station(BaseModel):
    """PM10 of an official station on dust days and on the other days (gold.agg_dust_pm10_by_station)."""

    station: str
    name: str | None = Field(default=None, examples=["Bellver"], description=NAME)
    model_point: str | None
    dust_days: int
    other_days: int
    pm10_dust_days_ugm3: float | None
    pm10_other_days_ugm3: float | None
    pm10_excess_ugm3: float | None = Field(description="Dust days minus the other days (µg/m³).")
    model_bias_dust_days_ugm3: float | None = Field(description="CAMS minus station on dust days (µg/m³).")
    model_bias_other_days_ugm3: float | None
    first_day: date | None
    last_day: date | None


class SeaTemperatureMonth(BaseModel):
    """The sea around Mallorca in one month, from the satellite (gold.fct_sea_temperature_monthly, OISST)."""

    month: date
    points: int
    days_reported: int
    sst_mean_c: float | None
    sst_climatology_c: float | None = Field(description="1991-2020 climatology of the same days.")
    sst_anomaly_c: float | None
    heatwave_days: float | None = Field(description="Marine heatwave days, mean of the coastal points.")
    days_with_heatwave: int = Field(description="Days with a marine heatwave at any coastal point.")
    has_preliminary_days: bool


class Earthquake(BaseModel):
    """One earthquake located by the IGN, in its latest revision (gold.fct_earthquakes)."""

    event_id: str
    ts: datetime
    lat: float
    lon: float
    magnitude: float | None
    depth_km: float | None
    distance_to_palma_km: float | None


class QualityRule(BaseModel):
    """The latest check of one quality rule on one source (gold.data_quality_summary)."""

    source: str
    rule: str = Field(examples=["range"])
    target: str = Field(examples=["temperature_2m_mean"])
    checked: int
    failed: int
    passed: bool
    failed_ratio: float | None
    checked_at: datetime | None


class AnomaliesDay(BaseModel):
    """How many values one detector flagged in one local day (silver.anomalies)."""

    local_date: date
    detector: Detector = Field(examples=["robust_zscore"])
    anomalies: int


class DetectorBenchmark(BaseModel):
    """How one detector did against one kind of injected fault, in the latest benchmark of a source.

    From ``make evaluate`` (gold.fct_anomaly_evaluations). ``fault = "all"`` holds the totals, the precision and the
    false alarms; the rows of each fault kind only say how many of its faults were caught.
    """

    source: str = Field(examples=["socib"])
    detector: Detector = Field(examples=["vote"])
    fault: Literal["spike", "frozen", "drift", "shift", "all"]
    events: int = Field(description="Faults injected.")
    events_detected: int = Field(description="Faults with at least one of their values flagged.")
    event_recall: float | None = Field(description="Share of the faults caught.")
    recall: float | None = Field(description="Share of the changed values flagged.")
    precision: float | None = Field(description="Flags on injected values over all new flags (fault = all only).")
    false_alarms: int | None = Field(description="New flags on clean values (fault = all only).")
    window_start: date
    window_end: date
    evaluated_at: datetime


class Error(BaseModel):
    """Every error has the same shape."""

    code: str = Field(examples=["not_found"])
    message: str = Field(examples=["unknown source 'foo'"])


class ErrorResponse(BaseModel):
    """Body of every 4xx and 5xx response."""

    error: Error
