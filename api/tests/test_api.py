from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api import __version__
from api.main import create_app
from api.schemas import (
    BathingWaterSeason,
    BathingWaterYear,
    MunicipalUnemployment,
    ResourcesMonth,
    TourismMonth,
    UnemploymentSeasonality,
)
from api.settings import Settings

TS = datetime(2026, 10, 27, 10, tzinfo=UTC)
SOURCE = {
    "source": "aemet", "label": "AEMET", "kind": "observation", "last_status": "success", "last_run_at": TS,
    "last_success_at": TS, "last_loaded_day": date(2026, 10, 25), "runs_7d": 7, "failed_7d": 0, "unavailable_7d": 1,
    "failure_rate_7d": Decimal("0.143"),
    "latest_observation_ts": TS, "data_age_hours": 26.5, "observations": 796474,
    "domain": "weather", "owner": "AEMET", "license": "Reutilización con cita", "terms_url": "https://www.aemet.es",
    "access": "api_key", "personal_data": False, "classification": "public", "lifecycle": "active",
    "sla_data_age_hours": 120, "sla_success_rate": Decimal("0.90"), "sla_age_met": True, "sla_success_met": True,
    "sla_met": True,
}  # fmt: skip
WATER = {
    "month": date(2026, 8, 1), "hydrological_year": 2026, "reserves_pct": 38.0, "change_1m_pts": -1.0,
    "change_12m_pts": -5.0, "same_month_mean_pct": 49.5, "anomaly_pts": -11.5, "aquifers": 18,
    "aquifers_below_30_pct": 7, "lowest_aquifer": "Son Real", "lowest_aquifer_pct": 9.0,
}  # fmt: skip

CORRECTION = {
    "source": "socib", "entity": "parcbit", "metric": "temperature_2m", "ts": TS, "unit": "degC",
    "original_quality": "missing", "original_value": None, "corrected_value": 17.4, "method": "support",
    "support_source": "open_meteo", "support_entity": "llucmajor", "bias": -1.2, "confidence": 0.71,
}  # fmt: skip


def observation(i):
    return {"source": "aemet", "entity": "B278", "metric": "temperature_2m_mean", "ts": TS, "value": 20.0 + i,
            "unit": "degC", "quality": "ok", "lat": 39.55, "lon": 2.73}  # fmt: skip


class FakeDatabase:
    """Answers by the table a query reads and records every query with its parameters."""

    def __init__(self, rows=None, *, up=True):
        self.rows = rows or {}
        self.up = up
        self.calls: list[tuple[str, dict]] = []

    def fetch_all(self, sql, params=None):
        self.calls.append((sql, dict(params or {})))
        for table, rows in self.rows.items():
            if table in sql:
                return rows(params) if callable(rows) else rows
        return []

    def stream(self, sql, params=None):
        return iter(self.fetch_all(sql, params))

    def ping(self):
        return self.up


def client(db, **settings):
    return TestClient(create_app(Settings(**settings), database=db))


@pytest.fixture
def db():
    return FakeDatabase({
        "gold.dim_sources": [{"?column?": 1}],
        "gold.source_health": lambda p: [SOURCE] if p["source"] in {None, "aemet"} else [],
        "gold.fct_water_reserves_monthly": [WATER],
        "gold.fct_observations": lambda p: [observation(i) for i in range(p["offset"], min(p["offset"] + p["limit"], 250))],  # noqa: E501
    })  # fmt: skip


def test_health_reports_the_warehouse(db):
    assert client(db).get("/v1/health").json() == {"status": "ok", "database": "ok", "version": __version__}

    down = client(FakeDatabase(up=False)).get("/v1/health")
    assert down.status_code == 503
    assert down.json() == {"error": {"code": "unavailable", "message": "warehouse unavailable"}}


