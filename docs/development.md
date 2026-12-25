# Development and testing

Follow the [README setup](../README.md#setup), then run:

```bash
ruff check .
python -m pytest -q -n auto --maxprocesses=4
```

[`pyproject.toml`](../pyproject.toml) configures pytest (`testpaths = ["tests"]`,
`addopts = "-rs"` so skip reasons are always summarized) and Ruff (pyflakes `F`
rules only).

## Continuous integration

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on every push
and pull request (including Dependabot PRs) with two independent jobs on
Python 3.13:

- **`test` (`ubuntu-latest`)** caches public pip downloads and installs
  `requirements-bootstrap.txt` followed by `requirements-dev.txt`. It verifies
  that Chrome launches with its sandbox enabled, runs the full pytest suite
  with `DASHBOARD_PDF_BROWSER=chrome`, and runs `ruff check .`,
  `python tools/check_publication.py --working-tree`, and `git diff --check`.
- **`windows` (`windows-latest`)** caches public pip downloads, installs
  build/dev dependencies, and runs `packaging/verify_windows_release.ps1` using
  synthetic temporary history only (no real history DBs, secrets, or uploaded
  artifacts).

## Windows test directory

The [Windows build script](../packaging/build_windows.ps1) uses
`build/pytest-temp` to avoid shared temp-folder permission errors and clears it
on each build. To use the same temp directory manually:

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
python -m pytest -q -n auto --maxprocesses=4 --basetemp=build/pytest-temp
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

For release sign-off (bundle asset audit, test-only frozen fixture smoke check,
standalone offline Edge/Chrome verification, and rollback checks), see
[`docs/windows-release-verification.md`](windows-release-verification.md) and
run `.\packaging\verify_windows_release.ps1`.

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

## Dashboard architecture and offline assets

Standalone HTML report generation is split by responsibility while keeping the
public entry point `workflow_dashboard.dashboard_html.render_dashboard(...)`
unchanged:

- `dashboard_views.py`: prepares shared, reconciled presentation data once from
  analytics, the filtered population, and history without HTML or Plotly.
- `charts/`: builds Plotly figures by feature (`common.py`, `workload.py`,
  `submissions.py`, `aging.py`, `risk.py`, `trends.py`) and isolates ordered
  `to_html` embedding and CSP script collection in `embed.py`.
- `dashboard_components.py`, `dashboard_sections.py`, `dashboard_drilldowns.py`,
  `dashboard_observations.py`, `dashboard_data.py`, `dashboard_navigation.py`:
  render reusable HTML widgets, the seven ordered report panels, and accessible
  data disclosures.
- `dashboard_assets.py` and `scripts/*.js`: load explicitly listed UTF-8 vanilla
  JavaScript assets, serialize inert JSON safely, and build the report Content
  Security Policy strictly from registered scripts.
- `dashboard_html.py`: orchestrates preparation, charts, sections, document
  shell, CSP, and the final UTF-8 LF write.

### Enrolling a new script or source file

1. Add any new package-relative JavaScript asset to `SCRIPT_ASSETS` in
   [`workflow_dashboard/dashboard_assets.py`](../workflow_dashboard/dashboard_assets.py)
   in runtime execution order (keep drilldowns and Risk ahead of
   `scripts/navigation.js` so deep-link handlers are bound before initial hash
   activation).
2. Add every new `.py` or `.js` file to `CODE_FILES` in
   [`workflow_dashboard/diagnostics.py`](../workflow_dashboard/diagnostics.py) so
   the code-only build fingerprint tracks it.
3. [`packaging/WorkflowTransferDashboard.spec`](../packaging/WorkflowTransferDashboard.spec)
   parses `SCRIPT_ASSETS` directly via AST without importing the dashboard, so
   enrolled scripts are automatically staged into the PyInstaller bundle.
4. Run `python -m pytest -q tests/test_dashboard_assets.py tests/test_diagnostics.py tests/test_audit_remediation.py`
   and browser tests with `DASHBOARD_PDF_BROWSER=chrome` (or `msedge` on Windows)
   to verify asset loading, CSP hashes, and packaging inventory.

### Template engine decision

Jinja2 remains deferred. After moving data preparation, charts, reusable
components, section renderers, and browser scripts into focused modules, the
remaining HTML assembly is small, explicit, and verified with `html.escape` and
inert JSON encoding without adding a new runtime or PyInstaller dependency.
