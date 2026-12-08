"""The connector contract.

A connector lives in ``connectors/<name>/`` and consists of:

* ``connector.yaml``  - declarative config (datasets, metrics, units, valid ranges).
* ``extractor.py``    - a ``BaseConnector`` subclass implementing ``extract`` and ``normalize``.
* ``tests/``          - unit tests running against recorded API responses (``tests/fixtures``).

The core never knows anything source-specific: it only calls these two methods, plus the optional ``describe``
that names the entities (stops, stations) and ``routes``, the lines of a transit network with their path.
"""

from __future__ import annotations

import difflib
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, fields
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Literal

import requests
import yaml

from core.connectors.http import HttpClient, JsonGetter
from core.models import TimeWindow

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from core.models import Entity, Observation, RawPayload, Region, Route


class ConnectorError(Exception):
    """Raised for invalid connector configuration or usage."""


class SourceNotUpdatedError(ConnectorError):
    """The source answered, but its data ends before the requested window: it has stopped publishing for now.

    Like a connection error, this is an upstream outage and not a bug: the next run catches up the missed days.
    """


# HTTP client errors that a retry minutes later may still clear: request timeout and rate limit.
_TRANSIENT_CLIENT_ERRORS = {HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS}


def is_permanent(exc: BaseException) -> bool:
    """True for a failure that retrying in a few minutes will not fix, so a task should not wait for it.

    A source that has not published the window yet, or an HTTP 4xx other than 408 and 429 (a wrong or moved URL, a
    rejected key). Connection errors and 5xx answers are outages that often clear between retries.
    """
    if isinstance(exc, SourceNotUpdatedError):
        return True
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    client_error = isinstance(status, int) and HTTPStatus.BAD_REQUEST <= status < HTTPStatus.INTERNAL_SERVER_ERROR
    return client_error and status not in _TRANSIENT_CLIENT_ERRORS


# The source could not be reached or answered with a server error, once the HTTP client's own retries ran out.
_UNREACHABLE = (
    requests.ConnectionError,
    requests.Timeout,
    requests.exceptions.RetryError,
    requests.exceptions.ChunkedEncodingError,
)


def is_outage(exc: BaseException) -> bool:
    """True when the source is down, not our code: it cannot be reached, answers 5xx, or has stopped publishing.

    The run is recorded as ``unavailable`` instead of ``failed``: nothing here needs fixing, and the next run
    catches up the missed days. ``SourceNotUpdatedError`` is both an outage and permanent (no point retrying).
    """
    if isinstance(exc, (SourceNotUpdatedError, *_UNREACHABLE)):
        return True
    if not isinstance(exc, requests.HTTPError):
        return False
    status = getattr(exc.response, "status_code", None)
    return isinstance(status, int) and status >= HTTPStatus.INTERNAL_SERVER_ERROR


def failure_action(exc: BaseException, *, retries_left: bool) -> Literal["retry", "fail", "skip"]:
    """What a scheduler task should do with a connector failure.

    * ``retry``: a short outage may clear before the next try (on the last try the scheduler fails the task).
    * ``skip``: the source is still down after the retries, or has not published yet. The task is skipped, not
      failed: the run stays green, ``ops.ingestion_runs`` records it as ``unavailable`` and the next run catches up.
    * ``fail``: our side, and waiting will not fix it (an HTTP 4xx such as a moved URL or a rejected key).
    """
    if is_outage(exc):
        return "skip" if is_permanent(exc) or not retries_left else "retry"
    return "fail" if is_permanent(exc) else "retry"


# The frequencies a connector or a dataset may declare, and the polling periods of a live dataset (parse_frequency).
FREQUENCY_PATTERN = r"^([0-9]+[mhd]|1mo|1y|event)$"
POLL_PATTERN = r"^[0-9]+[mhd]$"


def yaml_key(doc: str, *, required: bool = False, **schema: object) -> dict[str, object]:
    """Metadata of a key of ``connector.yaml``: its meaning, whether it is required, and extra JSON Schema keywords.

    The two dataclasses below are the one definition of the file: ``from_yaml`` rejects any other key, and
    core/connectors/schema.py writes from them the JSON Schema that editors validate the file with.
    """
    return {"doc": doc, "required": required, "schema": schema}