def test_sources_and_one_source(db):
    api = client(db)

    assert api.get("/v1/sources").json()[0]["source"] == "aemet"
    one = api.get("/v1/sources/aemet").json()
    assert one["observations"] == 796474
    assert (one["failed_7d"], one["unavailable_7d"]) == (0, 1)  # a source that was down, apart from our failures
    assert one["governance"] == {
        "domain": "weather", "owner": "AEMET", "license": "Reutilización con cita", "terms_url": "https://www.aemet.es",
        "access": "api_key", "personal_data": False, "classification": "public", "lifecycle": "active",
    }  # fmt: skip
    assert one["sla"] == {"data_age_hours": 120, "success_rate": 0.9, "age_met": True, "success_met": True, "met": True}
    assert "sla_met" not in one
    missing = api.get("/v1/sources/nope")
    assert missing.status_code == 404
    assert missing.json()["error"] == {"code": "not_found", "message": "unknown source 'nope'"}


def test_locations_with_an_optional_source(db):
    location = {"source": "aemet", "label": "AEMET", "kind": "observation", "entity": "B278", "lat": 39.55,
                "lon": 2.73, "first_seen": TS, "last_seen": TS, "n_metrics": 10}  # fmt: skip
    db.rows = {"gold.dim_locations": [location], **db.rows}  # before gold.dim_sources, which the query joins
    api = client(db)

    assert api.get("/v1/locations").json()[0]["kind"] == "observation"
    assert db.calls[-1][1] == {"source": None, "language": "es"}
    api.get("/v1/locations", params={"source": "aemet"})
    assert db.calls[-1][1] == {"source": "aemet", "language": "es"}


def test_observations_are_paginated_with_one_extra_row(db):
    api = client(db)

    page = api.get("/v1/observations", params={"source": "aemet", "limit": 100}).json()

    assert len(page["items"]) == 100
    assert page["next_offset"] == 100
    sql, params = db.calls[-1]
    assert "gold.fct_observations" in sql
    assert params["limit"] == 101  # one more than asked: tells whether there is a next page
    last = api.get("/v1/observations", params={"source": "aemet", "limit": 100, "offset": 200}).json()
    assert len(last["items"]) == 50
    assert last["next_offset"] is None  # the fake has 250 rows: rows 200-249 are the last page


def test_observation_filters_and_default_window(db):
    client(db).get("/v1/observations", params={"source": "aemet", "metric": "temperature_2m_mean", "entity": "B278"})

    _, params = db.calls[-1]
    assert (params["metric"], params["entity"]) == ("temperature_2m_mean", "B278")
    assert (params["end"] - params["start"]).days == 7
    assert params["start"].tzinfo is not None


def test_naive_instants_are_utc(db):
    client(db).get("/v1/observations", params={"source": "aemet", "start": "2026-10-01T00:00", "end": "2026-10-02"})

    _, params = db.calls[-1]
    assert params["start"] == datetime(2026, 10, 1, tzinfo=UTC)
    assert params["end"] == datetime(2026, 10, 2, tzinfo=UTC)


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"source": "aemet", "limit": 0}, "limit: Input should be greater than or equal to 1"),
        ({"source": "aemet", "limit": 5000}, "`limit` must be at most 1000"),
        ({"source": "aemet", "start": "2026-10-02", "end": "2026-10-01"}, "`start` must be before `end`"),
        ({"source": "aemet", "start": "yesterday"}, "start: Input should be a valid datetime"),
        ({}, "source: Field required"),
    ],
)
def test_invalid_requests_share_one_error_shape(db, query, message):
    response = client(db).get("/v1/observations", params=query)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["message"].startswith(message)


def test_unknown_source_is_404_before_querying_observations():
    db = FakeDatabase()  # dim_sources answers nothing

    response = client(db).get("/v1/observations", params={"source": "nope"})

    assert response.status_code == 404
    assert not any("gold.fct_observations" in sql for sql, _ in db.calls)


def test_page_size_limit_comes_from_settings(db):
    assert (
        client(db, max_page_size=50).get("/v1/observations", params={"source": "aemet", "limit": 60}).status_code == 422
    )


def test_monthly_marts_filter_by_month(db):
    response = client(db).get("/v1/water/reserves", params={"from": "2026-01-01", "to": "2026-08-01"})

    assert response.json()[0]["anomaly_pts"] == -11.5
    sql, params = db.calls[-1]
    assert "gold.fct_water_reserves_monthly" in sql
    assert params == {"start": date(2026, 1, 1), "end": date(2026, 8, 1)}


