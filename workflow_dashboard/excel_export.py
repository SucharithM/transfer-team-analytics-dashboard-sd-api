"""Excel audit workbook generation."""

from __future__ import annotations

import datetime as _dt
import io
import math
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import dashboard_content as content
from . import theme
from .analytics import AnalyticsBundle
from .number_format import round_one_decimal
from .time_utils import dashboard_time_series, dashboard_timestamp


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
_XML_ESCAPE = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})
_EXCEL_EPOCH = pd.Timestamp("1899-12-30")
_EXCEL_1900_CUTOFF = pd.Timestamp("1900-03-01")
_ONE_DAY = pd.Timedelta(days=1)
_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _sanitize_text(value: str) -> str:
    cleaned = ILLEGAL_CHARACTERS_RE.sub("", value)
    return cleaned[:32000] if len(cleaned) > 32000 else cleaned


def _inline_str_cell(ref: str, sid: int, text: str) -> str:
    escaped = text.translate(_XML_ESCAPE)
    if text and (
        text[0].isspace()
        or text[-1].isspace()
        or "\n" in text
        or "\r" in text
        or "\t" in text
    ):
        return f'<c r="{ref}" s="{sid}" t="inlineStr"><is><t xml:space="preserve">{escaped}</t></is></c>'
    return f'<c r="{ref}" s="{sid}" t="inlineStr"><is><t>{escaped}</t></is></c>'


def _register_data_sheet_styles(workbook: Workbook) -> dict[object, int]:
    """Register every composite data-sheet cell style once and return xf indices."""

    scratch = workbook.create_sheet("__style_registry__")
    style_ids: dict[object, int] = {}
    row_cursor = 1

    header_cell = scratch.cell(row=row_cursor, column=1)
    header_cell.fill = _HEADER_FILL
    header_cell.font = _HEADER_FONT
    header_cell.alignment = _HEADER_ALIGN
    header_cell.border = _BOTTOM_BORDER
    header_cell.number_format = "General"
    style_ids["header"] = int(workbook._cell_styles.add(header_cell._style))
    row_cursor += 1

    format_specs = (
        ("plain", "General"),
        ("date", "yyyy-mm-dd hh:mm"),
        ("dec", "0.0"),
        ("dt_default", "yyyy-mm-dd h:mm:ss"),
        ("d_default", "yyyy-mm-dd"),
    )
    for wrap in (False, True):
        align = _ALIGN_TOP_WRAP if wrap else _ALIGN_TOP
        for kind, num_fmt in format_specs:
            cell = scratch.cell(row=row_cursor, column=1)
            cell.font = _DATA_FONT
            cell.alignment = align
            cell.border = _BOTTOM_BORDER
            cell.number_format = num_fmt
            style_ids[(kind, wrap)] = int(workbook._cell_styles.add(cell._style))
            row_cursor += 1

    workbook.remove(scratch)
    return style_ids


def _resolve_sheet_targets(archive: zipfile.ZipFile) -> dict[str, str]:
    """Map worksheet title to its exact OOXML archive path using workbook rels."""

    wb_root = ET.fromstring(archive.read("xl/workbook.xml"))
    rels_root = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    rel_targets: dict[str, str] = {}
    for rel in rels_root.findall(f"{{{_PKG_REL_NS}}}Relationship"):
        rel_id = rel.attrib.get("Id")
        target = rel.attrib.get("Target")
        if rel_id and target:
            normalized = target.lstrip("/")
            if not normalized.startswith("xl/"):
                normalized = f"xl/{normalized}"
            rel_targets[rel_id] = normalized

    sheet_targets: dict[str, str] = {}
    for sheet in wb_root.findall(f".//{{{_MAIN_NS}}}sheet"):
        name = sheet.attrib.get("name")
        rel_id = sheet.attrib.get(f"{{{_REL_NS}}}id")
        if name and rel_id and rel_id in rel_targets:
            sheet_targets[name] = rel_targets[rel_id]
    return sheet_targets


def _extract_table_part_ids(sheet_xml: bytes) -> list[str]:
    root = ET.fromstring(sheet_xml)
    return [
        part.attrib[f"{{{_REL_NS}}}id"]
        for part in root.findall(f".//{{{_MAIN_NS}}}tablePart")
        if f"{{{_REL_NS}}}id" in part.attrib
    ]


