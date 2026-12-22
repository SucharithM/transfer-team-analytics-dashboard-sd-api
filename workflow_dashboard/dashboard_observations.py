"""Local observation lookup, triage, and sorting; printing always includes the full table."""
from collections import Counter
import html
import json
import pandas as pd

from . import dashboard_content as content
from .analytics import canonical_submitter, submitter_display_map
from .charts.common import workflow_step_role
from .dashboard_content import MISSING_SUBMITTER, status_display_label
from .number_format import format_one_decimal
from .time_utils import dashboard_time_series


FILTERS = (
    ('step_name', 'Workflow step', 'steps'),
    ('status', 'Status', 'statuses'),
    ('owner', 'Submitter', 'submitters'),
)


def observation_value(column, value, *, owner_display_names=None):
    if column == 'owner':
        return canonical_submitter(value, owner_display_names)
    if value is None or pd.isna(value) or not str(value).strip():
        return {'step_name': 'No step', 'status': 'No status'}.get(column, '')
    text = str(value).strip()
    if column == 'status':
        return status_display_label(text)
    return text


def format_reason_label(reason: str) -> str:
    """Format canonical reason text for crisp UI display without altering analytics data."""
    return str(reason).strip().replace('>=', '≥')


def observation_reason_kind(reason: str) -> str:
    """Classify an observation reason as data-integrity ('data') or timing ('timing')."""
    lower = str(reason).strip().casefold()
    if (
        lower.startswith(("missing ", "unusable ", "conflicting "))
        or "after report" in lower
        or "before case" in lower
    ):
        return 'data'
    return 'timing'


def observation_triage(exceptions: pd.DataFrame) -> str:
    if exceptions.empty or 'exception_reasons' not in exceptions.columns:
        return ''
    counts: Counter[str] = Counter()
    for value in exceptions['exception_reasons'].dropna():
        for reason in str(value).split('; '):
            cleaned = reason.strip()
            if cleaned:
                counts[cleaned] += 1
    if not counts:
        return ''
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    total = len(exceptions)
    buttons = [
        '<button type="button" class="observation-triage-button" data-reason-filter="" aria-pressed="true">'
        '<span class="observation-triage-label">All observations</span>'
        f'<span class="observation-triage-count">{total:,}</span>'
        '</button>'
    ]
    for reason, count in ordered:
        kind = observation_reason_kind(reason)
        label = html.escape(format_reason_label(reason))
        canonical = html.escape(reason, quote=True)
        buttons.append(
            f'<button type="button" class="observation-triage-button" data-reason-filter="{canonical}" '
            f'data-reason-kind="{kind}" aria-pressed="false">'
            '<span class="observation-triage-dot" aria-hidden="true"></span>'
            f'<span class="observation-triage-label">{label}</span>'
            f'<span class="observation-triage-count">{count:,}</span>'
            '</button>'
        )
    note = (
        '<p class="observation-triage-note">Cases can match more than one reason</p>'
        if len(ordered) > 1
        else ''
    )
    return (
        '<div class="observation-triage" id="observation-triage" hidden>'
        '<div class="observation-triage-group" role="group" aria-label="Filter by observation reason">'
        + ''.join(buttons)
        + '</div>'
        + note
        + '</div>'
    )


def observation_controls(
    exceptions: pd.DataFrame,
    *,
    owner_display_names: dict[str, str] | None = None,
) -> str:
    if exceptions.empty:
        return ''
    owner_names = (
        owner_display_names
        if owner_display_names is not None
        else submitter_display_map(exceptions)
    )

    def select(column, label, values, all_label):
        sort_key = (
            (lambda value: (value == MISSING_SUBMITTER, value.casefold()))
            if column == 'owner'
            else str.casefold
        )
        options = ''.join(
            f'<option value="{html.escape(value, quote=True)}">{html.escape(value)}</option>'
            for value in sorted(set(values), key=sort_key)
        )
        return (
            f'<div class="observation-filter">'
            f'<label for="observation-{column}">{label}</label>'
            f'<select id="observation-{column}"><option value="">{all_label}</option>{options}</select>'
            f'</div>'
        )

    filters = ''
    for column, label, plural in FILTERS:
        values = exceptions[column] if column in exceptions else [None]
        filters += select(
            column,
            label,
            [observation_value(column, value, owner_display_names=owner_names) for value in values],
            f'All {plural}',
        )

    search_field = (
        '<div class="observation-filter observation-search-field">'
        '<label for="observation-search">Search</label>'
        '<div class="observation-search-wrap">'
        '<svg class="observation-search-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>'
        '<input id="observation-search" type="search" placeholder="Package ID or item label" autocomplete="off">'
        '</div></div>'
    )
    triage = observation_triage(exceptions)
    return (
        triage
        + '<div class="observation-controls" id="observation-controls" hidden>'
        + search_field
        + filters
        + '<button type="button" class="observation-clear-button" id="observation-clear" disabled>Clear filters</button>'
        + '</div>'
        + '<p id="observation-no-matches" class="empty-table" hidden>No observations match these filters</p>'
    )


