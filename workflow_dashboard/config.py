"""Configuration loading for workflow dashboard generation."""

from __future__ import annotations

import math
import os
import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from dotenv import dotenv_values


ETRIEVE_PACKAGES_PATH = "/flow/api/user-dashboard/packages"
DEFAULT_API_URL = f"https://tenant.example.test{ETRIEVE_PACKAGES_PATH}"
DEFAULT_STATUS_FILTERS = ("NeedsReview", "InProgress", "Completed")

# Report labels shared by the CLI and desktop app.
DEFAULT_UNIVERSITY_NAME = "UMass Lowell"
DEFAULT_OFFICE_NAME = "Office of the Registrar"
DEFAULT_TEAM_NAME = "Transfer Credit Team"
DEFAULT_DASHBOARD_TITLE = "Transfer Credit Evaluation Executive Dashboard"

DEFAULT_TEAM_MEMBERS = (
    "Staff Member A",
    "Staff Member B",
    "Staff Member C",
    "Staff Member D",
    "Staff Member E",
)


DEFAULT_MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB per API page
DEFAULT_MAX_PAGES = 250
DEFAULT_MAX_RECORDS = 25_000
DEFAULT_FETCH_TIMEOUT_SECONDS = 900  # 15 minutes
DEFAULT_API_CONCURRENCY = 4
MAX_API_CONCURRENCY = 16


def is_secure_api_url(url: str) -> bool:
    """Require an HTTPS endpoint without embedded credentials or URL secrets."""
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and bool(parsed.hostname)
                and parsed.port in (None, 443) and bool(parsed.path.strip("/"))
                and parsed.username is None and parsed.password is None
                and not parsed.query and not parsed.fragment)
    except (TypeError, ValueError):
        return False


def _endpoint_identity(url: str) -> tuple[str, str, int, str] | None:
    """Return canonical (scheme, host, port, path) for secure endpoints."""
    if not is_secure_api_url(url):
        return None
    parsed = urlsplit(url)
    return (
        parsed.scheme.lower(),
        (parsed.hostname or "").lower(),
        parsed.port or 443,
        parsed.path,
    )


def _positive_int(name: str, raw_value: str | int | None, default: int) -> int:
    if raw_value is None or raw_value == "":
        return default
    if isinstance(raw_value, bool):
        raise ValueError(f"{name} must be a positive integer")
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a positive integer") from None
    if parsed < 1:
        raise ValueError(f"{name} must be a positive integer")
    return parsed


def _non_negative_float(
    name: str, raw_value: str | float | int | None, default: float
) -> float:
    if raw_value is None or raw_value == "":
        return default
    if isinstance(raw_value, bool):
        raise ValueError(f"{name} must be a finite, non-negative number")
    try:
        parsed = float(raw_value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a finite, non-negative number") from None
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")
    return parsed


def _team_members(value: str | None) -> tuple[str, ...]:
    if not value:
        return DEFAULT_TEAM_MEMBERS
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        raise ValueError("WORKFLOW_TEAM_MEMBERS must be a JSON array of names") from None
    if not isinstance(parsed, list) or not all(isinstance(v, str) and v.strip() for v in parsed):
        raise ValueError("WORKFLOW_TEAM_MEMBERS must be a JSON array of names")
    return tuple(v.strip() for v in parsed)


@dataclass(frozen=True)
class DashboardConfig:
    """Runtime configuration sourced from environment and CLI overrides."""

    api_url: str = DEFAULT_API_URL
    api_token: str | None = field(default=None, repr=False)
    api_take: int = 100
    api_concurrency: int = DEFAULT_API_CONCURRENCY
    status_filters: tuple[str, ...] = DEFAULT_STATUS_FILTERS
    workflow_filter: str | None = None
    dashboard_title: str = DEFAULT_DASHBOARD_TITLE
    university_name: str = field(default=DEFAULT_UNIVERSITY_NAME, kw_only=True)
    office_name: str = field(default=DEFAULT_OFFICE_NAME, kw_only=True)
    team_name: str = field(default=DEFAULT_TEAM_NAME, kw_only=True)
    team_members: tuple[str, ...] = DEFAULT_TEAM_MEMBERS
    backlog_age_days: float = 7.0
    output_dir: Path = Path("outputs")
    fixture_path: Path = Path("data/sample_api_response.json")
    history_db_path: Path = Path("outputs/history/workflow_history.sqlite")
    request_timeout_seconds: int = 30
    terminal_steps: tuple[str, ...] = ("end",)
    stale_idle_days: int = 3
    old_age_days: int = 14
    minimum_wait_completeness: float = 0.95
    minimum_idle_completeness: float = 0.95
    minimum_completion_completeness: float = 0.95
    history_scope: str | None = None
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES
    max_pages: int = DEFAULT_MAX_PAGES
    max_records: int = DEFAULT_MAX_RECORDS
    fetch_timeout_seconds: int = DEFAULT_FETCH_TIMEOUT_SECONDS
    env_file: Path = Path(".env")
    headers: dict[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for name in ("university_name", "office_name", "team_name", "dashboard_title"):
            label = getattr(self, name)
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"{name} must be nonempty text")
        value = self.backlog_age_days
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError("backlog_age_days must be a finite, non-negative number")
        for name in (
            "api_take",
            "request_timeout_seconds",
            "stale_idle_days",
            "old_age_days",
            "max_response_bytes",
            "max_pages",
            "max_records",
            "fetch_timeout_seconds",
        ):
            int_val = getattr(self, name)
            if type(int_val) is not int or int_val < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.api_concurrency) is not int or not (
            1 <= self.api_concurrency <= MAX_API_CONCURRENCY
        ):
            raise ValueError(
                f"api_concurrency must be an integer from 1 through {MAX_API_CONCURRENCY}"
            )
        if self.history_scope is not None:
            if not isinstance(self.history_scope, str):
                raise ValueError("history_scope must be nonsecret text")
            cleaned_scope = self.history_scope.strip()
            if len(cleaned_scope) > 128 or any(ord(ch) < 32 for ch in cleaned_scope):
                raise ValueError("history_scope must be clean printable text up to 128 characters")
        for name in (
            "minimum_wait_completeness",
            "minimum_idle_completeness",
            "minimum_completion_completeness",
        ):
            value = getattr(self, name)
            if not math.isfinite(value) or not (0 <= value <= 1):
                raise ValueError(f"{name} must be a decimal from 0 through 1")