@pytest.mark.parametrize(
    "path",
    [
        "/v1/climate/monthly",
        "/v1/tourism/monthly",
        "/v1/resources/monthly",
        "/v1/sea/temperature/monthly",
        "/v1/unemployment/monthly",
    ],
)
def test_every_monthly_mart_answers(db, path):
    response = client(db).get(path)

    assert response.status_code == 200
    assert response.json() == []


def test_tourism_months_carry_the_cruise_passengers():
    month = dict.fromkeys(TourismMonth.model_fields) | {
        "month": date(2026, 8, 1),
        "cruise_passengers": 393270.0,
        "cruise_calls": 122.0,
        "cruise_passengers_yoy": 0.0739,
    }
    db = FakeDatabase({"gold.fct_tourism_monthly": [month]})

    body = client(db).get("/v1/tourism/monthly", params={"from": "2026-08-01"}).json()

    assert body[0]["cruise_passengers"] == 393270
    assert body[0]["cruise_calls"] == 122
    assert body[0]["airport_passengers"] is None


def test_anomalies_filters(db):
    client(db).get("/v1/anomalies", params={"source": "open_meteo", "detector": "robust_zscore"})

    sql, params = db.calls[-1]
    assert "silver.anomalies" in sql
    assert (params["source"], params["detector"], params["limit"]) == ("open_meteo", "robust_zscore", 101)


def test_corrections_filters_and_page(db):
    db.rows = {"gold.fct_observations_corrected": [CORRECTION], **db.rows}  # before gold.fct_observations
    response = client(db).get("/v1/corrections", params={"source": "socib", "method": "support", "limit": 10})

    assert response.status_code == 200
    body = response.json()
    assert body["items"][0]["method"] == "support"
    assert body["items"][0]["original_value"] is None
    sql, params = db.calls[-1]
    assert "gold.fct_observations_corrected" in sql
    assert "is_corrected" in sql
    assert (params["source"], params["entity"], params["method"], params["limit"]) == ("socib", None, "support", 11)


def test_corrections_reject_an_unknown_method(db):
    response = client(db).get("/v1/corrections", params={"method": "magic"})

    assert response.status_code == 422
    assert db.calls == []


def test_openapi_documents_every_endpoint(db):
    paths = client(db).get("/openapi.json").json()["paths"]

    assert set(paths) == {
        "/v1/health", "/v1/sources", "/v1/sources/{source}", "/v1/observations", "/v1/anomalies", "/v1/corrections",
        "/v1/observations/export",
        "/v1/series", "/v1/series/daily",
        "/v1/water/reserves", "/v1/water/aquifers",         "/v1/water/bathing", "/v1/water/bathing/island",
        "/v1/climate/monthly", "/v1/tourism/monthly",
        "/v1/tourism/dwellings", "/v1/resources/monthly", "/v1/unemployment/monthly",
        "/v1/unemployment/municipalities", "/v1/unemployment/seasonality", "/v1/locations", "/v1/mobility/daily",
        "/v1/mobility/stops",
        "/v1/mobility/routes", "/v1/mobility/bike-stations", "/v1/mobility/bikes/hourly",
        "/v1/weather/daily",
        "/v1/weather/episodes", "/v1/weather/model-bias", "/v1/weather/stations", "/v1/air-quality/latest",
        "/v1/air-quality/pollen-dust", "/v1/air-quality/dust-episodes", "/v1/air-quality/dust-pm10",
        "/v1/sea/hourly", "/v1/sea/model-bias", "/v1/sea/temperature/daily", "/v1/sea/temperature/monthly",
        "/v1/sea/temperature/model-bias", "/v1/sea/heatwaves", "/v1/electricity/daily", "/v1/earthquakes",
        "/v1/warnings", "/v1/warnings/zones",
        "/v1/population",
        "/v1/population/pressure",
        "/v1/municipalities",
        "/v1/quality/rules", "/v1/anomalies/daily", "/v1/anomalies/benchmark",
    }  # fmt: skip


def test_only_get_is_allowed(db):
    response = client(db).post("/v1/sources")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_settings_from_environment():
    settings = Settings.from_env({"WAREHOUSE_HOST": "postgres", "API_DB_USER": "reader", "API_CORS_ORIGINS": "a, b"})

    assert (settings.host, settings.user, settings.cors_origins) == ("postgres", "reader", ("a", "b"))
    assert "default_transaction_read_only=on" in settings.conninfo


