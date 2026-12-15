"""Excel audit workbook generation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import dashboard_content as content
from . import theme
from .analytics import AnalyticsBundle
from .number_format import round_one_decimal
from .time_utils import dashboard_timestamp


BLUE = theme.excel_color("workbook-primary")
DARK = theme.excel_color("workbook-text")
MUTED = theme.excel_color("workbook-muted")
BORDER = theme.excel_color("workbook-border")
FONT_FAMILY = theme.value("workbook-font-family")
FONT_SIZE = theme.number("workbook-font-size")
TITLE_SIZE = theme.number("workbook-title-size")
SUMMARY_SIZE = theme.number("workbook-summary-font-size")
ON_ACCENT = theme.excel_color("on-accent")
SURFACE = theme.excel_color("surface")
TABLE_STYLE = theme.value("workbook-table-style")
EXCEL_COLUMN_NAMES = {"record_id": "package_id"}

_COL_PADDING = theme.number("workbook-column-padding")
_COL_MIN = theme.number("workbook-column-min")
_COL_MAX = theme.number("workbook-column-max")
_THIN_SIDE = Side(style="thin", color=BORDER)
_BOTTOM_BORDER = Border(bottom=_THIN_SIDE)
_HEADER_FILL = PatternFill("solid", fgColor=BLUE)
_HEADER_FONT = Font(name=FONT_FAMILY, size=FONT_SIZE, color=ON_ACCENT, bold=True)
_HEADER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)
_DATA_FONT = Font(name=FONT_FAMILY, size=FONT_SIZE, color=DARK)
_ALIGN_TOP = Alignment(vertical="top", wrap_text=False)
_ALIGN_TOP_WRAP = Alignment(vertical="top", wrap_text=True)
_SUMMARY_FILL = PatternFill("solid", fgColor=SURFACE)
_SUMMARY_LABEL_FONT = Font(name=FONT_FAMILY, size=SUMMARY_SIZE, bold=True, color=DARK)
_SUMMARY_VALUE_FONT = Font(name=FONT_FAMILY, size=SUMMARY_SIZE, bold=True, color=BLUE)
_SUMMARY_HELP_FONT = Font(name=FONT_FAMILY, size=SUMMARY_SIZE, color=MUTED)
_TITLE_FONT = Font(name=FONT_FAMILY, size=TITLE_SIZE, bold=True, color=DARK)
_MUTED_FONT = Font(name=FONT_FAMILY, size=FONT_SIZE, color=MUTED)
_WRAP_COLUMNS = frozenset({"item_label", "exception_reasons"})


def _excel_ready(df: pd.DataFrame) -> pd.DataFrame:
    """Apply workbook-specific column labels without changing canonical data names."""

    return df.rename(columns=EXCEL_COLUMN_NAMES)


def _one_decimal_column(column: str) -> bool:
    return column.endswith("_days") or column == "rolling_7_day_avg"


def _excel_value(value: Any, *, one_decimal: bool = False) -> Any:
    if value is None or pd.isna(value):
        return None
    if one_decimal:
        return round_one_decimal(value)
    if isinstance(value, pd.Timestamp):
        value = value.floor("us")
        if value.tzinfo is not None:
            value = dashboard_timestamp(value).tz_localize(None)
        return value.to_pydatetime()
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)[:32000]
    return value


def _write_dataframe(
    ws,
    df: pd.DataFrame,
    *,
    start_row: int = 1,
    start_col: int = 1,
    table_name: str | None = None,
    apply_sheet_layout: bool = False,
) -> None:
    columns = list(df.columns)
    col_count = len(columns)
    col_widths = [len(str(col)) for col in columns]
    is_date_col = [col.endswith("_at") for col in columns]
    is_decimal_col = [_one_decimal_column(col) for col in columns]
    col_aligns = [
        _ALIGN_TOP_WRAP if col in _WRAP_COLUMNS else _ALIGN_TOP for col in columns
    ]

    for col_offset, column in enumerate(columns):
        cell = ws.cell(row=start_row, column=start_col + col_offset)
        cell.value = str(column)
        cell.data_type = "s"
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = _HEADER_ALIGN
        if apply_sheet_layout:
            cell.border = _BOTTOM_BORDER

    if col_count and not df.empty:
        col_arrays = [df[col].tolist() for col in columns]
        for row_idx, row_values in enumerate(zip(*col_arrays), start=start_row + 1):
            for col_offset in range(col_count):
                raw_val = row_values[col_offset]
                val = _excel_value(raw_val, one_decimal=is_decimal_col[col_offset])
                cell = ws.cell(row=row_idx, column=start_col + col_offset)
                if isinstance(val, str):
                    cell.value = val
                    cell.data_type = "s"
                    val_len = len(val)
                else:
                    cell.value = val
                    val_len = len(str(val)) if val is not None else 0
                if val_len > col_widths[col_offset]:
                    col_widths[col_offset] = val_len
                cell.font = _DATA_FONT
                cell.alignment = col_aligns[col_offset]
                if apply_sheet_layout:
                    cell.border = _BOTTOM_BORDER
                if is_date_col[col_offset]:
                    cell.number_format = "yyyy-mm-dd hh:mm"
                elif is_decimal_col[col_offset]:
                    cell.number_format = "0.0"

    max_row = max(start_row + len(df), start_row + 1)
    max_col = start_col + col_count - 1
    if table_name and columns:
        ref = f"{get_column_letter(start_col)}{start_row}:{get_column_letter(max_col)}{max_row}"
        table = Table(displayName=table_name, ref=ref)
        table.tableStyleInfo = TableStyleInfo(
            name=TABLE_STYLE, showRowStripes=True, showColumnStripes=False
        )
        ws.add_table(table)

    if apply_sheet_layout:
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "A2"
        for col_offset, max_len in enumerate(col_widths):
            letter = get_column_letter(start_col + col_offset)
            ws.column_dimensions[letter].width = min(
                max(max_len + _COL_PADDING, _COL_MIN), _COL_MAX
            )


def _style_sheet(ws) -> None:
    """Apply standard sheet layout and borders for standalone callers."""

    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A2"
    for row in ws.iter_rows():
        for cell in row:
            cell.border = _BOTTOM_BORDER
    for column_cells in ws.columns:
        letter = get_column_letter(column_cells[0].column)
        max_len = max(
            (len(str(cell.value)) if cell.value is not None else 0)
            for cell in column_cells
        )
        ws.column_dimensions[letter].width = min(
            max(max_len + _COL_PADDING, _COL_MIN), _COL_MAX
        )


def _summary_scope_line(analytics: AnalyticsBundle) -> str:
    parts: list[str] = []
    if analytics.presentation.status_filters:
        statuses = ", ".join(
            content.status_display_label(status)
            for status in analytics.presentation.status_filters
            if str(status).strip()
        )
        if statuses:
            parts.append(f"Included statuses: {statuses}")
    undated = int(analytics.presentation.undated_completed_count)
    if undated > 0:
        label = "case has" if undated == 1 else "cases have"
        parts.append(f"{undated:,} completed {label} no usable completion date")
    return " · ".join(parts)


def _summary_sheet(ws, analytics: AnalyticsBundle, history: pd.DataFrame) -> None:
    ws.sheet_view.showGridLines = False
    title_val = _excel_value(analytics.dashboard_title)
    ws["A1"] = title_val
    if isinstance(title_val, str):
        ws["A1"].data_type = "s"
    ws["A1"].font = _TITLE_FONT
    generated_at = dashboard_timestamp(analytics.generated_at)
    ws["A2"] = (
        f"{content.PAGE.generated_prefix} "
        f"{generated_at.strftime('%Y-%m-%d %H:%M %Z')}"
    )
    ws["A2"].data_type = "s"
    ws["A2"].font = _MUTED_FONT
    scope_line = _summary_scope_line(analytics)
    if scope_line:
        ws["A3"] = scope_line
        ws["A3"].data_type = "s"
        ws["A3"].font = _MUTED_FONT
    ws.merge_cells("A1:D1")
    ws.merge_cells("A2:D2")
    if scope_line:
        ws.merge_cells("A3:D3")

    start_row = 4
    for index, kpi in enumerate(analytics.kpis):
        row = start_row + index
        c1 = ws.cell(row=row, column=1, value=kpi.label)
        c2 = ws.cell(row=row, column=2, value=kpi.value)
        c3 = ws.cell(row=row, column=3, value=kpi.help_text)
        c1.font = _SUMMARY_LABEL_FONT
        c2.font = _SUMMARY_VALUE_FONT
        c3.font = _SUMMARY_HELP_FONT
        for cell in (c1, c2, c3):
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.fill = _SUMMARY_FILL
            cell.border = _BOTTOM_BORDER
            cell.alignment = _ALIGN_TOP_WRAP

    ws["A12"] = content.WORKBOOK.recent_trends_heading
    ws["A12"].data_type = "s"
    ws["A12"].font = _SUMMARY_LABEL_FONT
    trend = history.tail(12).copy()
    if not trend.empty:
        summary_cols = [
            "generated_at",
            "in_the_works_count",
            "backlog_count",
            "reached_end_today_count",
            "median_age_days",
            "age_valid_count",
            "age_total_count",
            "exception_count",
        ]
        _write_dataframe(
            ws,
            trend[[column for column in summary_cols if column in trend.columns]],
            start_row=13,
            table_name="SummaryTrendTable",
            apply_sheet_layout=False,
        )
    else:
        ws["A13"] = content.WORKBOOK.empty_trends_message
        ws["A13"].data_type = "s"
        ws["A13"].font = _SUMMARY_HELP_FONT

    widths = dict(zip("ABCDE", theme.integers("workbook-summary-widths"), strict=True))
    for letter, width in widths.items():
        ws.column_dimensions[letter].width = width


def export_workbook(
    *,
    df: pd.DataFrame,
    analytics: AnalyticsBundle,
    history: pd.DataFrame,
    owner_history: pd.DataFrame,
    output_path: Path,
    monthly_completion_history: pd.DataFrame | None = None,
) -> Path:
    """Write a manager-readable audit workbook."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    summary = workbook.active
    summary.title = content.WORKBOOK.sheet_names["summary"]
    _summary_sheet(summary, analytics, history)
    if monthly_completion_history is None:
        monthly_completion_history = pd.DataFrame(
            columns=[
                "run_id",
                "generated_at",
                "snapshot_date",
                "source",
                "definition_hash",
                "metric_definition_version",
                "app_version",
                "closed_month",
                "closed_count",
                "median_completion_days",
                "completion_valid_count",
                "completion_total_count",
            ]
        )

    sheets = [
        (
            content.WORKBOOK.sheet_names["normalized_records"],
            df,
            "NormalizedRecordsTable",
        ),
        (
            content.WORKBOOK.sheet_names["in_the_works"],
            analytics.in_the_works,
            "InTheWorksTable",
        ),
        (
            content.WORKBOOK.sheet_names["backlog"],
            analytics.backlog,
            "BacklogTable",
        ),
        (
            content.WORKBOOK.sheet_names["aging_by_step"],
            analytics.chart_tables["aging_by_step"],
            "AgeByStepTable",
        ),
        (
            content.WORKBOOK.sheet_names["submitted_by_activity"],
            analytics.chart_tables["submitted_by_workload"],
            "SubmittedByActivityTable",
        ),
        (
            content.WORKBOOK.sheet_names["daily_closures"],
            analytics.chart_tables["daily_closures"],
            "DailyClosuresTable",
        ),
        (
            content.WORKBOOK.sheet_names["closed_by_month"],
            analytics.chart_tables["closed_by_month"],
            "ClosedByMonthTable",
        ),
        (
            content.WORKBOOK.sheet_names["exceptions"],
            analytics.exceptions,
            "ExceptionsTable",
        ),
        (
            content.WORKBOOK.sheet_names["history_trends"],
            history,
            "HistoryTrendsTable",
        ),
        (
            content.WORKBOOK.sheet_names["owner_history"],
            owner_history,
            "OwnerHistoryTable",
        ),
        (
            content.WORKBOOK.sheet_names["completion_history"],
            monthly_completion_history,
            "CompletionHistoryTable",
        ),
    ]
    for sheet_name, table_df, table_name in sheets:
        ws = workbook.create_sheet(sheet_name)
        write_df = _excel_ready(table_df)
        _write_dataframe(
            ws,
            write_df,
            table_name=table_name,
            apply_sheet_layout=True,
        )

    for ws in workbook.worksheets:
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    workbook.save(output_path)
    return output_path
