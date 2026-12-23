"""Shared, credential-free dashboard generation and atomic publication."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from .analytics import build_analytics
from .api_client import PaginationIntegrityError
from .config import DashboardConfig
from .dashboard_html import render_dashboard
from .diagnostics import capture, emit, operation
from .excel_export import export_workbook
from .history import (
    build_metric_definition,
    load_history,
    prepare_snapshot,
    store_prepared_snapshot,
)
from .normalization import (
    normalize_records,
    select_workflow_population,
)
from .security_utils import ensure_private_directory, set_private_file_permissions
from .time_utils import dashboard_timestamp

_LOCK_FILENAME = ".workflow-publish.lock"
_PENDING_FILENAME = ".workflow-run-pending.json"
_STALE_LOCK_SECONDS = 3600
MAX_DASHBOARD_SLUG_LENGTH = 50


def _format_csv_utc_timestamp(series: pd.Series) -> pd.Series:
    """Format UTC timestamps as ISO-8601, preserving non-zero fractional seconds."""

    formatted = series.dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    formatted = formatted.str.replace(r"\.0+Z$", "Z", regex=True)
    formatted = formatted.str.replace(r"(\.\d*?[1-9])0+Z$", r"\1Z", regex=True)
    return formatted.fillna("")


def _csv_ready(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for column in ("submitted_at", "last_activity_at"):
        if column in out.columns and isinstance(out[column].dtype, pd.DatetimeTZDtype):
            out[column] = _format_csv_utc_timestamp(out[column].dt.tz_convert("UTC"))
        elif column in out.columns and pd.api.types.is_datetime64_any_dtype(out[column]):
            out[column] = _format_csv_utc_timestamp(out[column])
    for column in out.columns:
        out[column] = out[column].map(_csv_safe_value)
    return out


def _csv_safe_value(value):
    """Keep source text from being evaluated when a CSV is opened in a spreadsheet."""
    if isinstance(value, str):
        normalized = value.lstrip(" \t\r\n\ufeff")
        if normalized.startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
            return "'" + value
    return value


def _run_output_paths(
    output_dir: Path, generated_at: pd.Timestamp, dashboard_title: str
) -> tuple[Path, Path, Path]:
    """Build collision-resistant, dated output paths for one run."""

    local = dashboard_timestamp(generated_at)
    run_dir = output_dir / local.strftime("%Y-%m-%d_%A")
    timestamp = local.strftime("%Y-%m-%d_%H-%M-%S-%f_%Z")
    raw_slug = re.sub(
        r"[^a-z0-9]+", "_", dashboard_title.casefold()
    ).strip("_")
    dashboard_slug = (
        raw_slug[:MAX_DASHBOARD_SLUG_LENGTH].rstrip("_") or "workflow_dashboard"
    )
    return (
        run_dir / f"normalized_records_{timestamp}.csv",
        run_dir / f"{dashboard_slug}_{timestamp}.html",
        run_dir / f"{dashboard_slug}_{timestamp}.xlsx",
    )


def _raw_export_path(csv_path: Path) -> Path:
    """Derive the restricted raw-records JSONL filename alongside the CSV timestamp."""

    suffix = csv_path.name.removeprefix("normalized_records_").removesuffix(".csv")
    return csv_path.parent / f"raw_records_{suffix}.jsonl"


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # Avoid Win32 handle probing complexity; rely on lock age on Windows.
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_is_stale(lock_path: Path) -> bool:
    try:
        info = json.loads(lock_path.read_text(encoding="utf-8"))
        pid = info.get("pid")
        created = float(info.get("created", 0))
    except (OSError, ValueError, TypeError):
        try:
            return (time.time() - lock_path.stat().st_mtime) > _STALE_LOCK_SECONDS
        except OSError:
            return False
    if isinstance(pid, int) and os.name != "nt" and not _pid_is_alive(pid):
        return True
    return (time.time() - created) > _STALE_LOCK_SECONDS


def _acquire_publish_lock(output_parent: Path) -> Path:
    """Serialize publication in output_parent via an exclusive transient lockfile."""

    lock_path = output_parent / _LOCK_FILENAME
    for attempt in range(2):
        try:
            fd = os.open(
                lock_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            try:
                payload = json.dumps(
                    {"pid": os.getpid(), "created": time.time()}
                ).encode("utf-8")
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
            set_private_file_permissions(lock_path)
            return lock_path
        except FileExistsError:
            if attempt == 0 and _lock_is_stale(lock_path):
                try:
                    lock_path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            raise BlockingIOError(
                f"Another dashboard export is already writing to {output_parent}"
            ) from None
    raise BlockingIOError(f"Could not acquire publish lock in {output_parent}")


def _recover_interrupted_runs(output_parent: Path) -> None:
    """Clean up stale staging dirs and partial artifacts from abruptly killed runs."""

    pending_path = output_parent / _PENDING_FILENAME
    if pending_path.is_file() and not pending_path.is_symlink():
        try:
            manifest = json.loads(pending_path.read_text(encoding="utf-8"))
            files = manifest.get("files", []) if isinstance(manifest, dict) else []
            for entry in files:
                if not isinstance(entry, str) or "/" in entry or "\\" in entry or entry in (".", ".."):
                    continue
                candidate = output_parent / entry
                if candidate.is_file() and not candidate.is_symlink():
                    candidate.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
        try:
            pending_path.unlink(missing_ok=True)
        except OSError:
            pass

    for child in output_parent.iterdir():
        if child.name.startswith(".workflow-run-") and child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)


def _write_pending_manifest(output_parent: Path, final_paths: Iterable[Path]) -> Path:
    manifest_path = output_parent / _PENDING_FILENAME
    payload = json.dumps(
        {"pid": os.getpid(), "files": [path.name for path in final_paths]}
    ).encode("utf-8")
    fd = os.open(manifest_path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    set_private_file_permissions(manifest_path)
    return manifest_path


def _cleanup_run_files(paths: Iterable[Path]) -> list[OSError]:
    """Best-effort cleanup for files created by the current run only."""

    errors: list[OSError] = []
    emit("export.rollback.start")
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            emit("export.rollback.failed", error=exc)
            errors.append(exc)
    if not errors:
        emit("export.rollback.done")
    return errors


def _publish_artifacts(
    staged_artifacts: list[tuple[Path, Path]],
) -> tuple[Path, ...]:
    """Atomically move a complete staged artifact set to final file paths."""

    existing = [final for _, final in staged_artifacts if final.exists()]
    if existing:
        raise FileExistsError(f"Refusing to overwrite output artifact: {existing[0]}")

    for staged, _ in staged_artifacts:
        set_private_file_permissions(staged)

    published: list[Path] = []
    try:
        for staged, final in staged_artifacts:
            os.replace(staged, final)
            published.append(final)
    except Exception as exc:
        for cleanup_error in _cleanup_run_files(reversed(published)):
            exc.add_note(
                f"Could not remove partially published artifact: {cleanup_error}"
            )
        raise
    return tuple(published)


def _validate_staged_artifacts(paths: Iterable[Path]) -> None:
    """Reject a writer that returns without producing a usable artifact."""

    for path in paths:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(
                f"Artifact writer did not produce a non-empty file: {path}"
            )


def _write_raw_jsonl(records: list[dict], output_path: Path) -> None:
    with output_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(
                json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)
                + "\n"
            )
        if not records:
            handle.write("\n")
    set_private_file_permissions(output_path)


def generate_dashboard(
    config: DashboardConfig,
    records,
    fetch_meta,
    *,
    source="api",
    generated_at=None,
    diagnostics=None,
    include_raw_export: bool = False,
):
    with capture(diagnostics), operation("generation.complete"):
        return _generate_dashboard(
            config,
            records,
            fetch_meta,
            source=source,
            generated_at=generated_at,
            include_raw_export=include_raw_export,
        )


def _generate_dashboard(
    config, records, fetch_meta, *, source, generated_at, include_raw_export
):
    """Generate files only from an already-completed fetch, with no authentication."""
    if config.api_token is not None or any(
        k.casefold() in ("authorization", "cookie") for k in config.headers
    ):
        raise ValueError("Dashboard generation requires credential-free configuration")
    if source == "api" and fetch_meta.get("pagination_validated") is not True:
        raise PaginationIntegrityError(
            "The API did not confirm a complete result. No dashboard files were created."
        )
    generated_at = (
        generated_at if generated_at is not None else pd.Timestamp.now(tz="UTC")
    )
    with operation("generation.normalize"):
        normalized_records = normalize_records(
            records, config, generated_at=generated_at
        )
    with operation("generation.workflow"):
        df = select_workflow_population(normalized_records, config)

    session_scope = fetch_meta.get("session_scope") if isinstance(fetch_meta, dict) else None
    metric_definition = build_metric_definition(
        config,
        df,
        source=source,
        session_scope=session_scope,
    )
    with operation("generation.analytics"):
        analytics = build_analytics(
            df, config=config, generated_at=generated_at, source=source
        )
    with operation("history.prepare"):
        prepared_snapshot = prepare_snapshot(
            analytics,
            metric_definition,
            source=source,
            pagination_validated=bool(fetch_meta["pagination_validated"]),
        )

    csv_path, html_path, xlsx_path = _run_output_paths(
        config.output_dir, generated_at, config.dashboard_title
    )
    raw_path = _raw_export_path(csv_path) if include_raw_export else None
    output_parent = html_path.parent
    with operation("folder.access"):
        ensure_private_directory(output_parent)

    with operation("history.load"):
        history, owner_history, monthly_completion_history = load_history(
            config.history_db_path,
            source=source,
            definition_hash=metric_definition.definition_hash,
        )
    (
        current_history,
        current_owner_history,
        current_monthly_completion_history,
    ) = prepared_snapshot.history_frames()
    if source != "api" or prepared_snapshot.pagination_validated:
        history = pd.concat([history, current_history], ignore_index=True)
        owner_history = pd.concat(
            [owner_history, current_owner_history], ignore_index=True
        )
        monthly_completion_history = pd.concat(
            [
                monthly_completion_history,
                current_monthly_completion_history,
            ],
            ignore_index=True,
        )

    lock_path: Path | None = None
    pending_manifest: Path | None = None
    published: tuple[Path, ...] = ()
    try:
        lock_path = _acquire_publish_lock(output_parent)
        _recover_interrupted_runs(output_parent)

        with tempfile.TemporaryDirectory(
            prefix=".workflow-run-", dir=output_parent
        ) as staging_dir:
            staging_root = Path(staging_dir)
            staged_csv = staging_root / csv_path.name
            staged_html = staging_root / html_path.name
            staged_xlsx = staging_root / xlsx_path.name
            staged_pairs: list[tuple[Path, Path]] = [
                (staged_csv, csv_path),
                (staged_html, html_path),
                (staged_xlsx, xlsx_path),
            ]

            with operation("export.csv"):
                _csv_ready(df).to_csv(staged_csv, index=False)
                set_private_file_permissions(staged_csv)
            with operation("export.html"):
                render_dashboard(
                    df=df,
                    analytics=analytics,
                    history=history,
                    owner_history=owner_history,
                    output_path=staged_html,
                )
                set_private_file_permissions(staged_html)
            with operation("export.xlsx"):
                export_workbook(
                    df=df,
                    analytics=analytics,
                    history=history,
                    owner_history=owner_history,
                    monthly_completion_history=monthly_completion_history,
                    output_path=staged_xlsx,
                )
                set_private_file_permissions(staged_xlsx)

            if raw_path is not None:
                staged_raw = staging_root / raw_path.name
                selected_ids = set(df["record_id"].astype(str).str.casefold())
                selected_raw = [
                    rec
                    for rec, norm_id in zip(
                        records, normalized_records["record_id"].astype(str).str.casefold()
                    )
                    if norm_id in selected_ids
                ]
                _write_raw_jsonl(selected_raw, staged_raw)
                staged_pairs.append((staged_raw, raw_path))

            with operation("export.validate"):
                _validate_staged_artifacts([staged for staged, _ in staged_pairs])
            pending_manifest = _write_pending_manifest(
                output_parent, [final for _, final in staged_pairs]
            )
            with operation("export.publish"):
                published = _publish_artifacts(staged_pairs)

        with operation("history.save"):
            store_prepared_snapshot(config.history_db_path, prepared_snapshot)

        if pending_manifest is not None:
            pending_manifest.unlink(missing_ok=True)
            pending_manifest = None
    except Exception as exc:
        for cleanup_error in _cleanup_run_files(reversed(published)):
            exc.add_note(f"Could not remove published artifact: {cleanup_error}")
        if pending_manifest is not None:
            try:
                pending_manifest.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        if lock_path is not None:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass

    outputs = {
        "html": str(html_path),
        "excel": str(xlsx_path),
        "csv": str(csv_path),
        "history_db": str(config.history_db_path),
    }
    if raw_path is not None:
        outputs["raw_records"] = str(raw_path)

    return {
        "run_id": prepared_snapshot.run_id,
        "definition_hash": metric_definition.definition_hash,
        "metric_definition_version": (
            metric_definition.metric_definition_version
        ),
        "app_version": prepared_snapshot.app_version,
        "source": source,
        "fetch": fetch_meta,
        "records": len(df),
        "outputs": outputs,
    }
