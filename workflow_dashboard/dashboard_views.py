"""Report-specific presentation data prepared once from analytics and history.

This module stays free of HTML and Plotly so charts, cards, controls, and
accessible data disclosures all read the same reconciled rows.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import dashboard_content as content
from .analytics import AnalyticsBundle, canonical_submitter, submitter_display_map


@dataclass(frozen=True)
class StaffSummaryRow:
    """Ordered submission-volume row shared by staff charts, cards, and disclosures."""

    owner: str
    total: int
    open_count: int
    completed_count: int
    backlog_count: int
    share_label: str


@dataclass(frozen=True)
class StaffOpenRow:
    """Ordered open-workload row shared by the open-submitter chart and disclosure."""

    owner: str
    count: int


@dataclass(frozen=True)
class StaffVolumeView:
    """Single prepared staff-volume and canonical-submitter view for a report."""

    canonical_owners: dict[str, str]
    rows: tuple[StaffSummaryRow, ...]
    open_rows: tuple[StaffOpenRow, ...]
    total_cases: int
    open_total: int
    completed_total: int
    named_submitter_count: int
    has_missing_submitter: bool

    @property
    def staff_order(self) -> list[str]:
        return [row.owner for row in self.rows]

    @property
    def open_counts(self) -> dict[str, int]:
        return {row.owner: row.open_count for row in self.rows}

    @property
    def backlog_counts(self) -> dict[str, int]:
        return {row.owner: row.backlog_count for row in self.rows}


def ordered_submitters(table: pd.DataFrame) -> list[str]:
    """Return submitters sorted by volume descending with Missing Name Data pinned last."""
    if table.empty or not {"owner", "count"}.issubset(table.columns):
        return []
    ordered = table[["owner", "count"]].copy()
    ordered["owner"] = ordered["owner"].astype(str)
    ordered["count"] = pd.to_numeric(ordered["count"], errors="coerce").fillna(0)
    ordered["_is_missing"] = ordered["owner"].eq(content.MISSING_SUBMITTER)
    ordered["_sort_label"] = ordered["owner"].str.casefold()
    ordered = ordered.sort_values(
        ["_is_missing", "count", "_sort_label"],
        ascending=[True, False, True],
        kind="stable",
    )
    return ordered["owner"].tolist()


def canonical_submitter_map(
    analytics: AnalyticsBundle,
    df: pd.DataFrame | None = None,
) -> dict[str, str]:
    """Build the full-population canonical submitter display map once."""
    mapping = (
        submitter_display_map(df)
        if df is not None and not df.empty
        else {"": content.MISSING_SUBMITTER}
    )
    workload = analytics.chart_tables.get("submitted_by_workload")
    if workload is not None and not workload.empty and "owner" in workload.columns:
        for owner in workload["owner"].astype(str):
            if owner == content.MISSING_SUBMITTER:
                continue
            mapping.setdefault(owner.casefold(), owner)
    mapping[""] = content.MISSING_SUBMITTER
    return mapping


def _ordered_open_rows(open_table: pd.DataFrame) -> tuple[StaffOpenRow, ...]:
    if open_table.empty or not {"owner", "count"}.issubset(open_table.columns):
        return ()
    ordered = open_table[["owner", "count"]].copy()
    ordered["owner"] = ordered["owner"].astype(str)
    ordered["count"] = pd.to_numeric(ordered["count"], errors="coerce").fillna(0).astype(int)
    ordered["_is_missing"] = ordered["owner"].eq(content.MISSING_SUBMITTER)
    ordered["_sort_label"] = ordered["owner"].str.casefold()
    ordered = ordered.sort_values(
        ["_is_missing", "count", "_sort_label"],
        ascending=[True, False, True],
        kind="stable",
    )
    return tuple(
        StaffOpenRow(owner=str(owner), count=int(count))
        for owner, count in zip(ordered["owner"].tolist(), ordered["count"].tolist())
    )


def prepare_staff_volume(
    analytics: AnalyticsBundle,
    df: pd.DataFrame | None = None,
) -> StaffVolumeView:
    """Prepare canonical submitter mapping, ordered staff totals, open, completed, and backlog."""
    canonical_owners = canonical_submitter_map(analytics, df)
    workload = analytics.chart_tables.get(
        "submitted_by_workload", pd.DataFrame(columns=["owner", "count"])
    )
    open_table = analytics.chart_tables.get(
        "owner_workload", pd.DataFrame(columns=["owner", "count"])
    )
    open_rows = _ordered_open_rows(open_table)
    open_map = {row.owner: row.count for row in open_rows}

    backlog_counts: dict[str, int] = {}
    if not analytics.backlog.empty:
        raw_backlog_owners = (
            analytics.backlog["owner"].tolist()
            if "owner" in analytics.backlog.columns
            else [None] * len(analytics.backlog)
        )
        for raw_owner in raw_backlog_owners:
            canonical = canonical_submitter(raw_owner, canonical_owners)
            backlog_counts[canonical] = backlog_counts.get(canonical, 0) + 1

    order = ordered_submitters(workload)
    if not order:
        return StaffVolumeView(
            canonical_owners=canonical_owners,
            rows=(),
            open_rows=open_rows,
            total_cases=0,
            open_total=0,
            completed_total=0,
            named_submitter_count=0,
            has_missing_submitter=False,
        )

    totals_map = dict(
        zip(
            workload["owner"].astype(str),
            pd.to_numeric(workload["count"], errors="coerce").fillna(0).astype(int),
        )
    )
    grand_total = sum(int(totals_map.get(owner, 0)) for owner in order)
    rows: list[StaffSummaryRow] = []
    for owner in order:
        total = int(totals_map.get(owner, 0))
        open_count = min(total, int(open_map.get(owner, 0)))
        completed_count = max(0, total - open_count)
        backlog_count = int(backlog_counts.get(owner, 0))
        share_label = f"{(total / grand_total if grand_total else 0):.1%}"
        rows.append(
            StaffSummaryRow(
                owner=owner,
                total=total,
                open_count=open_count,
                completed_count=completed_count,
                backlog_count=backlog_count,
                share_label=share_label,
            )
        )

    open_total = sum(int(open_map.get(owner, 0)) for owner in order)
    completed_total = max(0, grand_total - open_total)
    has_missing = any(row.owner == content.MISSING_SUBMITTER for row in rows)
    named_count = sum(1 for row in rows if row.owner != content.MISSING_SUBMITTER)
    return StaffVolumeView(
        canonical_owners=canonical_owners,
        rows=tuple(rows),
        open_rows=open_rows,
        total_cases=grand_total,
        open_total=open_total,
        completed_total=completed_total,
        named_submitter_count=named_count,
        has_missing_submitter=has_missing,
    )
