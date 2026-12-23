"""Nonsecret, per-user output preferences and export-folder preflight."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from .diagnostics import emit, operation
from .security_utils import ensure_private_directory, set_private_file_permissions


@operation('preferences.load')
def load_output_directory(preferences_file: Path) -> Path | None:
    """Ignore missing, damaged, or incompatible preferences without guessing paths."""
    try:
        with preferences_file.open(encoding="utf-8") as file:
            value = json.load(file)
        if not isinstance(value, dict) or set(value) != {"output_directory"}:
            return None
        directory = value["output_directory"]
        if not isinstance(directory, str) or not directory.strip() or "\0" in directory:
            return None
        path = Path(directory)
        return path if path.is_absolute() else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        emit('preferences.load.failed', error=error)
        return None


def save_output_directory(preferences_file: Path, directory: Path) -> None:
    """Atomically replace the preference; no reporting settings or credentials."""
    if not directory.is_absolute():
        raise ValueError("Output directory must be absolute")
    ensure_private_directory(preferences_file.parent)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=preferences_file.parent,
            prefix=".preferences-", suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump({"output_directory": str(directory)}, file, ensure_ascii=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        set_private_file_permissions(temporary)
        os.replace(temporary, preferences_file)
        set_private_file_permissions(preferences_file)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


# Mirror generation.MAX_DASHBOARD_SLUG_LENGTH without importing pandas/plotly.
_MAX_DASHBOARD_SLUG_LENGTH = 50
_PROBE_DAY_FOLDER = "2026-09-30_Wednesday"
_PROBE_FILENAME = (
    "a" * _MAX_DASHBOARD_SLUG_LENGTH + "_2026-09-30_12-00-00-000000_EDT.xlsx"
)


def validate_output_directory(directory: Path) -> Path:
    """Check the operations publication needs, leaving no probe files behind.

    Called only off Tk's thread; filesystem access can block on network drives.
    """
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        raise NotADirectoryError("Choose an existing output folder")
    with tempfile.TemporaryDirectory(prefix=".dashboard-access-", dir=directory) as probe:
        nested = Path(probe) / _PROBE_DAY_FOLDER
        nested.mkdir()
        target = nested / _PROBE_FILENAME
        source = target.with_suffix(".tmp")
        source.write_bytes(b"dashboard folder check\n")
        source.replace(target)
    return directory


def initial_output_directory(remembered: Path | None) -> Path:
    if remembered is not None and remembered.is_dir():
        return remembered
    documents = Path.home() / "Documents"
    return documents if documents.is_dir() else Path.home()