@pytest.mark.parametrize(
    ("path", "table"),
    [
        ("/v1/mobility/daily", "gold.fct_island_transit_daily"),
        ("/v1/mobility/stops", "gold.fct_observations"),
        ("/v1/mobility/routes", "gold.dim_routes"),
        ("/v1/mobility/bike-stations", "gold.fct_bike_stations_daily"),
        ("/v1/mobility/bikes/hourly", "gold.fct_bike_stations_hourly"),
        ("/v1/weather/daily", "gold.fct_weather_daily"),
        ("/v1/weather/stations", "gold.fct_weather_daily"),
        ("/v1/warnings", "gold.fct_weather_warnings"),
        ("/v1/warnings/zones", "gold.dim_warning_zones"),
        ("/v1/population", "gold.fct_population_yearly"),
        ("/v1/tourism/dwellings", "gold.fct_tourist_dwellings"),
        ("/v1/water/bathing", "gold.fct_bathing_water_seasons"),
        ("/v1/water/bathing/island", "gold.fct_bathing_water_island_yearly"),
        ("/v1/unemployment/monthly", "gold.fct_unemployment_island_monthly"),
        ("/v1/unemployment/municipalities", "gold.fct_unemployment_monthly"),
        ("/v1/unemployment/seasonality", "gold.agg_unemployment_seasonality"),
        ("/v1/population/pressure", "gold.fct_human_pressure_daily"),
        ("/v1/municipalities", "gold.dim_municipalities"),
        ("/v1/weather/episodes", "gold.fct_weather_episodes"),
        ("/v1/weather/model-bias", "gold.agg_model_bias_by_station"),
        ("/v1/air-quality/latest", "gold.air_quality_hourly"),
        ("/v1/air-quality/pollen-dust", "gold.fct_pollen_dust_daily"),
        ("/v1/air-quality/dust-episodes", "gold.fct_dust_episodes"),
        ("/v1/air-quality/dust-pm10", "gold.agg_dust_pm10_by_station"),
        ("/v1/sea/hourly", "gold.fct_sea_conditions_hourly"),
        ("/v1/sea/model-bias", "gold.agg_wave_model_bias_by_buoy"),
        ("/v1/sea/temperature/daily", "gold.fct_sea_temperature_daily"),
        ("/v1/sea/temperature/monthly", "gold.fct_sea_temperature_monthly"),
        ("/v1/sea/temperature/model-bias", "gold.agg_sst_model_bias_by_point"),
        ("/v1/sea/heatwaves", "gold.fct_marine_heatwaves"),
        ("/v1/electricity/daily", "gold.fct_electricity_daily"),
        ("/v1/earthquakes", "gold.fct_earthquakes"),
        ("/v1/quality/rules", "gold.data_quality_summary"),
        ("/v1/anomalies/daily", "silver.anomalies"),
        ("/v1/anomalies/benchmark", "gold.fct_anomaly_evaluations"),
    ],
)
def test_every_dashboard_endpoint_reads_its_mart(path, table):
    db = FakeDatabase()

    response = client(db).get(path)

    assert response.status_code == 200
    assert response.json() == []
    assert table in db.calls[-1][0]


def test_day_ranges_default_to_the_last_days_and_are_validated():
    db = FakeDatabase()
    api = client(db)

    api.get("/v1/weather/daily")
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 29  # 30 days, both included
    api.get("/v1/mobility/daily", params={"from": "2026-10-01", "to": "2026-10-31"})
    assert db.calls[-1][1] == {"start": date(2026, 10, 1), "end": date(2026, 10, 31)}

    response = api.get("/v1/earthquakes", params={"from": "2026-11-02", "to": "2026-11-01"})
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "`from` must not be after `to`"


def test_stops_filter_by_network_and_reject_an_unknown_one():
    db = FakeDatabase({"gold.fct_observations": [
        {"network": "ctm", "stop": "stop_1", "lat": 39.6, "lon": 2.9, "local_date": date(2026, 11, 4),
         "departures": 1028.0, "lines": 31.0},
    ]})  # fmt: skip
    api = client(db)

    assert api.get("/v1/mobility/stops", params={"network": "ctm"}).json()[0]["departures"] == 1028.0
    assert db.calls[-1][1] == {"network": "ctm"}
    assert api.get("/v1/mobility/stops", params={"network": "tram"}).status_code == 422