@dataclass(frozen=True)
class MetricSpec:
    """A metric declared in ``connector.yaml``: dataset, canonical unit and valid range."""

    name: str = field(metadata={"yaml": False})  # the key of the metric in the file
    dataset: str = field(metadata=yaml_key("Dataset the metric belongs to (a key of datasets).", required=True))
    unit: str = field(
        metadata=yaml_key("Canonical unit of the values, after normalize() (degC, mm, km/h...).", required=True)
    )
    min: float | None = field(default=None, metadata=yaml_key("Lowest valid value; below it the range rule flags it."))
    max: float | None = field(default=None, metadata=yaml_key("Highest valid value; above it the range rule flags it."))
    # The source publishes values below this threshold only as a mark (SEPE's "<5", for statistical secrecy). They
    # are stored as null: the value exists but is not disclosed, so it is neither a missing value nor a gap.
    suppressed_below: float | None = field(
        default=None,
        metadata=yaml_key(
            "The source shows values below this only as a mark (SEPE's '<5'): stored as null, not a gap."
        ),
    )


@dataclass(frozen=True)
class ConnectorConfig:
    """Declarative part of a connector, loaded from ``connectors/<name>/connector.yaml``."""

    name: str = field(metadata=yaml_key("Name of the connector: the name of its folder.", required=True))
    description: str = field(metadata=yaml_key("What the source publishes, in one line."))
    entrypoint: str = field(
        metadata=yaml_key("Class of the connector, as module:Class.", required=True, pattern=r"^[\w.]+:\w+$")
    )
    enabled: bool = field(default=True, metadata=yaml_key("Whether the pipeline runs it (default true)."))
    frequency: str = field(
        default="1h",
        metadata=yaml_key(
            "Expected spacing of the values: 15m, 1h, 1d, 1mo, 1y, or event for irregular events (no gaps rule).",
            pattern=FREQUENCY_PATTERN,
        ),
    )
    max_days: int = field(default=31, metadata=yaml_key("Longest window of one run, in days (default 31).", minimum=1))
    # Longest window a run may grow to when it recovers days missed by failed runs (<= max_days).
    catch_up_days: int = field(
        default=31,
        metadata=yaml_key("Longest window a run grows to when it recovers missed days (1 to max_days).", minimum=1),
    )
    # How far back (days before the end of the window) a run recovers a longer gap, in extra runs of catch_up_days
    # each, before its own window (>= catch_up_days). Only for APIs that serve that much history: the default,
    # catch_up_days, recovers nothing more than the catch-up.
    recover_days: int = field(
        default=31,
        metadata=yaml_key("How far back a longer gap is recovered, in extra runs (at least catch_up_days).", minimum=1),
    )
    # Days the source publishes late (AEMET daily values: ~3). Windows end that many days before yesterday.
    lag_days: int = field(
        default=0, metadata=yaml_key("Days the source publishes late: windows end that many days earlier.", minimum=0)
    )
    # Shortest window a run asks for (<= max_days). Monthly sources re-read their last year on every run, so a
    # one-day run still covers published months and picks up revised ones.
    min_days: int = field(
        default=1,
        metadata=yaml_key("Shortest window a run asks for (1 to max_days): monthly sources re-read a year.", minimum=1),
    )
    secrets: tuple[str, ...] = field(
        default=(), metadata=yaml_key("Environment variables the connector needs (API keys), read only by name.")
    )
    datasets: Mapping[str, Mapping[str, Any]] = field(
        default_factory=dict,
        metadata=yaml_key(
            "What the connector reads, by dataset: the core reads frequency and poll_every, the extractor the rest.",
            additionalProperties={
                "type": "object",
                "properties": {
                    "frequency": {
                        "type": "string",
                        "pattern": FREQUENCY_PATTERN,
                        "description": "Overrides frequency.",
                    },
                    "poll_every": {
                        "type": "string",
                        "pattern": POLL_PATTERN,
                        "description": "A live dataset: how often the poller keeps a snapshot (ADR 0026).",
                    },
                },
            },
        ),
    )
    metrics: Mapping[str, MetricSpec] = field(
        default_factory=dict, metadata=yaml_key("The metrics the connector writes to silver, by name.")
    )
    options: Mapping[str, Any] = field(
        default_factory=dict, metadata=yaml_key("Settings of the extractor (URLs, limits): free-form.")
    )

    @classmethod
    def from_yaml(cls, path: Path) -> ConnectorConfig:
        """Parse and validate a ``connector.yaml``.

        Raises:
            ConnectorError: on missing or unknown keys, a name that does not match its folder, or
                metrics pointing to undeclared datasets.
        """
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        _reject_unknown_keys(path, "", data, yaml_keys(cls))
        for metric, spec in (data.get("metrics") or {}).items():
            _reject_unknown_keys(path, f"metric '{metric}': ", spec, yaml_keys(MetricSpec))
        try:
            metrics = {
                name: MetricSpec(
                    name=name,
                    dataset=spec["dataset"],
                    unit=spec["unit"],
                    min=spec.get("min"),
                    max=spec.get("max"),
                    suppressed_below=spec.get("suppressed_below"),
                )
                for name, spec in (data.get("metrics") or {}).items()
            }
            config = cls(
                name=data["name"],
                description=data.get("description", ""),
                entrypoint=data["entrypoint"],
                enabled=bool(data.get("enabled", True)),
                frequency=str(data.get("frequency", "1h")),
                max_days=int(data.get("max_days", 31)),
                catch_up_days=(catch_up := int(data.get("catch_up_days", data.get("max_days", 31)))),
                recover_days=int(data.get("recover_days", catch_up)),
                lag_days=int(data.get("lag_days", 0)),
                min_days=int(data.get("min_days", 1)),
                secrets=tuple(data.get("secrets") or ()),
                datasets=data.get("datasets") or {},
                metrics=metrics,
                options=data.get("options") or {},
            )
        except KeyError as exc:
            msg = f"{path}: missing required key {exc}"
            raise ConnectorError(msg) from exc
        if config.name != path.parent.name:
            msg = f"{path}: name '{config.name}' must match folder '{path.parent.name}'"
            raise ConnectorError(msg)
        unknown = {m.dataset for m in metrics.values()} - set(config.datasets)
        if unknown:
            msg = f"{path}: metrics reference unknown datasets {sorted(unknown)}"
            raise ConnectorError(msg)
        if not 1 <= config.catch_up_days <= config.max_days:
            msg = f"{path}: catch_up_days must be between 1 and max_days ({config.max_days})"
            raise ConnectorError(msg)
        if config.recover_days < config.catch_up_days:
            msg = f"{path}: recover_days must be at least catch_up_days ({config.catch_up_days})"
            raise ConnectorError(msg)
        if not 1 <= config.min_days <= config.max_days:
            msg = f"{path}: min_days must be between 1 and max_days ({config.max_days})"
            raise ConnectorError(msg)
        for dataset in config.datasets:
            config.frequency_for(dataset)  # fail fast on an invalid frequency
            config.poll_every(dataset)  # and on an invalid polling period
        return config

    def window(self, days: int, today: date | None = None) -> TimeWindow:
        """Last ``days`` (at least ``min_days``) complete days already published (shifted back by ``lag_days``)."""
        today = today or datetime.now(UTC).date()
        return TimeWindow.last_days(max(days, self.min_days), today - timedelta(days=self.lag_days))

    @property
    def frequency_delta(self) -> timedelta:
        """Default spacing between samples (datasets may override it)."""
        return parse_frequency(self.frequency)

    def frequency_for(self, dataset: str) -> timedelta | None:
        """Spacing between samples of one dataset: its own ``frequency`` or the connector default.

        ``None`` for event datasets (``frequency: event``), which have no regular spacing; :data:`MONTH` and
        :data:`YEAR` for monthly and yearly ones (``frequency: 1mo`` or ``1y``).
        """
        spec = self.datasets.get(dataset) or {}
        freq = str(spec.get("frequency", self.frequency))
        return None if freq == EVENT_FREQUENCY else parse_frequency(freq)

    @property
    def is_event_source(self) -> bool:
        """True when every dataset holds irregular events: a window without events is a valid, empty result."""
        return bool(self.datasets) and all(self.frequency_for(d) is None for d in self.datasets)

    def poll_every(self, dataset: str) -> timedelta | None:
        """How often the live poller keeps a snapshot of one dataset (``poll_every: 5m``); None if it is not polled.

        A live source only publishes its current state, so its history is built from these snapshots (ADR 0026).

        Raises:
            ConnectorError: for a period of a month or more.
        """
        every = (self.datasets.get(dataset) or {}).get("poll_every")
        if every is None:
            return None
        delta = parse_frequency(str(every))
        if delta >= MONTH:
            msg = f"connector '{self.name}': poll_every of '{dataset}' must be minutes, hours or days, got '{every}'"
            raise ConnectorError(msg)
        return delta

    @property
    def is_live(self) -> bool:
        """True when some dataset is polled: the source has no history, only the snapshots the poller kept."""
        return any(self.poll_every(d) is not None for d in self.datasets)

    def metrics_for(self, dataset: str) -> list[MetricSpec]:
        """Metrics that belong to one dataset, in YAML order."""
        return [m for m in self.metrics.values() if m.dataset == dataset]


