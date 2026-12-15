"""Timezone helpers for storage, calculations, and dashboard display."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pandas as pd

DASHBOARD_TIMEZONE = "America/New_York"

# Complete calendar-date ISO 8601 (supports 7-digit .NET fractional seconds).
_ISO_FULL_DATE_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?)?"
    r"(?P<tz>Z|z|[+-]\d{2}:?\d{2})?$"
)
# Explicit complete calendar dates in common non-ISO notations (slash/named month).
_FULL_CALENDAR_DATE_PATTERNS = (
    re.compile(r"^\d{1,2}/\d{1,2}/\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:\s*[AaPp][Mm])?(?:\s*(?:Z|UTC|EST|EDT|[+-]\d{2}:?\d{2}))?)?$"),
    re.compile(r"^\d{4}/\d{1,2}/\d{1,2}(?:[T\s]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:\s*(?:Z|UTC|EST|EDT|[+-]\d{2}:?\d{2}))?)?$"),
    re.compile(r"^[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?(?:\s*(?:Z|UTC|EST|EDT|[+-]\d{2}:?\d{2}))?)?$"),
    re.compile(r"^\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?(?:\s*(?:Z|UTC|EST|EDT|[+-]\d{2}:?\d{2}))?)?$"),
)
_MIN_DATE_SENTINEL_RE = re.compile(r"^0001-01-01(?:[T ]00:00(?::00(?:\.0+)?)?)?(?:Z|z|[+-]00:?00)?$")


def is_minimum_date_sentinel(value: Any) -> bool:
    """Identify .NET / SQL minimum-date sentinel strings treated as missing."""
    if not isinstance(value, str):
        return False
    return bool(_MIN_DATE_SENTINEL_RE.fullmatch(value.strip()))


def _has_complete_calendar_date(text: str) -> bool:
    if _ISO_FULL_DATE_RE.fullmatch(text):
        return True
    return any(pattern.fullmatch(text) for pattern in _FULL_CALENDAR_DATE_PATTERNS)


def dashboard_timestamp(value: Any) -> pd.Timestamp:
    """Return a timestamp in the dashboard eastern timezone.

    Internal timestamps are UTC. A naive value passed here is therefore treated as
    UTC before it is converted for display.
    """

    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    return timestamp.tz_convert(DASHBOARD_TIMEZONE)


def dashboard_time_series(series: pd.Series) -> pd.Series:
    """Convert an internal timestamp series to timezone-aware eastern time."""

    if isinstance(series.dtype, pd.DatetimeTZDtype):
        return series.dt.tz_convert(DASHBOARD_TIMEZONE)
    timestamps = pd.to_datetime(series, errors="coerce", utc=True, format="mixed")
    return timestamps.dt.tz_convert(DASHBOARD_TIMEZONE)


def _parse_scalar_source_value(value: Any) -> pd.Timestamp:
    """Parse one source timestamp scalar requiring a complete calendar date."""

    if value is None or (not isinstance(value, (str, bytes)) and pd.isna(value)):
        return pd.NaT
    if isinstance(value, bool):
        return pd.NaT
    if isinstance(value, str):
        text = value.strip()
        if not text or not _has_complete_calendar_date(text):
            return pd.NaT
        raw: Any = text
    elif isinstance(value, (pd.Timestamp, dt.datetime, dt.date)):
        raw = value
    else:
        return pd.NaT

    timestamp = pd.to_datetime(raw, errors="coerce")
    if pd.isna(timestamp):
        return pd.NaT
    timestamp = pd.Timestamp(timestamp)
    if timestamp.year <= 1:
        return pd.NaT
    try:
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(
                DASHBOARD_TIMEZONE,
                ambiguous=False,
                nonexistent="shift_forward",
            )
        timestamp = timestamp.tz_convert("UTC")
        # Parsing alone can accept dates the report timezone cannot display.
        timestamp.tz_convert(DASHBOARD_TIMEZONE).date()
        return timestamp
    except (ValueError, OverflowError, NotImplementedError):
        return pd.NaT


def _localize_naive_batch(parsed: pd.Series) -> pd.Series:
    """Vectorized Eastern->UTC localization with safe scalar fallback on edge years."""

    valid = parsed.notna() & parsed.dt.year.gt(1) & parsed.dt.year.lt(9999)
    out = pd.Series(pd.NaT, index=parsed.index, dtype="datetime64[us, UTC]")
    if not valid.any():
        return out
    subset = parsed.loc[valid]
    try:
        localized = subset.dt.tz_localize(
            DASHBOARD_TIMEZONE,
            ambiguous=False,
            nonexistent="shift_forward",
        ).dt.tz_convert("UTC")
        # Verify displayability in Eastern timezone across the batch bounds.
        localized.min().tz_convert(DASHBOARD_TIMEZONE).date()
        localized.max().tz_convert(DASHBOARD_TIMEZONE).date()
        out.loc[valid] = localized.astype("datetime64[us, UTC]")
        return out
    except (ValueError, OverflowError, NotImplementedError):
        for idx, ts in subset.items():
            out.at[idx] = _parse_scalar_source_value(ts)
        return out


def parse_source_time_series(series: pd.Series) -> pd.Series:
    """Parse source timestamps into UTC, assuming unzoned API values are eastern time.

    Rejects partial values lacking a complete calendar date (e.g., time-only or year-only)
    and supports 7-digit .NET ISO-8601 fractional seconds via a vectorized fast path.
    """

    if series.empty:
        return pd.Series(dtype="datetime64[us, UTC]", index=series.index)
    if isinstance(series.dtype, pd.DatetimeTZDtype):
        return series.dt.tz_convert("UTC").astype("datetime64[us, UTC]")

    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[us, UTC]")

    zoned_idx: list[Any] = []
    zoned_vals: list[str] = []
    naive_idx: list[Any] = []
    naive_vals: list[str] = []
    other_idx: list[Any] = []
    other_vals: list[Any] = []

    for idx, value in series.items():
        if value is None or (not isinstance(value, (str, bytes)) and pd.isna(value)):
            continue
        if isinstance(value, str):
            text = value.strip()
            if not text:
                continue
            match = _ISO_FULL_DATE_RE.fullmatch(text)
            if match is not None:
                if int(match.group("year")) <= 1:
                    continue
                if match.group("tz"):
                    zoned_idx.append(idx)
                    zoned_vals.append(text)
                else:
                    naive_idx.append(idx)
                    naive_vals.append(text)
            elif _has_complete_calendar_date(text):
                other_idx.append(idx)
                other_vals.append(text)
            # Non-matching strings (time-only, year-only, garbage) stay NaT.
        elif isinstance(value, (pd.Timestamp, dt.datetime, dt.date)) and not isinstance(value, bool):
            other_idx.append(idx)
            other_vals.append(value)

    if zoned_vals:
        zoned_parsed = pd.to_datetime(
            pd.Series(zoned_vals, index=zoned_idx),
            format="ISO8601",
            utc=True,
            errors="coerce",
        )
        valid_zoned = zoned_parsed.notna() & zoned_parsed.dt.year.gt(1)
        if valid_zoned.any():
            good = zoned_parsed.loc[valid_zoned]
            try:
                good.min().tz_convert(DASHBOARD_TIMEZONE).date()
                good.max().tz_convert(DASHBOARD_TIMEZONE).date()
                result.loc[good.index] = good.astype("datetime64[us, UTC]")
            except (ValueError, OverflowError, NotImplementedError):
                for idx, ts in good.items():
                    result.at[idx] = _parse_scalar_source_value(ts)

    if naive_vals:
        naive_parsed = pd.to_datetime(
            pd.Series(naive_vals, index=naive_idx),
            format="ISO8601",
            errors="coerce",
        )
        localized = _localize_naive_batch(naive_parsed)
        valid_naive = localized.notna()
        if valid_naive.any():
            result.loc[localized.index[valid_naive]] = localized.loc[valid_naive]

    if other_vals:
        for idx, raw in zip(other_idx, other_vals):
            parsed_scalar = _parse_scalar_source_value(raw)
            if pd.notna(parsed_scalar):
                result.at[idx] = parsed_scalar

    return result