def test_bike_stations_come_with_their_day_and_the_system_by_hour_defaults_to_a_week():
    station = {
        "station": "station_91733840", "name": "01 PARC DE SES VELES", "lat": 39.566056, "lon": 2.659389,
        "local_date": date(2026, 11, 26), "hours_observed": 24, "bikes_available": Decimal("9.75"),
        "bikes_available_min": 4, "bikes_available_max": 14, "ebikes_available": Decimal("1.20"),
        "docks_available": Decimal("10.25"), "occupancy_pct": Decimal("48.8"), "working_docks": 20, "hours_empty": 0,
        "hours_full": 1, "largest_hourly_swing": 5,
    }  # fmt: skip
    db = FakeDatabase({"gold.fct_bike_stations_daily": [station]})
    api = client(db)

    (body,) = api.get("/v1/mobility/bike-stations").json()
    assert (body["name"], body["occupancy_pct"], body["hours_full"]) == ("01 PARC DE SES VELES", 48.8, 1)
    api.get("/v1/mobility/bikes/hourly")
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 6  # 7 days, both included


def test_warnings_default_to_the_next_days_and_zones_come_with_their_polygon():
    zone = {"zone": "645403", "name": "Interior de Mallorca", "kind": "land", "polygon": "[[2.93,39.81],[2.95,39.76]]"}
    db = FakeDatabase({"gold.dim_warning_zones": [zone]})
    api = client(db)

    api.get("/v1/warnings")
    params = db.calls[-1][1]
    assert round((params["end"] - params["start"]).total_seconds() / 86400) == 3
    assert api.get("/v1/warnings/zones").json()[0]["polygon"] == [[2.93, 39.81], [2.95, 39.76]]


def test_population_filters_by_year_and_municipalities_come_with_their_rings():
    palma = {
        "municipality": "07040",
        "name": "Palma",
        "lat": 39.58,
        "lon": 2.70,
        "area_km2": 208.6,
        "polygon": "[[[2.6,39.5],[2.7,39.6],[2.6,39.5]],[[2.9,39.15],[3.0,39.2],[2.9,39.15]]]",  # Cabrera too
    }
    db = FakeDatabase({"gold.dim_municipalities": [palma]})
    api = client(db)

    api.get("/v1/population")
    assert db.calls[-1][1] == {"from_year": 1996, "to_year": 2100}
    api.get("/v1/population", params={"from": 2015, "to": 2025})
    assert db.calls[-1][1] == {"from_year": 2015, "to_year": 2025}
    assert api.get("/v1/population", params={"from": 2025, "to": 2015}).status_code == 422
    assert api.get("/v1/population", params={"from": 1990}).status_code == 422
    assert len(api.get("/v1/municipalities").json()[0]["polygon"]) == 2


def test_municipal_unemployment_defaults_to_the_last_twelve_months():
    escorca = dict.fromkeys(MunicipalUnemployment.model_fields) | {
        "municipality": "07019",
        "municipality_name": "Escorca",
        "month": date(2026, 10, 1),
        "is_suppressed": True,
    }
    db = FakeDatabase({"gold.fct_unemployment_monthly": [escorca]})
    api = client(db)

    body = api.get("/v1/unemployment/municipalities").json()

    sql, params = db.calls[-1]
    assert params == {"start": None, "end": None}
    assert "interval '11 months'" in sql
    assert body[0]["is_suppressed"] is True
    assert body[0]["unemployed"] is None  # "<5" in the SEPE file: never stored as 5
    api.get("/v1/unemployment/municipalities", params={"from": "2006-01-01", "to": "2006-12-01"})
    assert db.calls[-1][1] == {"start": date(2006, 1, 1), "end": date(2006, 12, 1)}