OBSERVATION_SORT_SPECS: dict[str, tuple[str, str, str]] = {
    "record_id": ("record-id", "text", ""),
    "item_label": ("item-label", "text", ""),
    "age_days": ("age-days", "number", "numeric-col"),
    "idle_days": ("idle-days", "number", "numeric-col"),
    "step_name": ("step-name", "text", ""),
    "status": ("status", "text", ""),
    "owner": ("owner", "text", ""),
    "submitted_at": ("submitted-at", "number", ""),
    "last_activity_at": ("last-activity-at", "number", ""),
}


def observation_cell(column: str, value: object) -> str:
    if column == "owner":
        return html.escape(observation_value(column, value))
    if pd.isna(value) or str(value) == "":
        return ""
    if column == "exception_reasons":
        parts = [part.strip() for part in str(value).split("; ") if part.strip()]
        if not parts:
            return ""
        tags = "".join(
            f'<span class="observation-reason-tag" data-reason-kind="{observation_reason_kind(part)}">'
            f"{html.escape(format_reason_label(part))}</span>"
            for part in parts
        )
        return f'<div class="observation-reason-list">{tags}</div>'
    label = html.escape(observation_value(column, value))
    if column == "step_name":
        role = workflow_step_role(value)
        return (
            f'<span class="observation-step">'
            f'<span class="role-dot" data-role="{role}" aria-hidden="true"></span>'
            f"<span>{label}</span></span>"
        )
    if column != "status":
        return label
    kind = {
        "inprogress": "progress",
        "needsreview": "review",
        "completed": "completed",
    }.get("".join(str(value).casefold().split()), "unknown")
    return f'<span class="observation-status status-{kind}">{label}</span>'


