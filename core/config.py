"""Runtime settings (from environment variables) and region definitions."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from core.models import Location, Region

PROJECT_ROOT = Path(os.environ.get("MDP_PROJECT_ROOT", Path(__file__).resolve().parent.parent))


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    """Platform settings. Defaults target a local run against the docker compose stack."""

    project_root: Path
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_region: str
    s3_credentials: str
    s3_role_arn: str
    s3_sts_endpoint_url: str
    s3_role_session_seconds: int
    s3a_input_stream: str
    bronze_bucket: str
    silver_bucket: str
    warehouse_host: str
    warehouse_port: int
    warehouse_db: str
    warehouse_user: str
    warehouse_password: str
    spark_master: str
    spark_driver_memory: str
    spark_extra_jars: str

    @classmethod
    def from_env(cls) -> Settings:
        """Read every setting from environment variables (see ``.env.example``)."""
        return cls(
            project_root=PROJECT_ROOT,
            s3_endpoint_url=_env("S3_ENDPOINT_URL", "http://localhost:9000"),
            s3_access_key=_env("S3_ACCESS_KEY", "minioadmin"),
            s3_secret_key=_env("S3_SECRET_KEY", "minioadmin"),
            s3_region=_env("S3_REGION", "us-east-1"),
            # static keys, an assumed role or the SDK's default chain (core/credentials.py).
            s3_credentials=_env("S3_CREDENTIALS", "static"),
            s3_role_arn=_env("S3_ROLE_ARN", ""),
            s3_sts_endpoint_url=_env("S3_STS_ENDPOINT_URL", ""),
            s3_role_session_seconds=int(_env("S3_ROLE_SESSION_SECONDS", "3600")),
            # classic works with any S3-compatible store; `analytics` is tuned for AWS S3.
            s3a_input_stream=_env("S3A_INPUT_STREAM", "classic"),
            bronze_bucket=_env("BRONZE_BUCKET", "bronze"),
            silver_bucket=_env("SILVER_BUCKET", "silver"),
            warehouse_host=_env("WAREHOUSE_HOST", "localhost"),
            warehouse_port=int(_env("WAREHOUSE_PORT", "5432")),
            warehouse_db=_env("WAREHOUSE_DB", "warehouse"),
            warehouse_user=_env("WAREHOUSE_USER", "warehouse"),
            warehouse_password=_env("WAREHOUSE_PASSWORD", "warehouse"),
            spark_master=_env("SPARK_MASTER", "local[2]"),
            spark_driver_memory=_env("SPARK_DRIVER_MEMORY", "1g"),
            spark_extra_jars=_env("SPARK_EXTRA_JARS", ""),
        )

    @property
    def connectors_dir(self) -> Path:
        """Folder scanned for ``*/connector.yaml``."""
        return self.project_root / "connectors"

    @property
    def regions_dir(self) -> Path:
        """Folder with one YAML file per region."""
        return self.project_root / "config" / "regions"

    @property
    def anomaly_config(self) -> Path:
        """Detectors, their parameters and the series they skip."""
        return self.project_root / "config" / "anomaly.yaml"

    @property
    def corrections_config(self) -> Path:
        """What is corrected, with which methods and supports."""
        return self.project_root / "config" / "corrections.yaml"

    @property
    def jdbc_url(self) -> str:
        """JDBC URL of the warehouse, used by Spark."""
        return f"jdbc:postgresql://{self.warehouse_host}:{self.warehouse_port}/{self.warehouse_db}"


def check_checkout() -> str:
    """Refuse to go on when the platform's checkout is not on the branch it deploys (``MDP_DEPLOY_BRANCH``).

    The containers run the code of the checkout they mount, whatever branch it is on: from another one, code that is
    still being developed would write in the platform's data. Without the variable any branch can run.

    Returns:
        What was found, to print or log it.

    Raises:
        ValueError: if the checkout is on another branch, or on a commit without a branch.
        OSError: if its branch cannot be read (in a git worktree, ``.git`` points outside the mounted folder).
    """
    deployed = _env("MDP_DEPLOY_BRANCH", "").strip()
    if not deployed:
        return "MDP_DEPLOY_BRANCH is not set: the platform runs any branch"
    head = (PROJECT_ROOT / ".git" / "HEAD").read_text(encoding="utf-8").strip()
    branch = head.removeprefix("ref: refs/heads/")
    if branch != deployed:
        msg = f"the platform runs {deployed} (MDP_DEPLOY_BRANCH) and its checkout is on {branch}: nothing was run"
        raise ValueError(msg)
    return f"the platform's checkout is on {branch}"


def available_regions(regions_dir: Path | None = None) -> list[str]:
    """Names of the regions defined in ``config/regions``."""
    regions_dir = regions_dir or PROJECT_ROOT / "config" / "regions"
    return sorted(p.stem for p in regions_dir.glob("*.yaml"))


def load_region(name: str, regions_dir: Path | None = None) -> Region:
    """Load ``config/regions/<name>.yaml``.

    Raises:
        ValueError: if the region does not exist.
    """
    regions_dir = regions_dir or PROJECT_ROOT / "config" / "regions"
    path = regions_dir / f"{name}.yaml"
    if not path.exists():
        msg = f"unknown region '{name}'. Available: {available_regions(regions_dir)}"
        raise ValueError(msg)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    bbox = data["bbox"]
    return Region(
        name=data["name"],
        min_lat=float(bbox["min_lat"]),
        min_lon=float(bbox["min_lon"]),
        max_lat=float(bbox["max_lat"]),
        max_lon=float(bbox["max_lon"]),
        locations=tuple(
            Location(name=loc["name"], lat=float(loc["lat"]), lon=float(loc["lon"]), label=loc.get("label"))
            for loc in data.get("locations", [])
        ),
    )
