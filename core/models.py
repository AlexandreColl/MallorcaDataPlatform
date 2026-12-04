"""Domain objects shared by every connector and pipeline stage."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

# The key of a silver row: one value per source, entity, metric and instant.
KEY = ("source", "entity", "metric", "ts")
# The columns whose change counts as a real update when a row is loaded again (run_id and ingested_at always differ).
COMPARED = ("value", "unit", "quality", "quality_reasons", "lat", "lon")


class Quality:
    """Row-level quality labels used in the silver layer."""

    OK = "ok"
    SUSPECT = "suspect"
    MISSING = "missing"

    ALL = (OK, SUSPECT, MISSING)


@dataclass(frozen=True)
class TimeWindow:
    """Closed interval of whole UTC days, e.g. 2026-10-01..2026-10-30."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            msg = f"window end {self.end} is before start {self.start}"
            raise ValueError(msg)

    @classmethod
    def last_days(cls, days: int, today: date | None = None) -> TimeWindow:
        """Last `days` complete days, ending yesterday (UTC).

        Only complete days are requested so that re-running the same window
        always asks the APIs for exactly the same slice of data.
        """
        if days < 1:
            msg = "days must be >= 1"
            raise ValueError(msg)
        today = today or datetime.now(UTC).date()
        end = today - timedelta(days=1)
        return cls(start=end - timedelta(days=days - 1), end=end)

    @property
    def n_days(self) -> int:
        """Number of days in the window, both ends included."""
        return (self.end - self.start).days + 1

    @property
    def slug(self) -> str:
        """Compact form used in object keys, e.g. ``20261001_20261030``."""
        return f"{self.start:%Y%m%d}_{self.end:%Y%m%d}"

    def start_dt(self) -> datetime:
        """First instant of the window (UTC midnight)."""
        return datetime(self.start.year, self.start.month, self.start.day, tzinfo=UTC)

    def end_dt_exclusive(self) -> datetime:
        """First instant after the window."""
        return self.start_dt() + timedelta(days=self.n_days)

    def span(self, other: TimeWindow) -> TimeWindow:
        """The smallest window that covers both, with the days between them if they do not touch."""
        return TimeWindow(min(self.start, other.start), max(self.end, other.end))

    def catch_up(self, last_loaded: date | None, limit_days: int) -> TimeWindow:
        """Extend the start back to the day after ``last_loaded`` so days missed by failed runs are recovered.

        The result never exceeds ``limit_days`` and never shrinks the requested window. Loads are idempotent,
        so re-reading a day that was already loaded is harmless.
        """
        if last_loaded is None or last_loaded >= self.start - timedelta(days=1):
            return self
        start = max(last_loaded + timedelta(days=1), self.end - timedelta(days=limit_days - 1))
        return TimeWindow(start, self.end) if start < self.start else self

    def month_starts(self) -> list[date]:
        """First days of the calendar months that start inside the window (where monthly values are stamped)."""
        first = date(self.start.year, self.start.month, 1)
        if first < self.start:
            first = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        months = []
        while first <= self.end:
            months.append(first)
            first = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        return months

    def year_starts(self) -> list[date]:
        """1 January of the years that start inside the window (where yearly values are stamped)."""
        first = self.start.year if (self.start.month, self.start.day) == (1, 1) else self.start.year + 1
        return [date(year, 1, 1) for year in range(first, self.end.year + 1)]

    def split(self, max_days: int) -> list[TimeWindow]:
        """Consecutive sub-windows of at most `max_days`, for APIs that limit the range per request."""
        if max_days < 1:
            msg = "max_days must be >= 1"
            raise ValueError(msg)
        chunks: list[TimeWindow] = []
        start = self.start
        while start <= self.end:
            end = min(start + timedelta(days=max_days - 1), self.end)
            chunks.append(TimeWindow(start, end))
            start = end + timedelta(days=1)
        return chunks


@dataclass(frozen=True)
class Location:
    """Named point queried on gridded sources.

    ``name`` is the entity identifier (``pollenca``) and ``label`` its display name (``Pollença``), if any.
    """

    name: str
    lat: float
    lon: float
    label: str | None = None


