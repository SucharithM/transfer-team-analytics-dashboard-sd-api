# sd-transfer-team-analytics

Transfer Credit Team analytics dashboard for open cases, backlog, aging,
completions, submitter activity, and case observations.

## Setup

Tested on Python 3.13. Bundled records, staff names, and tenant URLs are
synthetic.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-bootstrap.txt
python -m pip install -r requirements-dev.txt
```

For live CLI runs, copy [`.env.example`](.env.example) to `.env` and set
`WORKFLOW_API_URL` to your tenant's HTTPS endpoints. Use the default browser
sign-in and keep credentials out of `.env`.

`WORKFLOW_FILTER` matches one workflow, ignoring case and outer whitespace, and
stops generation if nothing matches. Without a filter, a nonempty source must
contain one named workflow.

### Report labels

Edit the four defaults in [config.py](workflow_dashboard/config.py) for all
reports, or override individual labels in the CLI or desktop settings.

| Default | CLI (`.env` or environment) | Desktop (`settings.toml`) |
| --- | --- | --- |
| UMass Lowell | `WORKFLOW_UNIVERSITY_NAME` | `university_name` |
| Office of the Registrar | `WORKFLOW_OFFICE_NAME` | `office_name` |
| Transfer Credit Team | `WORKFLOW_TEAM_NAME` | `team_name` |
| Transfer Credit Evaluation Executive Dashboard | `WORKFLOW_DASHBOARD_TITLE` | `dashboard_title` |

Restart the launcher and regenerate reports to apply changes. The title also
appears in the desktop launcher, browser tab and workbook and determines the
HTML and Excel filenames. Changing labels preserves staff grouping and history.

## Commands

Run against the bundled fixture:

```bash
python -m workflow_dashboard inspect --source fixture
python -m workflow_dashboard run --source fixture
```

Run against live records through a separate Edge sign-in window:

```bash
python -m workflow_dashboard inspect --source api
python -m workflow_dashboard run --source api
```

`inspect` reads one page and prints field names and counts without showing
record values or writing files. `run` fetches all pages and requires a
validated total for live data before writing reports or history. Existing
bearer-token setups can pass `--auth env` to load saved credentials.

For larger fictional datasets and multi-year history, see
[synthetic UI previews](docs/development.md#synthetic-ui-previews).

## Desktop sign-in and generation

On Windows with Edge installed, run `python -m workflow_dashboard desktop`.
Click Generate Dashboard, pick a folder (the picker remembers your last choice),
complete sign-in and MFA, and open the Etrieve workflow dashboard if prompted.
The report opens automatically once generation finishes.

Copy [`desktop_settings.toml.example`](workflow_dashboard/desktop_settings.toml.example)
to an ignored `settings.toml` and set `api_url`, either in the per-user folder
below or by passing `desktop --settings /path/to/settings.toml`. The desktop
app reads only its own TOML settings and rejects credentials and custom headers.

Each run opens a fresh, sandboxed browser session (`chromium_sandbox=True`) with
a 10-minute sign-in timeout, a 30-second default API request timeout, and a
15-minute fetch budget (with configurable page, record, and response-size limits).
Retry a `401` with a new run; a `403` means missing permissions. Cancelling sign-in
or fetching leaves existing reports and history untouched, and closing during file
generation waits for writes to finish.

Verify sign-in under workplace browser policy before distribution, and use
IT-supported OAuth if policy blocks browser control. Append
`--browser-channel chrome` to desktop or API commands for local Chrome testing.

Exports go into a dated subfolder of the chosen folder. Per-user files
(`history/workflow_history.sqlite`, `preferences.json`, and `settings.toml`)
live under `%LOCALAPPDATA%\WorkflowTransferDashboard` on Windows or
`~/Library/Application Support/WorkflowTransferDashboard` on macOS.

After an error, Send Error Logs previews diagnostics and Copy Logs copies them
for manual sharing. See [Security](SECURITY.md#diagnostics).

## Outputs

The CLI writes timestamped HTML, Excel, and allowlisted normalized CSV files to
`outputs/YYYY-MM-DD_Weekday/`, with SQLite history at
`outputs/history/workflow_history.sqlite`. Routine exports omit raw API payloads;
pass `--include-raw-export` on the CLI to write a separate restricted
`raw_records_*.jsonl` file when raw auditing is needed. Exports are standalone
snapshots; regenerate them after code or style changes. See
[historical trend definitions](docs/metrics.md#historical-trend-definitions) for
history compatibility rules.

Reports and history can contain student names and institutions. Keep them
private and follow [Security](SECURITY.md).

Observations supports one-click reason triage filtering, search by Package ID
or item label, dropdown filters (workflow step, status, submitter), and
client-side column sorting.

### Print / PDF

Choose Print / PDF and pick your browser's PDF printer (Chrome and Edge work
offline). The print layout defaults to US Letter landscape with 10 mm margins;
turn off browser headers and footers to hide the local file URL.

Printing outputs all sections, all eight overview metrics, every observation
row regardless of active screen filters, and any open drilldown, using the
selected trend years. Saving or cancelling keeps your screen selections intact.

## Documentation

- [Metric reference](docs/metrics.md): formulas, thresholds, completeness, and
  history compatibility.
- [Development and testing](docs/development.md): test commands, browser
  checks, styling tokens, synthetic previews, and Windows executable packaging.
- [Security](SECURITY.md): credential handling, HTML CSP, diagnostics
  boundaries, and the [publication checklist](SECURITY.md#before-publishing).