def test_unemployment_seasonality_filters_by_area():
    mallorca = dict.fromkeys(UnemploymentSeasonality.model_fields) | {
        "area": "mallorca",
        "area_name": "Mallorca",
        "year": 2025,
        "summer_months": 4,
        "winter_months": 4,
        "winter_summer_ratio": 1.142,
    }
    db = FakeDatabase({"gold.agg_unemployment_seasonality": [mallorca]})
    api = client(db)

    assert api.get("/v1/unemployment/seasonality").json()[0]["winter_summer_ratio"] == 1.142
    assert db.calls[-1][1] == {"area": None}
    api.get("/v1/unemployment/seasonality", params={"area": "07042"})
    assert db.calls[-1][1] == {"area": "07042"}
    assert api.get("/v1/unemployment/seasonality", params={"area": "08019"}).status_code == 422


def test_resources_months_carry_the_unemployment():
    month = dict.fromkeys(ResourcesMonth.model_fields) | {
        "month": date(2026, 8, 1),
        "hydrological_year": 2026,
        "unemployed": 21879,
        "unemployed_anomaly": -0.437,
    }
    db = FakeDatabase({"gold.fct_resources_monthly": [month]})

    body = client(db).get("/v1/resources/monthly").json()

    assert (body[0]["unemployed"], body[0]["unemployed_anomaly"]) == (21879, -0.437)


def test_bathing_waters_default_to_the_latest_season():
    tamarells = dict.fromkeys(BathingWaterSeason.model_fields) | {
        "bathing_water": "1038",
        "municipality": "07042",
        "sampling_points": 3,
        "lat": 39.9,
        "lon": 3.08,
        "season": 2026,
        "samples": 27,
        "samples_not_fit": 2,
        "restrictions": 2,
        "bans": 0,
        "restricted_days": 4,
        "assessed_samples": 108,
        "assessed_seasons": 4,
        "quality_class": 3,
        "quality": "good",
    }
    db = FakeDatabase({"gold.fct_bathing_water_seasons": [tamarells]})
    api = client(db)

    body = api.get("/v1/water/bathing").json()

    assert db.calls[-1][1] == {"season": None}
    assert (body[0]["quality_class"], body[0]["quality"]) == (3, "good")
    api.get("/v1/water/bathing", params={"season": 2024})
    assert db.calls[-1][1] == {"season": 2024}
    assert api.get("/v1/water/bathing", params={"season": 1066}).status_code == 422


def test_bathing_water_years_carry_the_share_of_excellent_waters():
    year = dict.fromkeys(BathingWaterYear.model_fields) | {
        "season": 2026,
        "bathing_waters": 87,
        "classified": 87,
        "excellent": 80,
        "good": 5,
        "sufficient": 1,
        "poor": 1,
        "excellent_share": 0.92,
        "downgraded": 2,
        "upgraded": 1,
        "samples": 1065,
        "samples_not_fit": 30,
        "restrictions": 20,
        "bans": 5,
        "restricted_days": 60,
        "official_points": 113,
        "official_excellent": 79,
        "official_good": 27,
        "official_sufficient": 4,
        "official_poor": 3,
        "official_excellent_share": 0.699,
        "compared_with_official": 87,
        "matching_official": 75,
    }
    db = FakeDatabase({"gold.fct_bathing_water_island_yearly": [year]})

    assert client(db).get("/v1/water/bathing/island").json()[0]["excellent_share"] == 0.92


def test_tourist_dwellings_filter_by_reference_month():
    pollenca = {
        "municipality": "07042",
        "municipality_name": "Pollença",
        "reference_month": date(2026, 5, 1),
        "tourist_dwellings": 2344,
        "tourist_beds": 14306,
        "beds_per_dwelling": 6.1,
        "population_year": 2025,
        "dwellings_per_1000_inhabitants": 136.3,
        "beds_per_100_inhabitants": 83.2,
        "previous_month": date(2025, 11, 1),
        "dwellings_change": -41,
        "dwellings_change_pct": -0.0172,
    }
    db = FakeDatabase({"gold.fct_tourist_dwellings": [pollenca]})
    api = client(db)

    body = api.get("/v1/tourism/dwellings").json()
    assert db.calls[-1][1] == {"start": None, "end": None}
    assert body[0]["reference_month"] == "2026-05-01"
    assert body[0]["dwellings_per_1000_inhabitants"] == 136.3
    api.get("/v1/tourism/dwellings", params={"from": "2024-01-01", "to": "2025-12-01"})
    assert db.calls[-1][1] == {"start": date(2024, 1, 1), "end": date(2025, 12, 1)}