def observation_table_html(
    exceptions: pd.DataFrame,
    *,
    context: content.PresentationContext | None = None,
    owner_display_names: dict[str, str] | None = None,
) -> str:
    presentation = (
        context
        or exceptions.attrs.get("presentation")
        or content.PresentationContext()
    )
    owner_names = (
        owner_display_names
        if owner_display_names is not None
        else exceptions.attrs.get("submitter_display_names")
    )
    if owner_names is None:
        owner_names = submitter_display_map(exceptions)
    columns = (
        "record_id",
        "item_label",
        "exception_reasons",
        "age_days",
        "idle_days",
        "step_name",
        "status",
        "owner",
        "submitted_at",
        "last_activity_at",
    )
    if exceptions.empty:
        return (
            '<div class="empty-table">'
            f"{html.escape(content.OBSERVATION_TABLE.empty_message)}</div>"
        )
    table = exceptions[
        [column for column in columns if column in exceptions.columns]
    ].copy()
    if "age_days" in table.columns:
        table["_age_sort"] = pd.to_numeric(table["age_days"], errors="coerce")
        table = table.sort_values(
            "_age_sort",
            ascending=False,
            na_position="last",
            kind="stable",
        ).drop(columns="_age_sort")

    raw_numeric: dict[str, list[float | None]] = {}
    for duration_col in ("age_days", "idle_days"):
        if duration_col in table.columns:
            numeric_series = pd.to_numeric(table[duration_col], errors="coerce")
            raw_numeric[duration_col] = [
                None if pd.isna(v) else float(v) for v in numeric_series.tolist()
            ]
            table[duration_col] = [
                format_one_decimal(v, suffix=" days", missing="—")
                for v in raw_numeric[duration_col]
            ]

    raw_timestamps: dict[str, list[str]] = {}
    for date_col in ("submitted_at", "last_activity_at"):
        if date_col in table.columns:
            ts_series = dashboard_time_series(table[date_col])
            raw_timestamps[date_col] = [
                "" if pd.isna(ts) else str(int(ts.value // 1_000_000))
                for ts in ts_series.tolist()
            ]
            table[date_col] = ts_series.dt.strftime("%Y-%m-%d %I:%M %p %Z").fillna("")

    sort_icon = (
        '<svg class="table-sort-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
        '<path class="sort-up" d="M5 6.5 8 3.5 11 6.5"/>'
        '<path class="sort-down" d="M5 9.5 8 12.5 11 9.5"/>'
        "</svg>"
    )
    header_parts = []
    for column in table.columns:
        label = html.escape(
            content.OBSERVATION_TABLE.header_labels.get(
                column, column.replace("_", " ").title()
            )
        )
        spec = OBSERVATION_SORT_SPECS.get(column)
        if spec:
            sort_key, sort_type, col_class = spec
            class_attr = f' class="{col_class}"' if col_class else ""
            aria_sort = "descending" if column == "age_days" else "none"
            header_parts.append(
                f'<th scope="col" data-field="{column}"{class_attr} aria-sort="{aria_sort}">'
                f'<button type="button" class="table-sort-button" '
                f'data-sort-key="{sort_key}" data-sort-type="{sort_type}">'
                f"<span>{label}</span>{sort_icon}</button></th>"
            )
        else:
            header_parts.append(f'<th scope="col" data-field="{column}">{label}</th>')
    headers = "".join(header_parts)

    thresholds = {
        "age_days": float(presentation.old_age_days),
        "idle_days": float(presentation.stale_idle_days),
    }

    rows = []
    table_columns = list(table.columns)
    col_lists = {col: table[col].tolist() for col in table_columns}
    row_count = len(table)
    age_num_list = raw_numeric.get("age_days")
    idle_num_list = raw_numeric.get("idle_days")
    sub_ts_list = raw_timestamps.get("submitted_at")
    act_ts_list = raw_timestamps.get("last_activity_at")
    record_id_list = col_lists.get("record_id")
    reasons_col = col_lists.get("exception_reasons")
    step_col = col_lists.get("step_name")
    status_col = col_lists.get("status")
    owner_col = col_lists.get("owner")
    item_label_col = col_lists.get("item_label")

    for row_idx in range(row_count):
        cell_parts = []
        for column in table_columns:
            value = col_lists[column][row_idx]
            classes: list[str] = []
            if column in ("age_days", "idle_days"):
                classes.append("numeric-cell")
                num_val = raw_numeric[column][row_idx]
                if num_val is None:
                    classes.append("is-missing")
                elif num_val >= thresholds[column] or num_val < 0:
                    classes.append("is-flagged")
                cell_html = html.escape(str(value))
            elif column in ("submitted_at", "last_activity_at"):
                if str(value) == "":
                    classes.append("is-missing")
                    cell_html = "—"
                else:
                    cell_html = html.escape(str(value))
            elif column == "owner":
                display_owner = observation_value(
                    column, value, owner_display_names=owner_names
                )
                if display_owner == content.MISSING_SUBMITTER:
                    classes.append("is-missing")
                cell_html = html.escape(display_owner)
            else:
                cell_html = observation_cell(column, value)
            class_attr = f' class="{" ".join(classes)}"' if classes else ""
            cell_parts.append(f'<td data-field="{column}"{class_attr}>{cell_html}</td>')

        package_raw = record_id_list[row_idx] if record_id_list is not None else ""
        package_text = "" if pd.isna(package_raw) else str(package_raw)
        package_id = html.escape(package_text, quote=True)
        raw_reasons = reasons_col[row_idx] if reasons_col is not None else ""
        reason_list = (
            []
            if pd.isna(raw_reasons) or not str(raw_reasons).strip()
            else [part.strip() for part in str(raw_reasons).split("; ") if part.strip()]
        )
        reasons = html.escape(json.dumps(reason_list), quote=True)
        step_val = observation_value(
            "step_name", step_col[row_idx] if step_col is not None else None
        )
        status_val = observation_value(
            "status", status_col[row_idx] if status_col is not None else None
        )
        owner_val = observation_value(
            "owner",
            owner_col[row_idx] if owner_col is not None else None,
            owner_display_names=owner_names,
        )
        step_esc = html.escape(step_val, quote=True)
        status_esc = html.escape(status_val, quote=True)
        owner_esc = html.escape(owner_val, quote=True)
        filter_attrs = (
            f'data-step_name="{step_esc}" data-status="{status_esc}" data-owner="{owner_esc}"'
        )
        item_label_text = observation_value(
            "item_label", item_label_col[row_idx] if item_label_col is not None else None
        )
        item_label = html.escape(item_label_text, quote=True)

        age_num = age_num_list[row_idx] if age_num_list is not None else None
        idle_num = idle_num_list[row_idx] if idle_num_list is not None else None
        sort_attrs = (
            f'data-sort-record-id="{package_id}" '
            f'data-sort-item-label="{item_label}" '
            f'data-sort-age-days="{"" if age_num is None else f"{age_num:.6f}"}" '
            f'data-sort-idle-days="{"" if idle_num is None else f"{idle_num:.6f}"}" '
            f'data-sort-step-name="{step_esc}" '
            f'data-sort-status="{status_esc}" '
            f'data-sort-owner="{owner_esc}" '
            f'data-sort-submitted-at="{sub_ts_list[row_idx] if sub_ts_list is not None else ""}" '
            f'data-sort-last-activity-at="{act_ts_list[row_idx] if act_ts_list is not None else ""}"'
        )
        rows.append(
            f'<tr data-package-id="{package_id}" data-item-label="{item_label}" '
            f'data-reasons="{reasons}" {filter_attrs} {sort_attrs}>'
            f'{"".join(cell_parts)}</tr>'
        )
    colgroup = "".join(f'<col data-field="{column}">' for column in table.columns)
    return (
        '<table class="data-table observation-table">'
        f"<colgroup>{colgroup}</colgroup><thead><tr>{headers}</tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table>'
    )
