# sd-transfer-team-analytics

Transfer Team dashboard for open cases, backlog, aging, completions, submitter
activity, and case observations.

## Setup

Python 3.13 is tested. Bundled records, staff names, and tenant URLs are synthetic.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-bootstrap.txt
python -m pip install -r requirements-dev.txt
```

For live CLI use, copy [`.env.example`](.env.example) to `.env`. Set
`WORKFLOW_API_URL` to your tenant’s HTTPS endpoints. Use the default browser sign-in and keep credentials
out of `.env`.

`WORKFLOW_FILTER` matches one workflow, ignoring case and outer whitespace.
Generation stops if the filter has no match. Without a filter, nonempty sources
must contain one named workflow. `WORKFLOW_DASHBOARD_TITLE` sets the display title.

## Commands

Try the bundled fixture.

```bash
python -m workflow_dashboard inspect --source fixture
python -m workflow_dashboard run --source fixture
```

For live records, sign in through the separate Edge window.

```bash
python -m workflow_dashboard inspect --source api
python -m workflow_dashboard run --source api
```

`inspect` checks one page and prints field names and counts without exposing
record values or writing files. `run` fetches all pages and requires a validated
total for live data before writing reports or history. Existing bearer-token
integrations can use `--auth env` to load saved credentials.

For larger fictional datasets and multi-year history, see
[synthetic UI previews](docs/development.md#synthetic-ui-previews).

## Desktop sign-in and generation

On Windows with Edge installed, run `python -m workflow_dashboard desktop`.
Select **Generate Dashboard**, choose a folder, complete sign-in and MFA, and
open the eTrieve workflow dashboard if prompted. The picker starts at the last
selected folder. The report opens after generation.

Copy [`desktop_settings.toml.example`](workflow_dashboard/desktop_settings.toml.example)
to an ignored `settings.toml` and set `api_url`. Use the per-user location below
or pass `desktop --settings /path/to/settings.toml`. The desktop app reads its
own TOML settings and rejects credentials and custom headers.

Each run starts a fresh browser session. Sign-in times out after 10 minutes.
API requests default to 30 seconds within a 30-minute fetch budget. Retry a
`401` with a fresh run. A `403` indicates missing permissions. You can cancel
sign-in or fetching. Cancelled and incomplete fetches leave reports and history
intact. Closing during file generation waits for it to finish.

Test sign-in and workplace browser policy before distribution. Use IT-supported
OAuth if policy blocks browser control. For local Chrome testing, append
`--browser-channel chrome` to desktop or API commands.

Exports go into a dated subfolder of the selected folder. User files include
`history/workflow_history.sqlite`, `preferences.json`, and `settings.toml` under
`%LOCALAPPDATA%\WorkflowTransferDashboard` on Windows or
`~/Library/Application Support/WorkflowTransferDashboard` on macOS.

After an error, **Send Error Logs** previews diagnostics and **Copy Logs** copies
them for manual sharing. See [Security](SECURITY.md#diagnostics).

## Outputs

The CLI saves timestamped HTML, Excel, and normalized CSV to
`outputs/YYYY-MM-DD_Weekday/`. History defaults to
`outputs/history/workflow_history.sqlite`. Exports are retained snapshots.
Regenerate them to apply updates. See the
[history compatibility rules](docs/metrics.md#historical-trend-definitions).

**Reports and history can contain student names and institutions.** Keep them
private. See [Security](SECURITY.md).

Use the sidebar or the **Sections** menu on smaller screens to navigate. Switch
views with the horizontal tabs. Use Up/Down in the sidebar, Left/Right on tabs,
and Enter or Space to select. Open **Process guide** from any section. Hover,
focus, or tap for help. Press Escape or tap outside to dismiss help.

**More metrics** reveals four additional overview cards on smaller screens.
Overview counts link to matching risk cases or the full observations table.
**View data** opens accessible chart tables that follow the selected year.
Risk action groups open case lists with Package ID and Item Label.

In Observations, search by Package ID or Item Label and filter by Workflow Step,
Status, Submitter, or Observation reason. **Clear filters** restores the list.
Both identifiers stay visible while scrolling horizontally on desktop. Narrow
screens pin Package ID only.

### Print / PDF

Select **Print / PDF**, then choose your browser’s PDF printer. Chrome and Edge
work offline. The default is US Letter landscape with 10 mm margins. Disable
browser headers and footers to omit the local file URL.

Print includes all sections, eight overview metrics, all observations, and any
open drilldown. Charts use the selected years. Observation filters and chart
data tables apply only on screen. Saving or cancelling preserves selections.

### Styling

Edit [`workflow_dashboard/styles.css`](workflow_dashboard/styles.css) and
regenerate exports. See the [styling guidance](docs/development.md#styling).

## Metric definitions

See the [metric reference](docs/metrics.md) for formulas, thresholds, and history.

## Windows executable build

Run from a Windows Python 3.12+ virtual environment with Git on PATH.

```powershell
.\packaging\build_windows.ps1
```

The script installs dependencies, tests, and builds
`dist/WorkflowTransferDashboard/WorkflowTransferDashboard.exe`. Distribute the
entire folder, including `_internal`, for users to extract to a local drive.
The build bundles Python and requires Edge. It excludes local configuration,
records, reports, and history.

See [Development](docs/development.md) for tests and dependency maintenance.

## Publication

Publish only source or the packaged build. Follow the
[publication checklist](SECURITY.md#before-publishing).