@dataclass(frozen=True)
class Region:
    """Bounding box plus the named points used by gridded sources."""

    name: str
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float
    locations: tuple[Location, ...] = ()

    def contains(self, lat: float, lon: float) -> bool:
        """Whether a coordinate falls inside the region's bounding box."""
        return self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon

    def location(self, name: str) -> Location:
        """Return the location called `name`.

        Raises:
            KeyError: if the region does not define it.
        """
        for loc in self.locations:
            if loc.name == name:
                return loc
        msg = f"location '{name}' not defined in region '{self.name}'"
        raise KeyError(msg)


@dataclass(frozen=True)
class RawPayload:
    """One raw API response, stored untouched in the bronze layer."""

    source: str
    dataset: str
    window: TimeWindow
    request: dict[str, Any]
    body: Any
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Sub-key when one dataset is fetched in several requests per window (e.g. one per station).
    partition: str | None = None

    @property
    def key(self) -> str:
        """Deterministic object key.

        Re-running a window overwrites the object, and bucket versioning keeps the
        previous raw response instead of discarding it.
        """
        partition = f"partition={self.partition}/" if self.partition else ""
        return f"{self.source}/{self.dataset}/{partition}window={self.window.slug}/payload.json"

    def to_json(self) -> str:
        """Serialise the payload and its request metadata."""
        return json.dumps(
            {
                "source": self.source,
                "dataset": self.dataset,
                "window": {
                    "start": self.window.start.isoformat(),
                    "end": self.window.end.isoformat(),
                },
                "partition": self.partition,
                "request": self.request,
                "fetched_at": self.fetched_at.isoformat(),
                "body": self.body,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, raw: str | bytes) -> RawPayload:
        """Inverse of :meth:`to_json`."""
        data = json.loads(raw)
        return cls(
            source=data["source"],
            dataset=data["dataset"],
            window=TimeWindow(
                start=date.fromisoformat(data["window"]["start"]),
                end=date.fromisoformat(data["window"]["end"]),
            ),
            request=data["request"],
            body=data["body"],
            fetched_at=datetime.fromisoformat(data["fetched_at"]),
            partition=data.get("partition"),  # absent in bronze objects written before partitions existed
        )


@dataclass(frozen=True)
class Observation:
    """One value in the common silver schema."""

    source: str
    entity: str
    metric: str
    ts: datetime
    value: float | None
    unit: str
    quality: str = Quality.OK
    lat: float | None = None
    lon: float | None = None

    def __post_init__(self) -> None:
        if self.ts.tzinfo is None:
            msg = "Observation.ts must be timezone-aware (UTC)"
            raise ValueError(msg)
        if self.quality not in Quality.ALL:
            msg = f"unknown quality label '{self.quality}'"
            raise ValueError(msg)

    def as_row(self) -> dict[str, Any]:
        """Dict ready for ``spark.createDataFrame`` with ``ts`` normalised to UTC."""
        row = asdict(self)
        row["ts"] = self.ts.astimezone(UTC)
        return row


@dataclass(frozen=True)
class Entity:
    """The name of one series' entity (a stop, a station), read from the same payloads as its observations.

    Observations carry only the identifier (``stop_452``, ``B228``): names live apart, one row per source and entity.
    ``elevation_m`` is its height above the sea when the source publishes it (the AEMET inventory, the Open-Meteo
    model cell); ``None`` keeps the height already stored.
    """

    source: str
    entity: str
    name: str
    elevation_m: float | None = None


@dataclass(frozen=True)
class Route:
    """One line of a transit network (a bus, train or metro line) with the path it draws on the map.

    ``route`` is the entity of its daily series (``route_L001``). ``lines`` are polylines of (lon, lat) points:
    the main path of each direction, simplified.
    """

    source: str
    route: str
    short_name: str
    name: str
    kind: str
    color: str | None
    lines: tuple[tuple[tuple[float, float], ...], ...]

    def geometry(self) -> str:
        """The path as a GeoJSON MultiLineString."""
        return json.dumps({"type": "MultiLineString", "coordinates": [[list(p) for p in line] for line in self.lines]})
