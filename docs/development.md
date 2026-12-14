# Development and testing

Follow the [README setup](../README.md#setup), then run `python -m pytest -q`.

## Windows test directory

The [Windows build script](../packaging/build_windows.ps1) uses
`build/pytest-temp` to avoid shared temp-folder permission errors and clears it
on each build. To use the same temp directory manually:

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
python -m pytest -q --basetemp=build/pytest-temp
```

## Browser checks

Set `DASHBOARD_PDF_BROWSER` to an installed `chrome` or `msedge` to run PDF,
navigation, interaction, year-selector, and large-preview browser tests. Set
`DASHBOARD_PDF_ARTIFACT_DIR` to save generated HTML, PDF, and screenshot
artifacts.

## Windows executable build

Run from a Windows Python 3.12+ virtual environment with Git on PATH and Edge
installed:

```powershell
.\packaging\build_windows.ps1
```

The script installs dependencies, runs the suite with
`DASHBOARD_PDF_BROWSER=msedge` (stopping before PyInstaller if launch or tests
fail and restoring the caller's browser setting), and builds
`dist/WorkflowTransferDashboard/WorkflowTransferDashboard.exe`.

Distribute the entire folder, including `_internal`, for users to extract to a
local drive. The bundle includes Python, requires Edge at runtime, and excludes
local configuration, records, reports, and history.

## Dependencies and publication

`constraints.txt` pins runtime versions and `packaging/requirements-build.txt`
lists build dependencies. Install `requirements-bootstrap.txt` before upgrading
and recheck advisories when pins change. Follow the
[publication checklist](../SECURITY.md#before-publishing) before pushing.

## Styling

Edit the first `:root` block in
[`workflow_dashboard/styles.css`](../workflow_dashboard/styles.css) for shared
palette, typography, chart sizing, observation column widths, Excel colors, and
native launcher measurements:

```css
--font-ui: Arial;
--primary: #00396e;
--featured-background: var(--primary-soft);
```

[`theme.py`](../workflow_dashboard/theme.py) resolves literal values and
`var(--name)` aliases at Python startup for Plotly, Excel, and Tk. Keep chart
sizes unitless, Excel colors six-digit hex, and margins/native padding as
space-separated integers (margins use top, right, bottom, left order). Check
text contrast after changing surface or accent tokens.

Restart the launcher or CLI and regenerate reports after editing. Windows
builds bundle and fingerprint the stylesheet so exports work offline.

## Synthetic UI previews

```bash
python -m tools.synthetic_preview
python -m tools.synthetic_preview --records 10000 --scenario edge
python -m tools.synthetic_preview --scenario empty
```

Defaults are 5,000 records, `mixed`, seed `42`, and the current UTC minute.
Pass `--seed 123 --as-of 2026-11-12T17:00:00Z` (with a timezone) for repeatable
runs. Each run writes a fictional fixture, isolated SQLite history, HTML,
Excel, and CSV into a new subfolder of `outputs/synthetic-preview` (or
`--output-dir`) without loading local settings.

`mixed` spans three calendar years (most intake in the last 210 days, with
daily snapshots for the latest 30 days and monthly snapshots before that),
`edge` adds missing or invalid timing, long labels, and extra categories, and
`empty` writes a zero-case snapshot. History reuses case closure dates with
approximate interim workflow steps.

Run `python -m pytest -q tests/test_synthetic_preview.py` to test the generator.
With `DASHBOARD_PDF_BROWSER` set, this also checks 10,000-case mixed and edge
previews at desktop and phone widths.
