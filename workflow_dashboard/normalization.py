"""Normalize raw API records into a canonical workflow-monitoring schema."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import pandas as pd

from .config import DashboardConfig
from .time_utils import is_minimum_date_sentinel, parse_source_time_series


CANONICAL_COLUMNS = [
    "record_id",
    "item_label",
    "workflow_name",
    "step_name",
    "status",
    "owner",
    "submitted_at",
    "last_activity_at",
    "task_id",
    "locked_by",
    "is_terminal",
    "age_days",
    "idle_days",
]

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "record_id": ("record_id", "packageID", "packageId", "package_id", "id", "caseId", "caseID", "requestId"),
    "item_label": ("item_label", "packageName", "package_name", "itemName", "item_name", "title", "name", "description"),
    "workflow_name": ("workflow_name", "workflowName", "processName", "process_name", "workflow"),
    "step_name": ("step_name", "stepName", "currentStep", "current_step", "stage", "queue"),
    "status": ("status", "state", "statusName", "status_name"),
    "owner": ("submittedBy", "submitted_by", "submitter", "createdBy", "created_by"),
    "submitted_at": ("submitted_at", "submissionDate", "submission_date", "submittedDate", "submitted_date", "createdAt", "created_at"),
    "last_activity_at": ("last_activity_at", "lastActivityDate", "last_activity_date", "updatedAt", "updated_at", "modifiedAt", "modified_at"),
    "task_id": ("task_id", "taskID", "taskId"),
    "locked_by": ("locked_by", "lockedByName", "lockedBy", "locked_by_name"),
}

_CASE_INSENSITIVE_CONFLICT_FIELDS = frozenset({
    "record_id",
    "workflow_name",
    "step_name",
    "status",
    "owner",
    "task_id",
    "locked_by",
})


def _clean_scalar_text(value: Any, *, id_only: bool = False) -> tuple[str | None, bool]:
    """Return (cleaned_text, invalid_type) accepting documented scalar values only."""

    if value is None:
        return None, False
    if isinstance(value, bool):
        return None, True
    if isinstance(value, (list, dict, tuple, set, bytes, bytearray)):
        return None, True
    if isinstance(value, float):
        if math.isnan(value):
            return None, False
        if id_only or not math.isfinite(value):
            return None, True
        text = str(value).strip()
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        if id_only:
            return None, True
        if pd.isna(value):
            return None, False
        text = str(value).strip()

    if text.lower() in {"", "none", "null", "nan"}:
        return None, False
    return text, False


def _matching_keys(
    record: dict[str, Any],
    aliases: Iterable[str],
    lowered_keys: dict[str, list[str]],
) -> list[str]:
    """Return all distinct matching keys in alias priority order."""

    matched: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        if alias in record and alias not in seen:
            matched.append(alias)
            seen.add(alias)
        for candidate in lowered_keys.get(alias.casefold(), ()):
            if candidate not in seen:
                matched.append(candidate)
                seen.add(candidate)
    return matched


def _resolve_field(
    record: dict[str, Any],
    aliases: Iterable[str],
    lowered_keys: dict[str, list[str]],
    *,
    id_only: bool = False,
    case_insensitive: bool = True,
) -> tuple[str | None, bool, bool]:
    """Return (first_populated_value, has_conflict, has_invalid_type)."""

    populated: list[str] = []
    normalized_values: set[str] = set()
    has_invalid_type = False

    for key in _matching_keys(record, aliases, lowered_keys):
        cleaned, invalid_type = _clean_scalar_text(record[key], id_only=id_only)
        if invalid_type:
            has_invalid_type = True
            continue
        if cleaned is not None:
            populated.append(cleaned)
            normalized_values.add(cleaned.casefold() if case_insensitive else cleaned)

    first = populated[0] if populated else None
    has_conflict = len(normalized_values) > 1
    return first, has_conflict, has_invalid_type


def record_identity(record: dict[str, Any]) -> str | None:
    """Select one unambiguous scalar package ID for validation and exports."""

    lowered_keys: dict[str, list[str]] = {}
    for key in record:
        lowered_keys.setdefault(str(key).casefold(), []).append(key)
    identity, has_conflict, has_invalid_type = _resolve_field(
        record,
        FIELD_ALIASES["record_id"],
        lowered_keys,
        id_only=True,
        case_insensitive=True,
    )
    if has_conflict or has_invalid_type:
        return None
    return identity


class WorkflowPopulationError(RuntimeError):
    """Raised when a run cannot identify one unambiguous workflow population."""

    def __init__(self, message: str, *, workflows: tuple[str, ...] = ()):
        super().__init__(message)
        self.workflows = workflows


def _workflow_population(df: pd.DataFrame) -> tuple[dict[str, str], bool]:
    """Return case-folded workflow identities and whether unnamed rows exist."""

    workflow_names: dict[str, str] = {}
    includes_unnamed = False
    if "workflow_name" not in df.columns:
        return workflow_names, bool(len(df))

    for value in df["workflow_name"]:
        if value is None or pd.isna(value):
            includes_unnamed = True
            continue
        name = str(value).strip()
        if not name:
            includes_unnamed = True
            continue
        identity = name.casefold()
        current = workflow_names.get(identity)
        if current is None or name < current:
            workflow_names[identity] = name
    return workflow_names, includes_unnamed


def _population_description(
    workflow_names: dict[str, str], includes_unnamed: bool
) -> str:
    discovered = sorted(workflow_names.values(), key=str.casefold)
    if includes_unnamed:
        discovered.append("<unnamed>")
    return ", ".join(discovered) if discovered else "none"


def select_workflow_population(
    df: pd.DataFrame, config: DashboardConfig
) -> pd.DataFrame:
    """Select one workflow or reject an ambiguous analytics population."""

    workflow_names, includes_unnamed = _workflow_population(df)
    configured_filter = (config.workflow_filter or "").strip()

    if configured_filter:
        target = configured_filter.casefold()
        if "workflow_name" not in df.columns:
            matching = pd.Series(False, index=df.index, dtype=bool)
        else:
            matching = df["workflow_name"].map(
                lambda value: (
                    False
                    if value is None or pd.isna(value)
                    else str(value).strip().casefold() == target
                )
            )
        selected = df.loc[matching].copy().reset_index(drop=True)
        selected.attrs = dict(df.attrs)
        if selected.empty:
            discovered = _population_description(
                workflow_names, includes_unnamed
            )
            raise WorkflowPopulationError(
                f"WORKFLOW_FILTER {configured_filter!r} matched no records; "
                f"discovered workflows: {discovered}",
                workflows=tuple(sorted(workflow_names.values(), key=str.casefold)),
            )
        return selected

    if df.empty:
        out = df.copy().reset_index(drop=True)
        out.attrs = dict(df.attrs)
        return out

    discovered = _population_description(workflow_names, includes_unnamed)
    if len(workflow_names) != 1 or includes_unnamed:
        raise WorkflowPopulationError(
            "WORKFLOW_FILTER is required unless every record has the same "
            f"named workflow; discovered workflows: {discovered}",
            workflows=tuple(sorted(workflow_names.values(), key=str.casefold)),
        )
    out = df.copy().reset_index(drop=True)
    out.attrs = dict(df.attrs)
    return out


def normalize_records(
    records: list[dict[str, Any]],
    config: DashboardConfig,
    *,
    generated_at: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Convert API records to the allowlisted canonical dashboard schema."""

    generated_at = generated_at or pd.Timestamp.now(tz="UTC")
    normalized: list[dict[str, Any]] = []
    conflicting_fields_by_id: dict[str, tuple[str, ...]] = {}
    raw_timing_candidates: list[tuple[str, str | None, str | None]] = []

    for index, record in enumerate(records, start=1):
        row: dict[str, Any] = {}
        lowered_keys: dict[str, list[str]] = {}
        for key in record:
            lowered_keys.setdefault(str(key).casefold(), []).append(key)

        conflicts: list[str] = []
        for field, aliases in FIELD_ALIASES.items():
            if field == "record_id":
                continue
            value, has_conflict, has_invalid_type = _resolve_field(
                record,
                aliases,
                lowered_keys,
                id_only=False,
                case_insensitive=field in _CASE_INSENSITIVE_CONFLICT_FIELDS,
            )
            row[field] = value
            if has_conflict or has_invalid_type:
                conflicts.append(field)

        identity = record_identity(record)
        row["record_id"] = identity or f"row-{index}"
        row_key = row["record_id"].casefold()
        if conflicts:
            conflicting_fields_by_id[row_key] = tuple(conflicts)
        raw_timing_candidates.append(
            (row_key, row["submitted_at"], row["last_activity_at"])
        )
        row["is_terminal"] = (row["step_name"] or "").lower() in config.terminal_steps
        normalized.append(row)

    df = pd.DataFrame(
        normalized,
        columns=[column for column in CANONICAL_COLUMNS if column not in {"age_days", "idle_days"}],
    )
    df["submitted_at"] = parse_source_time_series(df["submitted_at"])
    df["last_activity_at"] = parse_source_time_series(df["last_activity_at"])

    unusable_timestamps_by_id: dict[str, tuple[str, ...]] = {}
    submitted_na = df["submitted_at"].isna().tolist()
    activity_na = df["last_activity_at"].isna().tolist()
    for (row_key, raw_sub, raw_act), sub_is_na, act_is_na in zip(
        raw_timing_candidates, submitted_na, activity_na
    ):
        bad: list[str] = []
        if raw_sub is not None and sub_is_na and not is_minimum_date_sentinel(raw_sub):
            bad.append("submitted_at")
        if raw_act is not None and act_is_na and not is_minimum_date_sentinel(raw_act):
            bad.append("last_activity_at")
        if bad:
            unusable_timestamps_by_id[row_key] = tuple(bad)

    df["age_days"] = (generated_at - df["submitted_at"]).dt.total_seconds() / 86400
    df["idle_days"] = (generated_at - df["last_activity_at"]).dt.total_seconds() / 86400
    df.loc[df["submitted_at"].isna(), "age_days"] = pd.NA
    df.loc[df["last_activity_at"].isna(), "idle_days"] = pd.NA

    out = df[CANONICAL_COLUMNS]
    out.attrs = {
        "conflicting_fields_by_id": conflicting_fields_by_id,
        "unusable_timestamps_by_id": unusable_timestamps_by_id,
    }
    return out