def _prepare_column_cells(
    series: pd.Series,
    *,
    col_name: str,
    letter: str,
    row_strs: list[str],
    style_ids: dict[object, int],
) -> tuple[list[str], int]:
    """Serialize one DataFrame column to OOXML <c> elements and return max text width."""

    wrap = col_name in _WRAP_COLUMNS
    is_date_col = col_name.endswith("_at")
    is_decimal_col = _one_decimal_column(col_name)
    sid_plain = style_ids[("plain", wrap)]
    sid_date = style_ids[("date", wrap)]
    sid_dec = style_ids[("dec", wrap)]
    sid_dt = style_ids[("dt_default", wrap)]
    sid_d = style_ids[("d_default", wrap)]
    max_width = len(col_name)

    if not row_strs:
        return [], max_width

    dtype = series.dtype

    if is_decimal_col:
        sid = sid_dec
        empty_suffix = f'" s="{sid}"/>'
        val_mid = f'" s="{sid}"><v>'
        cells: list[str] = []
        for rn, raw in zip(row_strs, series.tolist()):
            if raw is None or (type(raw) is float and math.isnan(raw)):
                cells.append(f'<c r="{letter}{rn}{empty_suffix}')
                continue
            val = _excel_value(raw, one_decimal=True)
            if val is None:
                cells.append(f'<c r="{letter}{rn}{empty_suffix}')
            else:
                text_val = str(val)
                if len(text_val) > max_width:
                    max_width = len(text_val)
                cells.append(f'<c r="{letter}{rn}{val_mid}{text_val}</v></c>')
        return cells, max_width

    if pd.api.types.is_datetime64_any_dtype(dtype):
        sid = sid_date if is_date_col else sid_dt
        empty_suffix = f'" s="{sid}"/>'
        val_mid = f'" s="{sid}"><v>'
        if isinstance(dtype, pd.DatetimeTZDtype):
            local = dashboard_time_series(series).dt.tz_localize(None).dt.floor("us")
        else:
            local = series.dt.floor("us")
        valid_mask = local.notna()
        if not valid_mask.any():
            return [f'<c r="{letter}{rn}{empty_suffix}' for rn in row_strs], max_width
        has_micro = bool((local.loc[valid_mask].dt.microsecond != 0).any())
        dt_width = 26 if has_micro else 19
        if dt_width > max_width:
            max_width = dt_width
        has_pre_1900 = bool((local.loc[valid_mask] < _EXCEL_1900_CUTOFF).any())
        if not has_pre_1900:
            serials = ((local - _EXCEL_EPOCH) / _ONE_DAY).tolist()
            cells = [
                f'<c r="{letter}{rn}{empty_suffix}'
                if (v is None or v != v)
                else f'<c r="{letter}{rn}{val_mid}{v}</v></c>'
                for rn, v in zip(row_strs, serials)
            ]
            return cells, max_width
        cells = []
        for rn, ts in zip(row_strs, local.tolist()):
            if pd.isna(ts):
                cells.append(f'<c r="{letter}{rn}{empty_suffix}')
            else:
                serial = to_excel(ts.to_pydatetime())
                cells.append(f'<c r="{letter}{rn}{val_mid}{serial}</v></c>')
        return cells, max_width

    base_sid = sid_date if is_date_col else sid_plain

    if pd.api.types.is_bool_dtype(dtype) and dtype.kind == "b":
        true_suffix = f'" s="{base_sid}" t="b"><v>1</v></c>'
        false_suffix = f'" s="{base_sid}" t="b"><v>0</v></c>'
        vals = series.tolist()
        cells = [
            f'<c r="{letter}{rn}{true_suffix if v else false_suffix}'
            for rn, v in zip(row_strs, vals)
        ]
        bool_width = 5 if not all(vals) else 4
        if bool_width > max_width:
            max_width = bool_width
        return cells, max_width

    if pd.api.types.is_integer_dtype(dtype) and dtype.kind in ("i", "u"):
        val_mid = f'" s="{base_sid}"><v>'
        vals = series.tolist()
        cells = [
            f'<c r="{letter}{rn}{val_mid}{v}</v></c>'
            for rn, v in zip(row_strs, vals)
        ]
        width_hi = len(str(max(vals)))
        width_lo = len(str(min(vals)))
        if width_hi > max_width:
            max_width = width_hi
        if width_lo > max_width:
            max_width = width_lo
        return cells, max_width

    if pd.api.types.is_float_dtype(dtype) and dtype.kind == "f":
        empty_suffix = f'" s="{base_sid}"/>'
        val_mid = f'" s="{base_sid}"><v>'
        cells = []
        for rn, v in zip(row_strs, series.tolist()):
            if v is None or v != v or not math.isfinite(v):
                cells.append(f'<c r="{letter}{rn}{empty_suffix}')
            else:
                text_val = str(v)
                if len(text_val) > max_width:
                    max_width = len(text_val)
                cells.append(f'<c r="{letter}{rn}{val_mid}{text_val}</v></c>')
        return cells, max_width

    # General / string / object / nullable-extension column path.
    empty_suffix = f'" s="{base_sid}"/>'
    val_mid = f'" s="{base_sid}"><v>'
    dt_sid = sid_date if is_date_col else sid_dt
    d_sid = sid_date if is_date_col else sid_d
    cells = []
    for rn, raw in zip(row_strs, series.tolist()):
        ref = f"{letter}{rn}"
        if raw is None:
            cells.append(f'<c r="{ref}{empty_suffix}')
            continue
        raw_type = type(raw)
        if raw_type is str:
            cleaned = _sanitize_text(raw)
            if len(cleaned) > max_width:
                max_width = len(cleaned)
            cells.append(_inline_str_cell(ref, base_sid, cleaned))
            continue
        if raw_type is bool or isinstance(raw, np.bool_):
            val_b = bool(raw)
            b_width = 4 if val_b else 5
            if b_width > max_width:
                max_width = b_width
            cells.append(f'<c r="{ref}" s="{base_sid}" t="b"><v>{1 if val_b else 0}</v></c>')
            continue
        if raw_type is int or isinstance(raw, np.integer):
            text_val = str(int(raw))
            if len(text_val) > max_width:
                max_width = len(text_val)
            cells.append(f'<c r="{ref}{val_mid}{text_val}</v></c>')
            continue
        if raw_type is float or isinstance(raw, np.floating):
            fval = float(raw)
            if not math.isfinite(fval):
                cells.append(f'<c r="{ref}{empty_suffix}')
            else:
                text_val = str(fval)
                if len(text_val) > max_width:
                    max_width = len(text_val)
                cells.append(f'<c r="{ref}{val_mid}{text_val}</v></c>')
            continue
        if isinstance(raw, pd.Timestamp):
            if pd.isna(raw):
                cells.append(f'<c r="{ref}{empty_suffix}')
                continue
            ts = raw.floor("us")
            if ts.tzinfo is not None:
                ts = dashboard_timestamp(ts).tz_localize(None)
            py_dt = ts.to_pydatetime()
            dt_len = len(str(py_dt))
            if dt_len > max_width:
                max_width = dt_len
            cells.append(f'<c r="{ref}" s="{dt_sid}"><v>{to_excel(py_dt)}</v></c>')
            continue
        if isinstance(raw, _dt.datetime):
            py_dt = (
                dashboard_timestamp(pd.Timestamp(raw)).tz_localize(None).floor("us").to_pydatetime()
                if raw.tzinfo is not None
                else raw
            )
            dt_len = len(str(py_dt))
            if dt_len > max_width:
                max_width = dt_len
            cells.append(f'<c r="{ref}" s="{dt_sid}"><v>{to_excel(py_dt)}</v></c>')
            continue
        if isinstance(raw, _dt.date):
            d_len = len(str(raw))
            if d_len > max_width:
                max_width = d_len
            cells.append(f'<c r="{ref}" s="{d_sid}"><v>{to_excel(raw)}</v></c>')
            continue
        if pd.isna(raw):
            cells.append(f'<c r="{ref}{empty_suffix}')
            continue
        cleaned = _sanitize_text(str(raw))
        if len(cleaned) > max_width:
            max_width = len(cleaned)
        cells.append(_inline_str_cell(ref, base_sid, cleaned))

    return cells, max_width


