"""Version 1 of the API: read-only endpoints over the gold marts."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from api import __version__
from api.export import MEDIA_TYPES, csv_chunks, parquet_bytes
from api.language import negotiate
from api.repository import Warehouse
from api.schemas import (
    AirQualityNow,
    AnomaliesDay,
    Anomaly,
    Aquifer,
    BathingWaterSeason,
    BathingWaterYear,
    BikesHour,
    BikeStation,
    ClimateMonth,
    Correction,
    CorrectionMethod,
    Detector,
    DetectorBenchmark,
    DustEpisode,
    DustPm10Station,
    Earthquake,
    ElectricityDay,
    ErrorResponse,
    Health,
    HumanPressureDay,
    Location,
    MarineHeatwave,
    MobilityDay,
    ModelBias,
    Municipality,
    MunicipalUnemployment,
    Observation,
    Page,
    PollenDustDay,
    PopulationYear,
    QualityRule,
    ResourcesMonth,
    SeaHour,
    SeaTemperatureDay,
    SeaTemperatureModelBias,
    SeaTemperatureMonth,
    Series,
    SeriesDay,
    Source,
    StationDay,
    StopService,
    TourismMonth,
    TouristDwellings,
    TransitRoute,
    UnemploymentMonth,
    UnemploymentSeasonality,
    WarningZone,
    WaterReservesMonth,
    WaveModelBias,
    WeatherEpisode,
    WeatherSourceDay,
    WeatherWarning,
)

router = APIRouter(
    prefix="/v1",
    responses={422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)

# Marts rebuilt once a day by the DAG: their answers are cached (API_CACHE_SECONDS) and validated with an ETag.
CACHED_PATHS = (
    "/v1/water/reserves",
    "/v1/water/aquifers",
    "/v1/water/bathing",
    "/v1/water/bathing/island",
    "/v1/climate/monthly",
    "/v1/tourism/monthly",
    "/v1/tourism/dwellings",
    "/v1/resources/monthly",
    "/v1/unemployment/monthly",
    "/v1/unemployment/municipalities",
    "/v1/unemployment/seasonality",
    "/v1/sea/temperature/monthly",
    "/v1/population",
    "/v1/municipalities",
)

DEFAULT_PAGE_SIZE = 100
DEFAULT_DAYS = 7
WARNINGS_AHEAD_DAYS = 3


def get_warehouse(request: Request) -> Warehouse:
    """The repository built at start-up (replaced by a fake in tests)."""
    return request.app.state.warehouse


def get_max_page_size(request: Request) -> int:
    """Largest ``limit`` a client may ask for."""
    return request.app.state.settings.max_page_size


def answer_language(
    response: Response,
    accept_language: Annotated[
        str | None,
        Header(description="`es`, `ca` or `en` for the catalogue's labels and licences (Spanish by default)."),
    ] = None,
) -> str:
    """The language of the catalogue's texts in this answer, said in `Content-Language`.

    `Vary: Accept-Language` tells the browser, any proxy and the API's own cache to keep one answer per language.
    """
    language = negotiate(accept_language)
    response.headers["Content-Language"] = language
    response.headers["Vary"] = "Accept-Language"
    return language


WarehouseDep = Annotated[Warehouse, Depends(get_warehouse)]
LanguageDep = Annotated[str, Depends(answer_language)]
Limit = Annotated[int, Query(ge=1, description="Items per page (at most API_MAX_PAGE_SIZE, 1000 by default).")]
Offset = Annotated[int, Query(ge=0, description="Items to skip: the `next_offset` of the previous page.")]
Start = Annotated[datetime | None, Query(description="From this instant (included). Default: `end` minus 7 days.")]
End = Annotated[datetime | None, Query(description="Until this instant (excluded). Default: now.")]
FromMonth = Annotated[date | None, Query(alias="from", description="First month, e.g. 2025-09-01 (included).")]
ToMonth = Annotated[date | None, Query(alias="to", description="Last month (included).")]
FromDay = Annotated[date | None, Query(alias="from", description="First local day (included).")]
ToDay = Annotated[date | None, Query(alias="to", description="Last local day (included). Default: today.")]


def _window(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    """Default window (the last 7 days); instants without a time zone are read as UTC."""
    end = end or datetime.now(UTC)
    end = end if end.tzinfo else end.replace(tzinfo=UTC)
    start = start or end - timedelta(days=DEFAULT_DAYS)
    start = start if start.tzinfo else start.replace(tzinfo=UTC)
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "`start` must be before `end`")
    return start, end


def _days(start: date | None, end: date | None, default_days: int) -> tuple[date, date]:
    """A range of local days, both included: by default the last ``default_days`` days up to today."""
    end = end or datetime.now(UTC).date()
    start = start or end - timedelta(days=default_days - 1)
    if start > end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "`from` must not be after `to`")
    return start, end


def _page[T](items: list[T], limit: int, offset: int) -> Page[T]:
    """A page from ``limit + 1`` fetched rows: the extra row only says that there is a next page."""
    has_more = len(items) > limit
    return Page[T](items=items[:limit], limit=limit, offset=offset, next_offset=offset + limit if has_more else None)


def _check_limit(limit: int, max_page_size: int) -> None:
    if limit > max_page_size:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"`limit` must be at most {max_page_size}")


@router.get("/health", tags=["platform"])
def health(request: Request) -> Health:
    """Liveness of the API and of its connection to the warehouse (503 while the warehouse is down)."""
    ok = request.app.state.warehouse.db.ping()
    if not ok:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "warehouse unavailable")
    return Health(status="ok", database="ok", version=__version__)


@router.get("/sources", tags=["platform"])
def sources(warehouse: WarehouseDep, language: LanguageDep) -> list[Source]:
    """Every data source with its health (last run, failures, age of its newest value), owner, licence and SLA."""
    return [Source.from_row(row) for row in warehouse.sources(language=language)]


@router.get("/sources/{source}", tags=["platform"], responses={404: {"model": ErrorResponse}})
def source(source: str, warehouse: WarehouseDep, language: LanguageDep) -> Source:
    """One data source with its health, its governance and its SLA."""
    rows = warehouse.sources(source, language=language)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source '{source}'")
    return Source.from_row(rows[0])


@router.get("/locations", tags=["platform"])
def locations(
    warehouse: WarehouseDep,
    language: LanguageDep,
    source: Annotated[str | None, Query(description="Only this source.")] = None,
) -> list[Location]:
    """Every place with coordinates: stations, model points and stops. Series without a place are left out."""
    return [Location(**row) for row in warehouse.locations(source, language=language)]


@router.get("/observations", tags=["series"], responses={404: {"model": ErrorResponse}})
def observations(  # noqa: PLR0913 - one query parameter per filter
    request: Request,
    warehouse: WarehouseDep,
    source: Annotated[str, Query(description="Source, e.g. `aemet` (see /v1/sources).")],
    metric: Annotated[str | None, Query(description="Metric, e.g. `temperature_2m_mean`.")] = None,
    entity: Annotated[str | None, Query(description="Station, point, stop or aquifer.")] = None,
    start: Start = None,
    end: End = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    offset: Offset = 0,
) -> Page[Observation]:
    """Values of one source in a time range, oldest first, paginated."""
    _check_limit(limit, get_max_page_size(request))
    start, end = _window(start, end)
    if not warehouse.source_exists(source):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source '{source}'")
    rows = warehouse.observations(
        source=source, metric=metric, entity=entity, start=start, end=end, limit=limit + 1, offset=offset
    )
    return _page([Observation(**row) for row in rows], limit, offset)


@router.get(
    "/observations/export",
    tags=["series"],
    response_class=Response,
    responses={
        200: {"content": {"text/csv": {}, MEDIA_TYPES["parquet"]: {}}, "description": "The file."},
        404: {"model": ErrorResponse},
    },
)
def export_observations(  # noqa: PLR0913 - one query parameter per filter
    request: Request,
    warehouse: WarehouseDep,
    source: Annotated[str, Query(description="Source, e.g. `aemet` (see /v1/sources).")],
    metric: Annotated[str | None, Query(description="Metric, e.g. `temperature_2m_mean`.")] = None,
    entity: Annotated[str | None, Query(description="Station, point, stop or aquifer.")] = None,
    start: Start = None,
    end: End = None,
    format_: Annotated[Literal["csv", "parquet"], Query(alias="format", description="`csv` or `parquet`.")] = "csv",
) -> Response:
    """Every value of one source in a time range as a file, oldest first: the columns of /v1/observations.

    CSV is streamed as it is read; Parquet (zstd, ``ts`` as a UTC timestamp) is written in row groups. The range
    is limited to API_EXPORT_MAX_DAYS (366) and API_EXPORT_MAX_ROWS values (a million) per file.
    """
    settings = request.app.state.settings
    start, end = _window(start, end)
    if end - start > timedelta(days=settings.export_max_days):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"an export covers at most {settings.export_max_days} days"
        )
    if not warehouse.source_exists(source):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source '{source}'")
    count = warehouse.observations_count(source=source, metric=metric, entity=entity, start=start, end=end)
    if count > settings.export_max_rows:
        msg = f"{count} values, more than the {settings.export_max_rows} of an export: narrow the range or the series"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, msg)

    name = "_".join(p for p in (source, entity, metric, f"{start:%Y%m%d}-{end:%Y%m%d}") if p)
    headers = {"Content-Disposition": f'attachment; filename="{name}.{format_}"', "X-Total-Count": str(count)}
    rows = warehouse.observations_stream(source=source, metric=metric, entity=entity, start=start, end=end)
    if format_ == "parquet":
        return Response(parquet_bytes(rows), media_type=MEDIA_TYPES["parquet"], headers=headers)
    return StreamingResponse(csv_chunks(rows), media_type=MEDIA_TYPES["csv"], headers=headers)


@router.get("/series", tags=["series"], responses={404: {"model": ErrorResponse}})
def series(
    warehouse: WarehouseDep,
    source: Annotated[str, Query(description="Source, e.g. `aemet` (see /v1/sources).")],
) -> list[Series]:
    """Every daily series of a source: entity with its name, metric, unit and the days it covers."""
    if not warehouse.source_exists(source):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source '{source}'")
    return [Series(**row) for row in warehouse.series(source)]


@router.get("/series/daily", tags=["series"], responses={404: {"model": ErrorResponse}})
def series_daily(  # noqa: PLR0913 - one query parameter per filter
    warehouse: WarehouseDep,
    source: Annotated[str, Query(description="Source, e.g. `aemet`.")],
    entity: Annotated[str, Query(description="Station, point, stop or line (see /v1/series).")],
    metric: Annotated[str, Query(description="Metric, e.g. `temperature_2m_mean`.")],
    from_: FromDay = None,
    to: ToDay = None,
) -> list[SeriesDay]:
    """One series per local day: min, mean and max, completeness, suspect and flagged values (default: a year)."""
    start, end = _days(from_, to, 365)
    if not warehouse.source_exists(source):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source '{source}'")
    return [SeriesDay(**row) for row in warehouse.series_daily(source, entity, metric, start, end)]


@router.get("/anomalies", tags=["series"])
def anomalies(  # noqa: PLR0913 - one query parameter per filter
    request: Request,
    warehouse: WarehouseDep,
    source: Annotated[str | None, Query(description="Only this source.")] = None,
    detector: Annotated[Detector | None, Query(description="Only this detector.")] = None,
    start: Start = None,
    end: End = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    offset: Offset = 0,
) -> Page[Anomaly]:
    """Values flagged by the anomaly detectors in a time range, newest first, paginated."""
    _check_limit(limit, get_max_page_size(request))
    start, end = _window(start, end)
    rows = warehouse.anomalies(source=source, detector=detector, start=start, end=end, limit=limit + 1, offset=offset)
    return _page([Anomaly(**row) for row in rows], limit, offset)


@router.get("/corrections", tags=["series"])
def corrections(  # noqa: PLR0913 - one query parameter per filter
    request: Request,
    warehouse: WarehouseDep,
    source: Annotated[str | None, Query(description="Only this source: `socib` or `eea_air_quality`.")] = None,
    entity: Annotated[str | None, Query(description="Only this station.")] = None,
    method: Annotated[CorrectionMethod | None, Query(description="Only this method.")] = None,
    start: Start = None,
    end: End = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    offset: Offset = 0,
) -> Page[Correction]:
    """Proposed values for station hours without a valid one, newest first, paginated."""
    _check_limit(limit, get_max_page_size(request))
    start, end = _window(start, end)
    rows = warehouse.corrections(
        source=source, entity=entity, method=method, start=start, end=end, limit=limit + 1, offset=offset
    )
    return _page([Correction(**row) for row in rows], limit, offset)


@router.get("/water/reserves", tags=["monthly"])
def water_reserves(warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None) -> list[WaterReservesMonth]:
    """Groundwater reserves of Mallorca per month, with the anomaly against the same calendar month."""
    return [WaterReservesMonth(**row) for row in warehouse.monthly("water", from_, to)]


@router.get("/water/aquifers", tags=["monthly"])
def water_aquifers(warehouse: WarehouseDep) -> list[Aquifer]:
    """The 18 aquifers of Mallorca in the latest published month, lowest first, with their change in 12 months."""
    return [Aquifer(**row) for row in warehouse.aquifers()]


@router.get("/water/bathing", tags=["monthly"])
def bathing_waters(
    warehouse: WarehouseDep,
    season: Annotated[
        int | None, Query(ge=2000, le=2100, description="Bathing season (year); default: the latest one loaded.")
    ] = None,
) -> list[BathingWaterSeason]:
    """Every bathing water of Mallorca in one season, worst first (Náyade).

    Its samples, worst E. coli and enterococci, restrictions and the class of the Bathing Water Directive computed on
    that season and the three before it (a reproduction of the method, not the official classification).
    """
    return [BathingWaterSeason(**row) for row in warehouse.bathing_waters(season)]


@router.get("/water/bathing/island", tags=["monthly"])
def bathing_water_years(warehouse: WarehouseDep) -> list[BathingWaterYear]:
    """The bathing waters of Mallorca per season: how many in each class and the share of excellent ones (Náyade).

    Since 2012 each season also has the official classes of the sampling points (the ministry's yearly report),
    and from 2024 how many computed classes agree with them.
    """
    return [BathingWaterYear(**row) for row in warehouse.bathing_water_years()]


@router.get("/climate/monthly", tags=["monthly"])
def climate_monthly(warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None) -> list[ClimateMonth]:
    """Rainfall and temperature of the AEMET stations per month, with anomalies and the hydrological year."""
    return [ClimateMonth(**row) for row in warehouse.monthly("climate", from_, to)]


@router.get("/tourism/monthly", tags=["monthly"])
def tourism_monthly(warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None) -> list[TourismMonth]:
    """Balearic tourism per month: international tourists and spending, hotels and Palma airport."""
    return [TourismMonth(**row) for row in warehouse.monthly("tourism", from_, to)]


@router.get("/resources/monthly", tags=["monthly"])
def resources_monthly(warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None) -> list[ResourcesMonth]:
    """Tourism, water, climate and electricity per month, each with its anomaly against the same calendar month."""
    return [ResourcesMonth(**row) for row in warehouse.monthly("resources", from_, to)]


@router.get("/mobility/daily", tags=["mobility"])
def mobility_daily(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[MobilityDay]:
    """Scheduled service per day of the EMT Palma and CTM networks (default: the last 90 days)."""
    start, end = _days(from_, to, 90)
    return [MobilityDay(**row) for row in warehouse.mobility_daily(start, end)]


@router.get("/mobility/stops", tags=["mobility"])
def mobility_stops(
    warehouse: WarehouseDep,
    network: Annotated[Literal["emt_palma", "ctm"] | None, Query(description="Only this network.")] = None,
) -> list[StopService]:
    """Every stop with its scheduled departures and lines on the latest day of its network, busiest first."""
    return [StopService(**row) for row in warehouse.mobility_stops(network)]


@router.get("/mobility/routes", tags=["mobility"])
def mobility_routes(
    warehouse: WarehouseDep,
    network: Annotated[Literal["emt_palma", "ctm"] | None, Query(description="Only this network.")] = None,
) -> list[TransitRoute]:
    """Every bus, train and metro line with its path and its departures on the latest day of its network."""
    return [TransitRoute(**row) for row in warehouse.mobility_routes(network)]


@router.get("/mobility/bike-stations", tags=["mobility"])
def bike_stations(warehouse: WarehouseDep) -> list[BikeStation]:
    """Every BiciPalma station on the latest day with values: mean bikes and docks, occupancy, hours empty or full."""
    return [BikeStation(**row) for row in warehouse.bike_stations()]


@router.get("/mobility/bikes/hourly", tags=["mobility"])
def bikes_hourly(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[BikesHour]:
    """The whole BiciPalma system hour by hour (default: the last 7 days): bikes, docks and stations empty or full."""
    start, end = _days(from_, to, DEFAULT_DAYS)
    return [BikesHour(**row) for row in warehouse.bikes_hourly(start, end)]


@router.get("/weather/daily", tags=["environment"])
def weather_daily(
    warehouse: WarehouseDep, language: LanguageDep, from_: FromDay = None, to: ToDay = None
) -> list[WeatherSourceDay]:
    """Island-wide daily weather per source: the mean of its stations or model points (default: the last 30 days)."""
    start, end = _days(from_, to, 30)
    return [WeatherSourceDay(**row) for row in warehouse.weather_daily(start, end, language=language)]


@router.get("/weather/stations", tags=["environment"])
def weather_stations(
    warehouse: WarehouseDep,
    source: Annotated[
        Literal["aemet", "socib", "open_meteo"],
        Query(description="`aemet` (33 official stations), `socib` or `open_meteo` (the model)."),
    ] = "aemet",
    day: Annotated[
        date | None,
        Query(alias="date", description="Local day. Default: the latest with temperatures (AEMET is 2-3 days late)."),
    ] = None,
) -> list[StationDay]:
    """Every station of a source on one day: by default its latest with temperatures. A day without data is empty."""
    return [StationDay(**row) for row in warehouse.weather_stations(source, day)]


@router.get("/warnings", tags=["environment"])
def warnings(warehouse: WarehouseDep, start: Start = None, end: End = None) -> list[WeatherWarning]:
    """AEMET warnings of the zones of Mallorca that overlap the range (default: in force now or in the next 3 days)."""
    now = datetime.now(UTC)
    start, end = _window(start or now, end or now + timedelta(days=WARNINGS_AHEAD_DAYS))
    return [WeatherWarning(**row) for row in warehouse.warnings(start, end)]


@router.get("/unemployment/monthly", tags=["monthly"])
def unemployment_monthly(
    warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None
) -> list[UnemploymentMonth]:
    """Registered unemployment of Mallorca per month, by sex, age and sector (SEPE; default: every month).

    A month is published some two weeks after it ends. Since 2022 SEPE publishes every count from 1 to 4 as `<5`.
    """
    return [UnemploymentMonth(**row) for row in warehouse.monthly("unemployment", from_, to)]


@router.get("/unemployment/municipalities", tags=["monthly"])
def municipal_unemployment(
    warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None
) -> list[MunicipalUnemployment]:
    """Registered unemployment of every municipality of Mallorca per month (SEPE; default: the last 12 months)."""
    return [MunicipalUnemployment(**row) for row in warehouse.municipal_unemployment(from_, to)]


@router.get("/unemployment/seasonality", tags=["monthly"])
def unemployment_seasonality(
    warehouse: WarehouseDep,
    area: Annotated[
        str | None,
        Query(pattern=r"^(mallorca|07\d{3})$", description="`mallorca` or an INE municipality code (default: all)."),
    ] = None,
) -> list[UnemploymentSeasonality]:
    """Winter (November-February) against summer (June-September) unemployment per year, island first (SEPE)."""
    return [UnemploymentSeasonality(**row) for row in warehouse.unemployment_seasonality(area)]


@router.get("/tourism/dwellings", tags=["monthly"])
def tourist_dwellings(warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None) -> list[TouristDwellings]:
    """Tourist dwellings of every municipality of Mallorca per reference month (INE; default: every count).

    The INE counts the holiday rental listings twice a year, some six months after the month it counts.
    """
    return [TouristDwellings(**row) for row in warehouse.tourist_dwellings(from_, to)]


@router.get("/warnings/zones", tags=["environment"])
def warning_zones(warehouse: WarehouseDep) -> list[WarningZone]:
    """The AEMET warning zones of Mallorca (land and coastal waters) with their polygons."""
    return [WarningZone(**{**row, "polygon": json.loads(row["polygon"])}) for row in warehouse.warning_zones()]


@router.get("/population", tags=["population"])
def population(
    warehouse: WarehouseDep,
    from_year: Annotated[int | None, Query(alias="from", ge=1996, description="First year (included).")] = None,
    to_year: Annotated[int | None, Query(alias="to", le=2100, description="Last year (included).")] = None,
) -> list[PopulationYear]:
    """Population of every municipality of Mallorca on 1 January (INE municipal register; default: every year)."""
    first, last = from_year or 1996, to_year or 2100
    if first > last:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "`from` must not be after `to`")
    return [PopulationYear(**row) for row in warehouse.population(first, last)]


@router.get("/population/pressure", tags=["population"])
def human_pressure(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[HumanPressureDay]:
    """People actually present in Mallorca each day, residents plus visitors (Ibestat; default: the last 2 years).

    Ibestat publishes a month about two months later, so the newest day is about three months old.
    """
    start, end = _days(from_, to, 730)
    return [HumanPressureDay(**row) for row in warehouse.human_pressure(start, end)]


@router.get("/municipalities", tags=["population"])
def municipalities(warehouse: WarehouseDep) -> list[Municipality]:
    """The 53 municipalities of Mallorca with their area and boundary (IGN)."""
    return [Municipality(**{**row, "polygon": json.loads(row["polygon"])}) for row in warehouse.municipalities()]


@router.get("/weather/episodes", tags=["environment"])
def weather_episodes(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[WeatherEpisode]:
    """Episodes of heavy rain, strong wind or high waves, newest first (default: the last 365 days)."""
    start, end = _days(from_, to, 365)
    return [WeatherEpisode(**row) for row in warehouse.episodes(start, end)]


@router.get("/weather/model-bias", tags=["environment"])
def weather_model_bias(warehouse: WarehouseDep) -> list[ModelBias]:
    """How far the weather model is from each official station, worst first."""
    return [ModelBias(**row) for row in warehouse.model_bias()]


@router.get("/sea/model-bias", tags=["environment"])
def sea_model_bias(warehouse: WarehouseDep) -> list[WaveModelBias]:
    """How far the wave model (Open-Meteo Marine) is from each SOCIB buoy: bias, error and correlation."""
    return [WaveModelBias(**row) for row in warehouse.wave_model_bias()]


@router.get("/air-quality/latest", tags=["environment"])
def air_quality_latest(warehouse: WarehouseDep) -> list[AirQualityNow]:
    """The latest hour of each air quality station and model point, with its European AQI band."""
    return [AirQualityNow(**row) for row in warehouse.air_quality_latest()]


@router.get("/air-quality/pollen-dust", tags=["environment"])
def pollen_dust(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[PollenDustDay]:
    """Olive and grass pollen, Saharan dust and UV of every model point per day (default: the last 365 days).

    CAMS model (Open-Meteo): dust since 2018, pollen since October 2020 (only in its season until November 2023), UV
    since August 2022. The pollen level is that of the daily mean, with the thresholds of the Red Española de
    Aerobiología.
    """
    start, end = _days(from_, to, 365)
    return [PollenDustDay(**row) for row in warehouse.pollen_dust_daily(start, end)]


@router.get("/air-quality/dust-episodes", tags=["environment"])
def dust_episodes(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[DustEpisode]:
    """Saharan dust episodes that overlap the range, newest first, with the station PM10 (default: the last 3 years).

    A dust day is one whose mean CAMS dust over the island's model points reaches 25 µg/m³ (half the EU daily PM10
    limit). The PM10 of the EEA stations during the episode is compared with theirs on the days without dust around it.
    """
    start, end = _days(from_, to, 3 * 365)
    return [DustEpisode(**row) for row in warehouse.dust_episodes(start, end)]


@router.get("/air-quality/dust-pm10", tags=["environment"])
def dust_pm10(warehouse: WarehouseDep) -> list[DustPm10Station]:
    """What Saharan dust adds to the PM10 of each EEA station, and how the CAMS model errs on dust days and the rest."""
    return [DustPm10Station(**row) for row in warehouse.dust_pm10()]


@router.get("/sea/hourly", tags=["environment"])
def sea_hourly(warehouse: WarehouseDep, start: Start = None, end: End = None) -> list[SeaHour]:
    """Hourly waves and sea temperature at the coastal points (default: the last 7 days)."""
    start, end = _window(start, end)
    return [SeaHour(**row) for row in warehouse.sea_hourly(start, end)]


@router.get("/sea/temperature/daily", tags=["environment"])
def sea_temperature_daily(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[SeaTemperatureDay]:
    """Satellite sea temperature of the coastal points per day, with its anomaly (default: the last 90 days).

    NOAA OISST v2.1: the last two weeks are preliminary values, replaced by the final ones as they are published.
    """
    start, end = _days(from_, to, 90)
    return [SeaTemperatureDay(**row) for row in warehouse.sea_temperature_daily(start, end)]


@router.get("/sea/temperature/model-bias", tags=["environment"])
def sea_temperature_model_bias(warehouse: WarehouseDep) -> list[SeaTemperatureModelBias]:
    """How far the sea temperature of the model (Open-Meteo Marine) is from the satellite at each coastal point.

    Daily means against NOAA OISST on the same UTC day: bias, mean error, RMSE and correlation.
    """
    return [SeaTemperatureModelBias(**row) for row in warehouse.sea_temperature_model_bias()]


@router.get("/sea/temperature/monthly", tags=["monthly"])
def sea_temperature_monthly(
    warehouse: WarehouseDep, from_: FromMonth = None, to: ToMonth = None
) -> list[SeaTemperatureMonth]:
    """The sea around Mallorca per month since 1981: temperature, anomaly against 1991-2020 and heatwave days."""
    return [SeaTemperatureMonth(**row) for row in warehouse.monthly("sea_temperature", from_, to)]


@router.get("/sea/heatwaves", tags=["environment"])
def marine_heatwaves(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[MarineHeatwave]:
    """Marine heatwaves of the coastal points that overlap the range, newest first (default: the last 365 days)."""
    start, end = _days(from_, to, 365)
    return [MarineHeatwave(**row) for row in warehouse.marine_heatwaves(start, end)]


@router.get("/electricity/daily", tags=["energy"])
def electricity_daily(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[ElectricityDay]:
    """The Balearic electric system per day (Red Eléctrica; default: the last 365 days).

    Demand, generation by technology, renewable share, CO2 and the net import through the link with the mainland.
    """
    start, end = _days(from_, to, 365)
    return [ElectricityDay(**row) for row in warehouse.electricity_daily(start, end)]


@router.get("/earthquakes", tags=["environment"])
def earthquakes(warehouse: WarehouseDep, from_: FromDay = None, to: ToDay = None) -> list[Earthquake]:
    """Earthquakes located by the IGN in and around Mallorca, newest first (default: the last 10 years)."""
    start, end = _days(from_, to, 3650)
    return [Earthquake(**row) for row in warehouse.earthquakes(start, end)]


@router.get("/quality/rules", tags=["platform"])
def quality_rules(warehouse: WarehouseDep) -> list[QualityRule]:
    """The latest check of every quality rule on every source, failing ones first."""
    return [QualityRule(**row) for row in warehouse.quality_rules()]


@router.get("/anomalies/daily", tags=["series"])
def anomalies_daily(warehouse: WarehouseDep, start: Start = None, end: End = None) -> list[AnomaliesDay]:
    """Flagged values per local day and detector (default: the last 7 days)."""
    start, end = _window(start, end)
    return [AnomaliesDay(**row) for row in warehouse.anomalies_daily(start, end)]


@router.get("/anomalies/benchmark", tags=["series"])
def detector_benchmark(warehouse: WarehouseDep) -> list[DetectorBenchmark]:
    """How well each detector catches injected faults, from the latest ``make evaluate`` of every source.

    Real anomalies come unlabelled, so the benchmark injects known faults (spikes, frozen sensors, drifts, wrong
    clocks) into recent series and counts how many each detector flags. Empty until the benchmark has run.
    """
    return [DetectorBenchmark(**row) for row in warehouse.detector_benchmark()]