def _split_csv(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not value:
        return default
    parsed = tuple(part.strip() for part in value.split(",") if part.strip())
    return parsed or default


def _completeness_from_env(name: str, default: str = "0.95", *, get=os.getenv) -> float:
    raw_value = get(name, default)
    try:
        return float(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a decimal from 0 through 1") from exc


def load_config(
    *,
    output_dir: str | Path | None = None,
    fixture_path: str | Path | None = None,
    history_db_path: str | Path | None = None,
    env_file: str | Path | None = None,
    include_credentials: bool = False,
) -> DashboardConfig:
    """Load config from .env/environment, with optional CLI path overrides."""

    env_path = Path(env_file or ".env")
    values = dict(dotenv_values(env_path, interpolate=False)) if env_path.exists() else {}
    if not include_credentials:
        for key in ("WORKFLOW_API_TOKEN", "ETRIEVE_API_TOKEN"):
            values.pop(key, None)

    def get(name, default=None):
        return os.environ.get(name, values.get(name) or default)

    token = None
    if include_credentials:
        env_token = os.environ.get("WORKFLOW_API_TOKEN") or os.environ.get("ETRIEVE_API_TOKEN")
        file_token = values.get("WORKFLOW_API_TOKEN") or values.get("ETRIEVE_API_TOKEN")
        if env_token:
            token = env_token
        elif file_token:
            file_url = values.get("WORKFLOW_API_URL")
            env_url = os.environ.get("WORKFLOW_API_URL")
            if not file_url:
                raise ValueError("A .env API token requires WORKFLOW_API_URL in the same .env file.")
            file_identity = _endpoint_identity(file_url)
            if file_identity is None:
                raise ValueError("A .env API token requires a valid HTTPS WORKFLOW_API_URL in the same .env file.")
            if env_url and _endpoint_identity(env_url) != file_identity:
                raise ValueError("Cannot pair a .env API token with a different WORKFLOW_API_URL override.")
            token = file_token

    status_filters = _split_csv(
        get("WORKFLOW_STATUS_FILTERS"), DEFAULT_STATUS_FILTERS
    )
    api_take = _positive_int("WORKFLOW_API_TAKE", get("WORKFLOW_API_TAKE"), 100)
    api_concurrency = _positive_int(
        "WORKFLOW_API_CONCURRENCY",
        get("WORKFLOW_API_CONCURRENCY"),
        DEFAULT_API_CONCURRENCY,
    )
    if api_concurrency > MAX_API_CONCURRENCY:
        raise ValueError(
            f"WORKFLOW_API_CONCURRENCY must be an integer from 1 through {MAX_API_CONCURRENCY}"
        )
    backlog_age_days = _non_negative_float(
        "WORKFLOW_BACKLOG_AGE_DAYS", get("WORKFLOW_BACKLOG_AGE_DAYS"), 7.0
    )
    stale_idle_days = _positive_int(
        "WORKFLOW_STALE_IDLE_DAYS", get("WORKFLOW_STALE_IDLE_DAYS"), 3
    )
    old_age_days = _positive_int(
        "WORKFLOW_OLD_AGE_DAYS", get("WORKFLOW_OLD_AGE_DAYS"), 14
    )
    minimum_wait_completeness = _completeness_from_env("WORKFLOW_MIN_WAIT_COMPLETENESS", get=get)
    minimum_idle_completeness = _completeness_from_env("WORKFLOW_MIN_IDLE_COMPLETENESS", get=get)
    minimum_completion_completeness = _completeness_from_env(
        "WORKFLOW_MIN_COMPLETION_COMPLETENESS", get=get
    )

    headers: dict[str, str] = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": f"workflow-operations-dashboard/{__version__}",
    }
    origin = get("WORKFLOW_API_ORIGIN")
    referer = get("WORKFLOW_API_REFERER")
    if origin:
        headers["Origin"] = origin
    if referer:
        headers["Referer"] = referer

    raw_scope = get("WORKFLOW_HISTORY_SCOPE")
    history_scope = raw_scope.strip() or None if isinstance(raw_scope, str) else None

    return DashboardConfig(
        api_url=get("WORKFLOW_API_URL", DEFAULT_API_URL),
        api_token=token,
        api_take=api_take,
        api_concurrency=api_concurrency,
        status_filters=status_filters,
        workflow_filter=get("WORKFLOW_FILTER"),
        dashboard_title=get("WORKFLOW_DASHBOARD_TITLE", DEFAULT_DASHBOARD_TITLE),
        university_name=get("WORKFLOW_UNIVERSITY_NAME", DEFAULT_UNIVERSITY_NAME),
        office_name=get("WORKFLOW_OFFICE_NAME", DEFAULT_OFFICE_NAME),
        team_name=get("WORKFLOW_TEAM_NAME", DEFAULT_TEAM_NAME),
        team_members=_team_members(get("WORKFLOW_TEAM_MEMBERS")),
        backlog_age_days=backlog_age_days,
        stale_idle_days=stale_idle_days,
        old_age_days=old_age_days,
        output_dir=(
            Path(output_dir)
            if output_dir is not None
            else Path(get("WORKFLOW_OUTPUT_DIR", "outputs"))
        ),
        fixture_path=(
            Path(fixture_path)
            if fixture_path is not None
            else Path(
                get("WORKFLOW_FIXTURE_PATH", "data/sample_api_response.json")
            )
        ),
        history_db_path=(
            Path(history_db_path)
            if history_db_path is not None
            else Path(
                get(
                    "WORKFLOW_HISTORY_DB", "outputs/history/workflow_history.sqlite"
                )
            )
        ),
        request_timeout_seconds=_positive_int(
            "WORKFLOW_REQUEST_TIMEOUT_SECONDS",
            get("WORKFLOW_REQUEST_TIMEOUT_SECONDS", "30"),
            30,
        ),
        minimum_wait_completeness=minimum_wait_completeness,
        minimum_idle_completeness=minimum_idle_completeness,
        minimum_completion_completeness=minimum_completion_completeness,
        history_scope=history_scope,
        max_response_bytes=_positive_int(
            "WORKFLOW_MAX_RESPONSE_BYTES",
            get("WORKFLOW_MAX_RESPONSE_BYTES"),
            DEFAULT_MAX_RESPONSE_BYTES,
        ),
        max_pages=_positive_int(
            "WORKFLOW_MAX_PAGES",
            get("WORKFLOW_MAX_PAGES"),
            DEFAULT_MAX_PAGES,
        ),
        max_records=_positive_int(
            "WORKFLOW_MAX_RECORDS",
            get("WORKFLOW_MAX_RECORDS"),
            DEFAULT_MAX_RECORDS,
        ),
        fetch_timeout_seconds=_positive_int(
            "WORKFLOW_FETCH_TIMEOUT_SECONDS",
            get("WORKFLOW_FETCH_TIMEOUT_SECONDS"),
            DEFAULT_FETCH_TIMEOUT_SECONDS,
        ),
        env_file=env_path,
        headers=headers,
    )
