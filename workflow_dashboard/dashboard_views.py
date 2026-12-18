"""Report-specific presentation data prepared once from analytics and history.

This module stays free of HTML and Plotly so charts, cards, controls, and
accessible data disclosures all read the same reconciled rows.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import pandas as pd

from . import dashboard_content as content
from .analytics import (
    AnalyticsBundle,
    canonical_submitter,
    parse_evaluation_type,
    submitter_display_map,
)
from .number_format import format_one_decimal
from .time_utils import dashboard_time_series, dashboard_timestamp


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


def build_staff_volume_rows(
    workload: pd.DataFrame,
    open_table: pd.DataFrame | None = None,
    backlog_counts: dict[str, int] | None = None,
) -> tuple[StaffSummaryRow, ...]:
    """Build ordered total/open/completed/backlog/share rows once for charts and tables."""
    if workload.empty or not {"owner", "count"}.issubset(workload.columns):
        return ()
    order = ordered_submitters(workload)
    if not order:
        return ()

    totals_map = dict(
        zip(
            workload["owner"].astype(str),
            pd.to_numeric(workload["count"], errors="coerce").fillna(0).astype(int),
        )
    )
    open_map = (
        dict(
            zip(
                open_table["owner"].astype(str),
                pd.to_numeric(open_table["count"], errors="coerce").fillna(0).astype(int),
            )
        )
        if open_table is not None
        and not open_table.empty
        and {"owner", "count"}.issubset(open_table.columns)
        else {}
    )
    backlog_map = backlog_counts or {}
    grand_total = sum(int(totals_map.get(owner, 0)) for owner in order)
    rows: list[StaffSummaryRow] = []
    for owner in order:
        total = int(totals_map.get(owner, 0))
        open_count = min(total, int(open_map.get(owner, 0)))
        completed_count = max(0, total - open_count)
        backlog_count = int(backlog_map.get(owner, 0))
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
    return tuple(rows)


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

    rows = build_staff_volume_rows(workload, open_table, backlog_counts)
    if not rows:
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

    grand_total = sum(row.total for row in rows)
    open_total = sum(int(open_map.get(row.owner, 0)) for row in rows)
    completed_total = max(0, grand_total - open_total)
    has_missing = any(row.owner == content.MISSING_SUBMITTER for row in rows)
    named_count = sum(1 for row in rows if row.owner != content.MISSING_SUBMITTER)
    return StaffVolumeView(
        canonical_owners=canonical_owners,
        rows=rows,
        open_rows=open_rows,
        total_cases=grand_total,
        open_total=open_total,
        completed_total=completed_total,
        named_submitter_count=named_count,
        has_missing_submitter=has_missing,
    )


@dataclass(frozen=True)
class StaffActivityPeriod:
    """Prepared heatmap period matrix and summary shared across views."""

    key: str
    label: str
    granularity: str
    x_title: str
    col_labels: tuple[str, ...]
    col_hover_labels: tuple[str, ...]
    count_rows: tuple[tuple[int, ...], ...]
    tick_indices: tuple[int, ...] | None
    summary: str


@dataclass(frozen=True)
class StaffActivityTableRow:
    """Nonzero-only row for the Cases submitted by staff and date disclosure."""

    period_display: str
    owner: str
    count: int
    year: str
    period_kind: str


@dataclass(frozen=True)
class StaffActivityView:
    """Single prepared staff × date activity view for charts, summaries, and disclosures."""

    staff_order: tuple[str, ...]
    periods: dict[str, StaffActivityPeriod]
    default_key: str
    disclosure_rows: tuple[StaffActivityTableRow, ...]
    dated_submissions: int
    excluded_dated: int

    @property
    def is_empty(self) -> bool:
        return not self.periods


def _format_month_day(value: pd.Timestamp) -> str:
    """Format abbreviated month and day without POSIX-only strftime flags."""
    return f"{value.strftime('%b')} {value.day}"


def staff_activity_summary(
    count_rows: list[list[int]] | tuple[tuple[int, ...], ...],
    col_hover_labels: list[str] | tuple[str, ...],
    *,
    period_key: str,
    staff_order: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Summarize total submissions, active named submitters, and peak column for a period."""
    total = sum(sum(row) for row in count_rows)
    if total <= 0:
        if period_key == "recent_30d":
            return "0 submissions in the last 30 days"
        return "No dated submissions in this period"
    if staff_order is not None and len(staff_order) == len(count_rows):
        active_staff = sum(
            1
            for owner, row in zip(staff_order, count_rows)
            if owner != content.MISSING_SUBMITTER and sum(row) > 0
        )
        has_missing_activity = any(
            owner == content.MISSING_SUBMITTER and sum(row) > 0
            for owner, row in zip(staff_order, count_rows)
        )
    else:
        active_staff = sum(1 for row in count_rows if sum(row) > 0)
        has_missing_activity = False
    if has_missing_activity:
        staff_label = (
            "active named submitter" if active_staff == 1 else "active named submitters"
        )
    else:
        staff_label = "active submitter" if active_staff == 1 else "active submitters"
    sub_label = "submission" if total == 1 else "submissions"
    col_totals = [
        sum(row[col_idx] for row in count_rows)
        for col_idx in range(len(col_hover_labels))
    ]
    parts = [f"{total:,} {sub_label}", f"{active_staff:,} {staff_label}"]
    if col_totals:
        peak_idx = max(range(len(col_totals)), key=lambda idx: col_totals[idx])
        peak_val = col_totals[peak_idx]
        if peak_val > 0:
            parts.append(f"Peak {col_hover_labels[peak_idx]} ({peak_val:,})")
    return " · ".join(parts)