def yaml_keys(cls: type) -> list[str]:
    """The keys of ``connector.yaml`` that one of its dataclasses defines, in declaration order."""
    return [f.name for f in fields(cls) if f.metadata.get("yaml", True)]


def _reject_unknown_keys(path: Path, where: str, data: object, known: list[str]) -> None:
    """Fail on a key the file may not have: a misspelt one would otherwise be ignored and its default used."""
    if not isinstance(data, dict):
        msg = f"{path}: {where}expected a mapping of keys, got {type(data).__name__}"
        raise ConnectorError(msg)
    for name in data:
        if name not in known:
            close = difflib.get_close_matches(str(name), known, n=1)
            hint = f"did you mean '{close[0]}'?" if close else f"the keys are {', '.join(known)}"
            msg = f"{path}: {where}unknown key '{name}' ({hint})"
            raise ConnectorError(msg)


# Dataset frequency of irregular sources (earthquakes...): no gaps rule, empty windows are allowed.
EVENT_FREQUENCY = "event"
# Dataset frequency of monthly statistics (tourism...): one value per calendar month, stamped on its first day.
MONTHLY_FREQUENCY = "1mo"
# Nominal spacing of monthly datasets. Months differ in length, so their expected steps are counted in calendar
# months (see expected_steps), never as a span divided by this value.
MONTH = timedelta(days=30)
# Dataset frequency of yearly statistics (the municipal register...): one value per year, stamped on 1 January.
YEARLY_FREQUENCY = "1y"
# Nominal spacing of yearly datasets; their expected steps are counted in calendar years, like months.
YEAR = timedelta(days=365)