def test_sea_temperature_days_and_heatwaves_default_to_the_last_90_and_365_days():
    heatwave = {
        "heatwave_id": "abc",
        "point": "bahia_de_palma",
        "name": "Bahía de Palma",
        "start_date": date(2025, 6, 20),
        "end_date": date(2025, 7, 10),
        "days": 21,
        "peak_day": date(2025, 7, 1),
        "peak_sst_c": 28.9,
        "max_intensity_c": 3.4,
        "mean_intensity_c": 2.1,
        "cumulative_intensity_c_days": 44.1,
        "category": "strong",
        "has_preliminary_days": False,
    }
    db = FakeDatabase({"gold.fct_marine_heatwaves": [heatwave]})
    api = client(db)

    api.get("/v1/sea/temperature/daily")
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 89
    body = api.get("/v1/sea/heatwaves").json()
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 364
    assert body[0]["category"] == "strong"
    assert body[0]["start_date"] == "2025-06-20"
    api.get("/v1/sea/heatwaves", params={"from": "1991-01-01", "to": "2020-12-31"})
    assert db.calls[-1][1] == {"start": date(1991, 1, 1), "end": date(2020, 12, 31)}


def test_pollen_and_dust_default_to_the_last_year_and_the_episodes_to_three():
    day = {
        "point": "palma",
        "name": "Palma",
        "local_date": date(2026, 5, 14),
        "olive_pollen_mean": 61.2,
        "olive_pollen_max": 138.1,
        "olive_pollen_level": "moderate",
        "grass_pollen_mean": 7.5,
        "grass_pollen_max": 15.7,
        "grass_pollen_level": "low",
        "dust_mean_ugm3": 3.0,
        "dust_max_ugm3": 6.0,
        "is_dust_over_threshold": False,
        "uv_index_max": 8.9,
    }
    db = FakeDatabase({"gold.fct_pollen_dust_daily": [day]})
    api = client(db)

    body = api.get("/v1/air-quality/pollen-dust").json()
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 364
    assert body[0]["olive_pollen_level"] == "moderate"
    api.get("/v1/air-quality/dust-episodes")
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 3 * 365 - 1
    api.get("/v1/air-quality/dust-episodes", params={"from": "2018-01-01", "to": "2026-11-27"})
    assert db.calls[-1][1] == {"start": date(2018, 1, 1), "end": date(2026, 11, 27)}


def test_station_temperatures_of_the_latest_day_or_a_chosen_one():
    db = FakeDatabase()
    api = client(db)

    api.get("/v1/weather/stations")
    assert db.calls[-1][1] == {"source": "aemet", "day": None}  # the latest day with temperatures
    api.get("/v1/weather/stations", params={"date": "2026-10-30", "source": "socib"})
    assert db.calls[-1][1] == {"source": "socib", "day": date(2026, 10, 30)}
    assert api.get("/v1/weather/stations", params={"date": "yesterday"}).status_code == 422


def test_series_lists_a_source_and_returns_one_day_per_row(db):
    day = {"local_date": "2026-11-06", "samples": 24, "valid": 23, "suspect": 1, "min_value": 12.0,
           "avg_value": 15.5, "max_value": 19.0, "completeness": 0.9583, "anomalies": 2}  # fmt: skip
    db.rows = {"silver.anomalies": [day], **db.rows}  # the daily query reads agg_daily_metrics and the anomalies
    api = client(db)

    params = {"source": "aemet", "entity": "B228", "metric": "t", "from": "2026-11-01"}
    response = api.get("/v1/series/daily", params=params)

    assert response.json() == [day]
    query = db.calls[-1][1]
    assert (query["entity"], query["metric"], str(query["start"])) == ("B228", "t", "2026-11-01")
    assert client(FakeDatabase()).get("/v1/series", params={"source": "nope"}).status_code == 404  # no such source
    assert api.get("/v1/series/daily", params={"source": "aemet"}).status_code == 422  # entity and metric required


