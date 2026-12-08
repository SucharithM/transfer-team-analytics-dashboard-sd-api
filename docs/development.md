# Development and testing

Follow the [README setup](../README.md#setup), then run `python -m pytest -q`.

## Windows test directory

The [build script](../packaging/build_windows.ps1) uses `build/pytest-temp` to
avoid shared temp-folder permission errors. Pytest clears it on each build.
To use it manually, run the following commands.

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
python -m pytest -q --basetemp=build/pytest-temp
```

## Browser checks

Set `DASHBOARD_PDF_BROWSER` to an installed `chrome` or `msedge` to run PDF,
navigation, interaction, year-selector, and large-preview tests. Set
`DASHBOARD_PDF_ARTIFACT_DIR` to keep HTML, PDF, and screenshots.

The Windows release build requires Edge and runs the suite with
`DASHBOARD_PDF_BROWSER=msedge`. Launch or test failures stop packaging before
PyInstaller. The script restores the caller’s browser setting.

## Dependencies and publication

`constraints.txt` pins versions. `packaging/requirements-build.txt` lists
build dependencies. Install `requirements-bootstrap.txt` before upgrading and
recheck advisories when pins change.

Follow the [publication checklist](../SECURITY.md#before-publishing) before pushing.

## Styling

[`workflow_dashboard/styles.css`](../workflow_dashboard/styles.css) holds the
shared palette, typography, chart settings, observation column widths, Excel
styles, and native launcher measurements in its first `:root` block. Edit the
existing variables there.

```css
--font-ui: Arial;
--primary: #6d28d9;
--category-1: var(--primary);
--featured-background: linear-gradient(
  125deg,
  var(--primary-soft),
  var(--surface)
);
```

`--page-background`, `--card-background`, `--masthead-background`, and
`--featured-background` accept colors, gradients, and `color-mix()`. Check text
contrast after changing them.

[`theme.py`](../workflow_dashboard/theme.py) resolves literals and `var(--name)`
references for Plotly, Excel, and Tk when Python starts. Use unitless chart
sizes, six-digit Excel hex colors, and space-separated integers for margins
and native padding. Chart margins follow top, right, bottom, left order.
`--native-*` tokens set fonts, sizes, and spacing for native controls.

Restart the launcher or CLI and regenerate after editing. Windows builds bundle
and fingerprint the stylesheet. Exports embed their styles and work offline.

## Synthetic UI previews

```bash
python -m tools.synthetic_preview
python -m tools.synthetic_preview --records 10000 --scenario edge
python -m tools.synthetic_preview --scenario empty
```

Defaults are 5,000 records, `mixed`, seed `42`, and the current UTC minute.
Use `--seed 123 --as-of 2026-11-12T17:00:00Z` for repeatable runs. `--as-of`
requires a timezone.

Each run saves a fixture, isolated SQLite history, HTML, Excel, and CSV in a new
subfolder of `outputs/synthetic-preview` or `--output-dir`. Open the printed HTML
path. The tool uses fictional data without loading local settings.

`mixed` spans three calendar years, with most intake in the last 210 days.
Snapshots are daily for the latest 30 days and monthly before that. `edge` adds
missing or invalid timing, long labels, and categories. `empty` writes a zero
snapshot. History reuses the cases and closure dates with approximate interim
workflow steps.

Run `python -m pytest -q tests/test_synthetic_preview.py` to test the generator.
With `DASHBOARD_PDF_BROWSER` set, this also checks 10,000-case mixed and edge
previews at desktop and phone widths.