def parse_frequency(freq: str) -> timedelta:
    """Parse ``15m``, ``1h`` or ``1d`` into a timedelta (``1mo`` and ``1y`` into :data:`MONTH` and :data:`YEAR`).

    Raises:
        ConnectorError: for any other format.
    """
    if freq == MONTHLY_FREQUENCY:
        return MONTH
    if freq == YEARLY_FREQUENCY:
        return YEAR
    units = {"m": "minutes", "h": "hours", "d": "days"}
    value, unit = freq[:-1], freq[-1]
    if unit not in units or not value.isdigit():
        msg = f"invalid frequency '{freq}', expected e.g. 15m, 1h, 1d, 1mo or 1y"
        raise ConnectorError(msg)
    return timedelta(**{units[unit]: int(value)})


class BaseConnector(ABC):
    """Base class every connector extends."""

    def __init__(
        self,
        config: ConnectorConfig,
        http: JsonGetter | None = None,
        secrets: Mapping[str, str] | None = None,
    ) -> None:
        self.config = config
        self.http = http or HttpClient()
        self.secrets = dict(secrets) if secrets is not None else self._secrets_from_env()

    @property
    def name(self) -> str:
        """Connector name (same as its folder)."""
        return self.config.name

    def _secrets_from_env(self) -> dict[str, str]:
        missing = [s for s in self.config.secrets if not os.environ.get(s)]
        if missing:
            msg = f"connector '{self.name}' needs secrets {missing}; add them to your .env file"
            raise ConnectorError(msg)
        return {s: os.environ[s] for s in self.config.secrets}

    def validate_window(self, window: TimeWindow) -> None:
        """Reject windows longer than the source allows.

        Raises:
            ConnectorError: if the window exceeds ``max_days``.
        """
        if window.n_days > self.config.max_days:
            msg = f"connector '{self.name}' supports at most {self.config.max_days} days, got {window.n_days}"
            raise ConnectorError(msg)

    @abstractmethod
    def extract(self, window: TimeWindow, region: Region) -> list[RawPayload]:
        """Call the source API and return the raw responses, untouched."""

    @abstractmethod
    def normalize(self, payload: RawPayload, region: Region) -> Iterable[Observation]:
        """Turn one raw payload into observations in the common silver schema."""

    def first_day(self) -> date | None:
        """The first day the source can have data for: windows start no earlier (None: no limit).

        A source with a published history has none. A live source starts on the day its poller kept its first
        snapshot: the days before it are not missing, there was nothing to keep.
        """
        return None

    def observed_span(self, payload: RawPayload) -> tuple[datetime, datetime] | None:  # noqa: ARG002 - for overrides
        """The part of the payload's window in which the source could have values (None: the whole window).

        The gaps rule only expects the time steps inside it. A live source starts at its first snapshot and ends when
        the window was read, so the hours before its poller started, or still to come, are not gaps.
        """
        return None

    def describe(self, payload: RawPayload, region: Region) -> Iterable[Entity]:  # noqa: ARG002 - for overrides
        """The names of the entities in one raw payload (a stop's ``stop_name``, a station's ``nombre``).

        Optional: sources whose identifiers already read as names (``demand``) keep the default, none.
        """
        return ()

    def routes(self, payload: RawPayload, region: Region) -> Iterable[Route]:  # noqa: ARG002 - for overrides
        """The lines of a transit network in one raw payload, with their path (GTFS ``shapes.txt``).

        Optional: only the transit feeds have them. A payload with routes holds the whole network of the region, so
        a line missing from it is a line that no longer runs.
        """
        return ()