def test_sea_model_bias_names_the_buoy_and_the_model_point():
    row = {
        "buoy": "portocolom_buoy", "buoy_name": "Boya de Portocolom", "model_point": "portocolom",
        "model_point_name": "Portocolom", "distance_km": 1.4, "hours_compared": 300, "wave_height_buoy_mean_m": 0.8,
        "wave_height_model_mean_m": Decimal("0.95"), "wave_height_bias_m": Decimal("0.15"), "wave_height_mae_m": 0.2,
        "wave_height_rmse_m": 0.27, "wave_height_correlation": Decimal("0.912"), "model_ratio": 1.19,
        "first_ts": TS, "last_ts": TS,
    }  # fmt: skip
    db = FakeDatabase({"agg_wave_model_bias_by_buoy": [row]})

    (bias,) = client(db).get("/v1/sea/model-bias").json()

    assert bias["buoy_name"] == "Boya de Portocolom"
    assert bias["wave_height_bias_m"] == 0.15
    assert bias["wave_height_correlation"] == 0.912


def test_sea_temperature_model_bias_names_the_point():
    row = {
        "point": "bahia_de_palma", "name": "Bahía de Palma", "days_compared": 120,
        "sst_satellite_mean_c": Decimal("22.41"), "sst_model_mean_c": Decimal("22.87"), "sst_bias_c": Decimal("0.46"),
        "sst_mae_c": Decimal("0.52"), "sst_rmse_c": Decimal("0.63"), "sst_correlation": Decimal("0.981"),
        "first_day": date(2026, 8, 1), "last_day": date(2026, 11, 28),
    }  # fmt: skip
    db = FakeDatabase({"agg_sst_model_bias_by_point": [row]})

    (bias,) = client(db).get("/v1/sea/temperature/model-bias").json()

    assert (bias["name"], bias["sst_bias_c"], bias["sst_correlation"]) == ("Bahía de Palma", 0.46, 0.981)
    assert "l.source = 'noaa_oisst'" in db.calls[-1][0]


def test_electricity_days_default_to_a_year_and_carry_the_net_import():
    day = {
        "local_date": date(2026, 11, 30), "demand_mwh": 13512.3, "demand_hours": 24, "peak_hour_demand_mwh": 742.1,
        "generation_total_mwh": 9120.0, "combined_cycle_mwh": 5210.5, "gas_turbine_mwh": 410.2,
        "diesel_engines_mwh": 980.0, "cogeneration_mwh": 12.4, "non_renewable_waste_mwh": 301.1,
        "renewable_waste_mwh": 301.1, "solar_pv_mwh": 1890.7, "other_renewables_mwh": 14.0,
        "co2_emissions_t": 4410.9, "co2_intensity_t_per_mwh": 0.484, "renewable_share": Decimal("0.2420"),
        "net_import_mwh": Decimal("4392.3"),
    }  # fmt: skip
    db = FakeDatabase({"gold.fct_electricity_daily": [day]})
    api = client(db)

    (body,) = api.get("/v1/electricity/daily").json()

    assert (body["renewable_share"], body["net_import_mwh"]) == (0.242, 4392.3)
    start, end = db.calls[-1][1]["start"], db.calls[-1][1]["end"]
    assert (end - start).days == 364  # 365 days, both included
    assert api.get("/v1/electricity/daily", params={"from": "2026-12-02", "to": "2026-12-01"}).status_code == 422


def test_the_benchmark_answers_the_latest_run_of_every_source():
    row = {
        "source": "socib", "detector": "vote", "fault": "all", "events": 144, "events_detected": 104,
        "event_recall": 0.722, "recall": 0.07, "precision": 0.74, "false_alarms": 71,
        "window_start": date(2026, 10, 23), "window_end": date(2026, 11, 22), "evaluated_at": TS,
    }  # fmt: skip
    db = FakeDatabase({"gold.fct_anomaly_evaluations": [row]})

    body = client(db).get("/v1/anomalies/benchmark").json()

    dates = {"window_start": "2026-10-23", "window_end": "2026-11-22", "evaluated_at": "2026-10-27T10:00:00Z"}
    assert body == [{**row, **dates}]
    assert "WHERE is_latest" in db.calls[-1][0]