def _build_data_sheet_xml(
    df: pd.DataFrame,
    *,
    style_ids: dict[object, int],
    table_part_ids: list[str],
) -> bytes:
    """Build complete OOXML worksheet bytes directly without per-cell openpyxl objects."""

    columns = [_sanitize_text(str(col)) for col in df.columns]
    col_count = len(columns)
    row_count = len(df)
    letters = [get_column_letter(idx + 1) for idx in range(col_count)]
    row_strs = [str(r) for r in range(2, row_count + 2)]

    col_cells_list: list[list[str]] = []
    col_widths: list[int] = []
    for idx, col in enumerate(df.columns):
        cells, width = _prepare_column_cells(
            df[col],
            col_name=columns[idx],
            letter=letters[idx],
            row_strs=row_strs,
            style_ids=style_ids,
        )
        col_cells_list.append(cells)
        col_widths.append(min(max(width + _COL_PADDING, _COL_MIN), _COL_MAX))

    dim_ref = (
        f"A1:{letters[-1]}{1 + row_count}"
        if col_count
        else "A1"
    )
    parts: list[str] = [
        f'<worksheet xmlns="{_MAIN_NS}">',
        '<sheetPr><outlinePr summaryBelow="1" summaryRight="1" /><pageSetUpPr fitToPage="1" /></sheetPr>',
        f'<dimension ref="{dim_ref}" />',
        '<sheetViews><sheetView showGridLines="0" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen" />'
        '<selection pane="bottomLeft" activeCell="A1" sqref="A1" />'
        "</sheetView></sheetViews>",
        '<sheetFormatPr baseColWidth="8" defaultRowHeight="15" />',
    ]

    if col_count:
        cols_xml = "".join(
            f'<col width="{w}" customWidth="1" min="{idx}" max="{idx}" />'
            for idx, w in enumerate(col_widths, start=1)
        )
        parts.append(f"<cols>{cols_xml}</cols>")

    if not col_count:
        parts.append("<sheetData />")
    else:
        header_sid = style_ids["header"]
        parts.append("<sheetData>")
        header_cells = "".join(
            _inline_str_cell(f"{letters[idx]}1", header_sid, columns[idx])
            for idx in range(col_count)
        )
        parts.append(f'<row r="1">{header_cells}</row>')
        if row_count:
            for rn, row_cells in zip(row_strs, zip(*col_cells_list)):
                parts.append(f'<row r="{rn}">{"".join(row_cells)}</row>')
        parts.append("</sheetData>")

    parts.append(
        '<pageMargins left="0.75" right="0.75" top="1" bottom="1" header="0.5" footer="0.5" />'
    )
    parts.append('<pageSetup fitToHeight="0" fitToWidth="1" />')

    if table_part_ids:
        tp_xml = "".join(
            f'<tablePart xmlns:r="{_REL_NS}" r:id="{rid}" />'
            for rid in table_part_ids
        )
        parts.append(f'<tableParts count="{len(table_part_ids)}">{tp_xml}</tableParts>')

    parts.append("</worksheet>")
    return "".join(parts).encode("utf-8")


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
    style_ids = _register_data_sheet_styles(workbook)
    summary.sheet_properties.pageSetUpPr.fitToPage = True
    summary.page_setup.fitToWidth = 1
    summary.page_setup.fitToHeight = 0

    prepared_sheets: dict[str, pd.DataFrame] = {}
    for sheet_name, table_df, table_name in sheets:
        ws = workbook.create_sheet(sheet_name)
        write_df = _excel_ready(table_df)
        prepared_sheets[sheet_name] = write_df
        columns = [_sanitize_text(str(col)) for col in write_df.columns]
        for col_idx, column in enumerate(columns, start=1):
            cell = ws.cell(row=1, column=col_idx)
            cell.value = column
            cell.data_type = "s"
        if table_name and columns:
            max_row = max(1 + len(write_df), 2)
            ref = f"A1:{get_column_letter(len(columns))}{max_row}"
            table = Table(displayName=table_name, ref=ref)
            table.tableStyleInfo = TableStyleInfo(
                name=TABLE_STYLE, showRowStripes=True, showColumnStripes=False
            )
            ws.add_table(table)
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    skeleton_buffer = io.BytesIO()
    workbook.save(skeleton_buffer)
    skeleton_buffer.seek(0)

    with zipfile.ZipFile(skeleton_buffer, "r") as src_zip:
        sheet_targets = _resolve_sheet_targets(src_zip)
        target_to_sheet = {
            sheet_targets[sheet_name]: sheet_name
            for sheet_name in prepared_sheets
            if sheet_name in sheet_targets
        }
        with zipfile.ZipFile(
            output_path, "w", compression=zipfile.ZIP_DEFLATED
        ) as out_zip:
            for info in src_zip.infolist():
                raw_entry = src_zip.read(info.filename)
                sheet_name = target_to_sheet.get(info.filename)
                if sheet_name is None:
                    out_zip.writestr(info, raw_entry)
                    continue
                table_part_ids = _extract_table_part_ids(raw_entry)
                sheet_bytes = _build_data_sheet_xml(
                    prepared_sheets[sheet_name],
                    style_ids=style_ids,
                    table_part_ids=table_part_ids,
                )
                out_info = zipfile.ZipInfo(
                    filename=info.filename,
                    date_time=info.date_time,
                )
                out_info.compress_type = zipfile.ZIP_DEFLATED
                out_zip.writestr(out_info, sheet_bytes)

    return output_path