def prepare_staff_activity(
    table: pd.DataFrame,
    *,
    staff_order: list[str] | tuple[str, ...] | None = None,
    generated_at: pd.Timestamp | None = None,
    total_report_cases: int | None = None,
) -> StaffActivityView:
    """Prepare monthly and last-30-day staff activity once for charts, summaries, and tables."""
    raw_dated_total = (
        int(pd.to_numeric(table.get("count", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
        if not table.empty and "count" in table.columns
        else 0
    )
    excluded_dated = (
        max(0, int(total_report_cases) - raw_dated_total)
        if total_report_cases is not None
        else 0
    )
    if table.empty or not {"owner", "submitted_date", "count"}.issubset(table.columns):
        return StaffActivityView(
            staff_order=tuple(staff_order or ()),
            periods={},
            default_key="all",
            disclosure_rows=(),
            dated_submissions=raw_dated_total,
            excluded_dated=excluded_dated,
        )

    frame = table[["owner", "submitted_date", "count"]].copy()
    frame["owner"] = frame["owner"].astype(str)
    frame["count"] = pd.to_numeric(frame["count"], errors="coerce").fillna(0).astype(int)
    frame["_date"] = pd.to_datetime(frame["submitted_date"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["_date"])
    if frame.empty or frame["count"].sum() <= 0:
        return StaffActivityView(
            staff_order=tuple(staff_order or ()),
            periods={},
            default_key="all",
            disclosure_rows=(),
            dated_submissions=raw_dated_total,
            excluded_dated=excluded_dated,
        )

    if staff_order:
        observed = set(frame["owner"].unique())
        rows = list(staff_order) + sorted(
            observed - set(staff_order), key=lambda name: name.casefold()
        )
    else:
        totals = frame.groupby("owner", as_index=False)["count"].sum()
        rows = ordered_submitters(totals)

    nonzero = frame.loc[frame["count"].gt(0)].copy()
    years = sorted({int(year) for year in nonzero["_date"].dt.year.unique()}, reverse=True)
    if not years:
        return StaffActivityView(
            staff_order=tuple(rows),
            periods={},
            default_key="all",
            disclosure_rows=(),
            dated_submissions=raw_dated_total,
            excluded_dated=excluded_dated,
        )

    end_date = (
        dashboard_timestamp(generated_at).tz_localize(None).normalize()
        if generated_at is not None
        else pd.Timestamp(nonzero["_date"].max()).normalize()
    )

    # Compute monthly grouping once and reuse for all/year chart views and the monthly disclosure.
    nonzero["_month"] = nonzero["_date"].dt.to_period("M")
    monthly_grouped = nonzero.groupby(["_month", "owner"], as_index=False)["count"].sum()
    monthly_lookup = {
        (owner, month): int(count)
        for month, owner, count in zip(
            monthly_grouped["_month"].tolist(),
            monthly_grouped["owner"].tolist(),
            monthly_grouped["count"].tolist(),
        )
    }

    def _build_monthly_period(
        months: pd.DatetimeIndex,
        *,
        key: str,
        multi_year: bool,
    ) -> StaffActivityPeriod:
        col_labels = tuple(
            month.strftime("%b %y") if multi_year else month.strftime("%b")
            for month in months
        )
        col_hover = tuple(month.strftime("%b %Y") for month in months)
        month_periods = [month.to_period("M") for month in months]
        count_rows = tuple(
            tuple(int(monthly_lookup.get((owner, period), 0)) for period in month_periods)
            for owner in rows
        )
        tick_indices: tuple[int, ...] | None = None
        if len(col_labels) > 18:
            step = max(2, math.ceil(len(col_labels) / 12))
            ticks = list(range(0, len(col_labels), step))
            if ticks[-1] != len(col_labels) - 1:
                ticks.append(len(col_labels) - 1)
            tick_indices = tuple(ticks)
        summary = staff_activity_summary(
            count_rows, col_hover, period_key=key, staff_order=rows
        )
        return StaffActivityPeriod(
            key=key,
            label="All years" if key == "all" else key,
            granularity="monthly",
            x_title="Submission month",
            col_labels=col_labels,
            col_hover_labels=col_hover,
            count_rows=count_rows,
            tick_indices=tick_indices,
            summary=summary,
        )

    periods: dict[str, StaffActivityPeriod] = {}
    if len(years) > 1:
        all_months = pd.date_range(
            monthly_grouped["_month"].min().to_timestamp(),
            monthly_grouped["_month"].max().to_timestamp(),
            freq="MS",
        )
        periods["all"] = _build_monthly_period(all_months, key="all", multi_year=True)
    for year in years:
        year_key = str(year)
        year_months_series = monthly_grouped.loc[
            monthly_grouped["_month"].dt.year.eq(year), "_month"
        ]
        year_months = pd.date_range(
            year_months_series.min().to_timestamp(),
            year_months_series.max().to_timestamp(),
            freq="MS",
        )
        periods[year_key] = _build_monthly_period(
            year_months, key=year_key, multi_year=False
        )

    # Compute last-30-days daily grouping once and reuse for chart view and disclosure.
    days = pd.date_range(end=end_date, periods=30, freq="D")
    start_date = days[0]
    recent_slice = nonzero.loc[
        nonzero["_date"].ge(start_date) & nonzero["_date"].le(end_date)
    ]
    recent_grouped = recent_slice.groupby(["_date", "owner"], as_index=False)["count"].sum()
    recent_lookup = {
        (owner, day): int(count)
        for day, owner, count in zip(
            recent_grouped["_date"].tolist(),
            recent_grouped["owner"].tolist(),
            recent_grouped["count"].tolist(),
        )
    }
    recent_labels = tuple(_format_month_day(day) for day in days)
    recent_hover = tuple(day.strftime("%Y-%m-%d") for day in days)
    recent_rows = tuple(
        tuple(int(recent_lookup.get((owner, day), 0)) for day in days)
        for owner in rows
    )
    periods["recent_30d"] = StaffActivityPeriod(
        key="recent_30d",
        label="Last 30 days",
        granularity="daily",
        x_title=content.CHART_LABELS.submitted_date,
        col_labels=recent_labels,
        col_hover_labels=recent_hover,
        count_rows=recent_rows,
        tick_indices=(0, 5, 10, 15, 20, 25, 29),
        summary=staff_activity_summary(
            recent_rows, recent_hover, period_key="recent_30d", staff_order=rows
        ),
    )

    # Build nonzero-only disclosure rows from the exact same grouped tables.
    monthly_sorted = monthly_grouped.copy()
    monthly_sorted["_is_missing"] = monthly_sorted["owner"].eq(content.MISSING_SUBMITTER)
    monthly_sorted["_sort_label"] = monthly_sorted["owner"].str.casefold()
    monthly_sorted = monthly_sorted.sort_values(
        ["_month", "_is_missing", "count", "_sort_label"],
        ascending=[True, True, False, True],
        kind="stable",
    )
    disclosure_rows: list[StaffActivityTableRow] = []
    for month_period, owner, count in zip(
        monthly_sorted["_month"].tolist(),
        monthly_sorted["owner"].tolist(),
        monthly_sorted["count"].tolist(),
    ):
        month_ts = month_period.to_timestamp()
        disclosure_rows.append(
            StaffActivityTableRow(
                period_display=month_ts.strftime("%b %Y"),
                owner=str(owner),
                count=int(count),
                year=str(month_ts.year),
                period_kind="monthly",
            )
        )

    recent_sorted = recent_grouped.copy()
    if not recent_sorted.empty:
        recent_sorted["_is_missing"] = recent_sorted["owner"].eq(content.MISSING_SUBMITTER)
        recent_sorted["_sort_label"] = recent_sorted["owner"].str.casefold()
        recent_sorted = recent_sorted.sort_values(
            ["_date", "_is_missing", "count", "_sort_label"],
            ascending=[True, True, False, True],
            kind="stable",
        )
        for day_ts, owner, count in zip(
            recent_sorted["_date"].tolist(),
            recent_sorted["owner"].tolist(),
            recent_sorted["count"].tolist(),
        ):
            disclosure_rows.append(
                StaffActivityTableRow(
                    period_display=day_ts.strftime("%Y-%m-%d"),
                    owner=str(owner),
                    count=int(count),
                    year="recent_30d",
                    period_kind="recent_30d",
                )
            )

    return StaffActivityView(
        staff_order=tuple(rows),
        periods=periods,
        default_key=str(years[0]),
        disclosure_rows=tuple(disclosure_rows),
        dated_submissions=raw_dated_total,
        excluded_dated=excluded_dated,
    )


@dataclass(frozen=True)
class TimeSeriesView:
    """Shared daily snapshot selection and 7-day completed-case series."""

    daily_history: pd.DataFrame
    recent_closures: pd.DataFrame | None
    recent_closures_total: int


def latest_daily_history(history: pd.DataFrame) -> pd.DataFrame:
    """Select the latest saved run from each Eastern calendar day."""
    if history.empty or "generated_at" not in history.columns:
        return history.iloc[0:0].copy()

    snapshots = history.copy()
    snapshots["_source_order"] = range(len(snapshots))
    snapshots["_local_run_time"] = dashboard_time_series(snapshots["generated_at"])
    snapshots = snapshots.dropna(subset=["_local_run_time"])
    if snapshots.empty:
        return snapshots.drop(columns=["_source_order", "_local_run_time"])

    snapshots["_snapshot_date"] = snapshots["_local_run_time"].dt.date
    snapshots["_run_id_sort"] = (
        snapshots["run_id"].fillna("").astype(str)
        if "run_id" in snapshots.columns
        else ""
    )
    latest = (
        snapshots.sort_values(
            [
                "_snapshot_date",
                "_local_run_time",
                "_run_id_sort",
                "_source_order",
            ],
            kind="stable",
        )
        .drop_duplicates(subset=["_snapshot_date"], keep="last")
        .sort_values("_snapshot_date", kind="stable")
    )
    return latest.drop(
        columns=[
            "_source_order",
            "_local_run_time",
            "_snapshot_date",
            "_run_id_sort",
        ]
    ).reset_index(drop=True)


def recent_closures_series(
    table: pd.DataFrame,
    generated_at: pd.Timestamp,
) -> pd.DataFrame | None:
    """Return the seven most recent completed Eastern days with zero-filled counts."""
    required_columns = {"closed_date", "closed_count"}
    if not required_columns.issubset(table.columns):
        return None
    generated_date = dashboard_timestamp(generated_at).tz_localize(None).normalize()
    completed_dates = pd.date_range(
        end=generated_date - pd.Timedelta(days=1),
        periods=7,
        freq="D",
    )
    recent = pd.DataFrame({"closed_date": completed_dates})
    observed = table[["closed_date", "closed_count"]].copy()
    observed["closed_date"] = pd.to_datetime(
        observed["closed_date"], errors="coerce"
    ).dt.normalize()
    observed["closed_count"] = pd.to_numeric(observed["closed_count"], errors="coerce")
    observed = (
        observed.dropna(subset=["closed_date", "closed_count"])
        .groupby("closed_date", as_index=False)["closed_count"]
        .sum()
    )
    recent = recent.merge(observed, on="closed_date", how="left")
    recent["closed_count"] = recent["closed_count"].fillna(0).astype(int)
    return recent


def prepare_time_series(
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
) -> TimeSeriesView:
    """Prepare latest daily history and 7-day recent closures once for charts and tables."""
    daily_history = latest_daily_history(history)
    daily_closures = analytics.chart_tables.get(
        "daily_closures", pd.DataFrame(columns=["closed_date", "closed_count"])
    )
    recent = recent_closures_series(daily_closures, analytics.generated_at)
    recent_total = int(recent["closed_count"].sum()) if recent is not None else 0
    return TimeSeriesView(
        daily_history=daily_history,
        recent_closures=recent,
        recent_closures_total=recent_total,
    )


_EVALUATION_REQUIRED_COLUMNS = {
    "evaluation_type",
    "total_count",
    "in_progress_count",
    "completed_count",
    "completion_rate",
    "backlog_count",
    "open_age_valid_count",
    "median_open_age_days",
    "completion_valid_count",
    "median_completion_days",
}


@dataclass(frozen=True)
class EvaluationTypeRow:
    """Prepared evaluation-type summary row for table rendering."""

    evaluation_type: str
    total_count: int
    in_progress_count: int
    completed_count: int
    completion_rate: float | None
    backlog_count: int
    open_age_valid_count: int
    median_open_age_days: float | None
    completion_valid_count: int
    median_completion_days: float | None


@dataclass(frozen=True)
class EvaluationTotals:
    """Overall evaluation totals and coverage-aware medians from analytics."""

    total_count: int
    open_count: int
    completed_count: int
    completion_rate: float | None
    backlog_count: int
    open_age_valid_count: int | None
    median_open_age_days: float | None
    completion_valid_count: int | None
    median_completion_days: float | None


@dataclass(frozen=True)
class EvaluationSummaryView:
    """Prepared evaluation progress table inputs isolated from DataFrame.attrs."""

    rows: tuple[EvaluationTypeRow, ...]
    totals: EvaluationTotals | None
    type_count: int
    total_cases: int


def _optional_float(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _optional_int(value: object) -> int | None:
    if value is None or pd.isna(value):
        return None
    return int(value)


def prepare_evaluation_summary(summary: pd.DataFrame) -> EvaluationSummaryView:
    """Read evaluation rows, overall counts, and coverage-aware medians from analytics."""
    if summary.empty or "total_count" not in summary.columns:
        return EvaluationSummaryView(rows=(), totals=None, type_count=0, total_cases=0)

    type_count = int(len(summary))
    attrs = summary.attrs
    total_cases = int(
        pd.to_numeric(summary["total_count"], errors="coerce").fillna(0).sum()
    )
    overall_total_attr = _optional_int(attrs.get("overall_total_count"))
    attrs_match = overall_total_attr is None or overall_total_attr == total_cases
    if not _EVALUATION_REQUIRED_COLUMNS.issubset(summary.columns):
        return EvaluationSummaryView(
            rows=(),
            totals=None,
            type_count=type_count,
            total_cases=total_cases,
        )

    rows: list[EvaluationTypeRow] = []
    for _, row in summary.iterrows():
        rows.append(
            EvaluationTypeRow(
                evaluation_type=str(row["evaluation_type"]),
                total_count=int(row["total_count"]),
                in_progress_count=int(row["in_progress_count"]),
                completed_count=int(row["completed_count"]),
                completion_rate=_optional_float(row["completion_rate"]),
                backlog_count=int(row["backlog_count"]),
                open_age_valid_count=int(row["open_age_valid_count"]),
                median_open_age_days=_optional_float(row["median_open_age_days"]),
                completion_valid_count=int(row["completion_valid_count"]),
                median_completion_days=_optional_float(row["median_completion_days"]),
            )
        )

    totals: EvaluationTotals | None = None
    if len(rows) > 1:
        overall_total = total_cases
        overall_open = sum(row.in_progress_count for row in rows)
        overall_completed = sum(row.completed_count for row in rows)
        overall_backlog = sum(row.backlog_count for row in rows)
        overall_rate = (overall_completed / overall_total) if overall_total else None
        totals = EvaluationTotals(
            total_count=overall_total,
            open_count=overall_open,
            completed_count=overall_completed,
            completion_rate=overall_rate,
            backlog_count=overall_backlog,
            open_age_valid_count=(
                _optional_int(attrs.get("overall_open_age_valid_count"))
                if attrs_match
                else None
            ),
            median_open_age_days=(
                _optional_float(attrs.get("overall_median_open_age_days"))
                if attrs_match
                else None
            ),
            completion_valid_count=(
                _optional_int(attrs.get("overall_completion_valid_count"))
                if attrs_match
                else None
            ),
            median_completion_days=(
                _optional_float(attrs.get("overall_median_completion_days"))
                if attrs_match
                else None
            ),
        )

    return EvaluationSummaryView(
        rows=tuple(rows),
        totals=totals,
        type_count=type_count,
        total_cases=total_cases,
    )


@dataclass(frozen=True)
class ObservationTableView:
    """Explicit presentation context and canonical submitter mapping for observations."""

    exceptions: pd.DataFrame
    presentation: content.PresentationContext
    owner_display_names: dict[str, str]
    shown_count: int
    total_count: int


def prepare_observations(
    analytics: AnalyticsBundle,
    *,
    staff_volume: StaffVolumeView | None = None,
    df: pd.DataFrame | None = None,
) -> ObservationTableView:
    """Bundle observation inputs without attaching presentation metadata to DataFrame.attrs."""
    owner_display_names = (
        staff_volume.canonical_owners
        if staff_volume is not None
        else canonical_submitter_map(analytics, df)
    )
    count = int(len(analytics.exceptions))
    return ObservationTableView(
        exceptions=analytics.exceptions,
        presentation=analytics.presentation,
        owner_display_names=owner_display_names,
        shown_count=count,
        total_count=count,
    )


OPEN_CASE_FIELDS = (
    "record_id",
    "item_label",
    "step_name",
    "age_days",
    "idle_days",
    "age_label",
    "idle_label",
    "last_activity_at",
    "evaluation_type",
    "owner",
    "is_backlog",
)


@dataclass(frozen=True)
class OpenCaseRow:
    """Allowlisted open-case record shared by Evaluation Types and Staff drilldowns."""

    record_id: str
    item_label: str
    step_name: str
    age_days: float | None
    idle_days: float | None
    age_label: str
    idle_label: str
    last_activity_at: str
    evaluation_type: str
    owner: str
    is_backlog: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "record_id": self.record_id,
            "item_label": self.item_label,
            "step_name": self.step_name,
            "age_days": self.age_days,
            "idle_days": self.idle_days,
            "age_label": self.age_label,
            "idle_label": self.idle_label,
            "last_activity_at": self.last_activity_at,
            "evaluation_type": self.evaluation_type,
            "owner": self.owner,
            "is_backlog": self.is_backlog,
        }

    def to_evaluation_dict(self) -> dict[str, object]:
        return {
            "evaluation_type": self.evaluation_type,
            "record_id": self.record_id,
            "item_label": self.item_label,
            "step_name": self.step_name,
            "age_days": self.age_days,
            "idle_days": self.idle_days,
            "age_label": self.age_label,
            "idle_label": self.idle_label,
            "last_activity_at": self.last_activity_at,
            "is_backlog": self.is_backlog,
        }

    def to_staff_dict(self) -> dict[str, object]:
        return {
            "owner": self.owner,
            "record_id": self.record_id,
            "item_label": self.item_label,
            "step_name": self.step_name,
            "age_days": self.age_days,
            "idle_days": self.idle_days,
            "age_label": self.age_label,
            "idle_label": self.idle_label,
            "last_activity_at": self.last_activity_at,
            "is_backlog": self.is_backlog,
        }


def _clean_text(value: object, *, missing: str = "") -> str:
    if value is None or pd.isna(value):
        return missing
    text = str(value).strip()
    return text if text else missing


def prepare_open_case_rows(
    analytics: AnalyticsBundle,
    *,
    staff_volume: StaffVolumeView | None = None,
    df: pd.DataFrame | None = None,
) -> tuple[OpenCaseRow, ...]:
    """Build the single allowlisted open-case dataset shared by drilldown panels."""
    open_cases = analytics.in_the_works
    if open_cases.empty:
        return ()

    canonical_owners = (
        staff_volume.canonical_owners
        if staff_volume is not None
        else canonical_submitter_map(analytics, df)
    )
    backlog_index = (
        set(analytics.backlog.index) if not analytics.backlog.empty else set()
    )

    last_activity_labels = (
        dashboard_time_series(open_cases["last_activity_at"])
        .dt.strftime("%Y-%m-%d %I:%M %p %Z")
        .fillna("")
        .tolist()
        if "last_activity_at" in open_cases.columns
        else [""] * len(open_cases)
    )
    age_vals = (
        pd.to_numeric(open_cases["age_days"], errors="coerce").tolist()
        if "age_days" in open_cases.columns
        else [float("nan")] * len(open_cases)
    )
    idle_vals = (
        pd.to_numeric(open_cases["idle_days"], errors="coerce").tolist()
        if "idle_days" in open_cases.columns
        else [float("nan")] * len(open_cases)
    )
    record_ids = (
        open_cases["record_id"].tolist()
        if "record_id" in open_cases.columns
        else [None] * len(open_cases)
    )
    item_labels = (
        open_cases["item_label"].tolist()
        if "item_label" in open_cases.columns
        else [None] * len(open_cases)
    )
    step_names = (
        open_cases["step_name"].tolist()
        if "step_name" in open_cases.columns
        else [None] * len(open_cases)
    )
    raw_owners = (
        open_cases["owner"].tolist()
        if "owner" in open_cases.columns
        else [None] * len(open_cases)
    )

    rows: list[OpenCaseRow] = []
    for (
        idx,
        record_id,
        raw_label,
        raw_step,
        raw_owner,
        age_val,
        idle_val,
        last_activity_label,
    ) in zip(
        open_cases.index.tolist(),
        record_ids,
        item_labels,
        step_names,
        raw_owners,
        age_vals,
        idle_vals,
        last_activity_labels,
    ):
        rows.append(
            OpenCaseRow(
                record_id=_clean_text(record_id, missing=content.COMMON.missing_value),
                item_label=_clean_text(raw_label, missing=""),
                step_name=_clean_text(raw_step, missing="No step"),
                age_days=None if pd.isna(age_val) else float(age_val),
                idle_days=None if pd.isna(idle_val) else float(idle_val),
                age_label=format_one_decimal(age_val, suffix=" days", missing="—"),
                idle_label=format_one_decimal(idle_val, suffix=" days", missing="—"),
                last_activity_at=last_activity_label,
                evaluation_type=parse_evaluation_type(raw_label),
                owner=canonical_submitter(raw_owner, canonical_owners),
                is_backlog=idx in backlog_index,
            )
        )
    return tuple(rows)
