# Refactoring the offline transfer credit dashboard

**Status** — The source changes and local review are complete. Release sign-off remains open. The next steps are to qualify the exact candidate, verify the Windows distribution and test rollback. See the [remaining checks](todo.md#release-follow-up).

## Changes since Phase T

The previous Phase T results cover `6b54985`. Three commits extend that baseline. `cfbde76` covers chart recovery and print consistency, `add6607` stabilizes submitter history, and `cc6933a` makes report labels configurable.

| Change | Implemented behavior |
|---|---|
| Chart startup and recovery | Python validates the complete figure mapping before selecting keys and embeds the expected plot IDs. Navigation and printing check all 14 targets. Early interactions wait for initialization. A timed-out update retires its plot so a late completion cannot overwrite a retry. |
| Offline assets | `scripts/chart-runtime.js` is the eleventh application script. It shares readiness checks, timeouts and plot replacement across navigation, period selection, category controls and printing. The asset registry, diagnostics fingerprint and packaging spec include it. The report still embeds one Plotly library. |
| Print consistency | Print preparation waits for chart and legend changes and layout repairs. It checks selected periods, summaries, traces, legends and accessible rows before opening the dialog. A mismatch or timeout stops the export and restores controls. |
| Submitter history | [Metric definition v15](../docs/metrics.md#metric-definition-v15-upgrade-and-rollback-behavior) gives literal names that resemble the missing-name label stable identities across runs. The first v15 run starts a separate series. Earlier snapshots and the SQLite schema stay intact. |
| Report labels | [Four settings](../README.md#report-labels) control the university, office, team and dashboard title. Code defaults live in `workflow_dashboard/config.py`. The CLI accepts environment or `.env` overrides and the desktop app reads `settings.toml`. Existing settings files still work. |

Use the configured names in the masthead, fallback and print headers, process guide and report description. The team label now reads “Transfer Credit Team” consistently by default. The dashboard title also drives the launcher, browser tab, workbook heading and HTML and Excel filenames. Escape labels as text and wrap long names. These settings leave staff membership, metrics, history identity and diagnostic output unchanged. Regenerate snapshots after changing labels.

### Local verification

The reviewed application source is committed through `cc6933a` (code fingerprint `d813dc1f75926eb184a69bda0a2be45f41d199902d09b41d5791f11f65591f1b`, schema `1`). Initial macOS 27.3 review used Python 3.13.2 and Chrome 159.0.8154.112 (803 Chrome passes, 31-test wording/spacing rerun, 125 focused tests).

A clean candidate qualification run on macOS 27.3 (`arm64`), Python 3.13.2, and Google Chrome `159.0.8154.113` caught and fixed a `matchMedia('(max-width: 900px)')` test-helper race in `_open_navigation()` (`tests/test_dashboard_pdf.py`, matching `_select_tab()`), added Windows bundle-audit and v15 history-isolation helpers (`tools/verify_windows_bundle.py`, `packaging/verify_windows_release.ps1`, `docs/windows-release-verification.md`, `tests/test_windows_verification.py`), and passed **806 tests with 0 failures and 0 skips** (7m49s). Application code under `workflow_dashboard/` and its code fingerprint remained unchanged. The publication scan (`124` publication files, `888` Git objects), Git whitespace checks, and offline standalone Chrome smoke checks (default and custom labels plus v13/v15 history series isolation) all passed.

| Check | Result |
|---|---|
| Report data | All 84 sets of chart arguments and the existing JSON payloads matched Phase K across six synthetic reports. The five-case and all-missing comparisons used reconstructed inputs aligned to the reference dates. |
| Labels and layout | The custom report fit at 390, 720, 899, 900, 901, 1024, 1440 and 2560 px. Tests cover escaping, long names, configuration overrides and unchanged metric identity. |
| PDFs | Sample, empty, stress and multi-year reports retained 16, 16, 46 and 16 pages with Risk drilldowns closed. Only title and guide pages differed. With Risk details open, sample and stress retained 17 and 55 pages. The automated checks simulated print callbacks. |
| Volume and persistence | Three runs each of mixed and edge used 10,000 cases, seed 42 and the original timestamp. All six CSVs matched Phase K byte for byte. Each database held 64 v15 snapshots. One workbook and database per scenario matched the reference metrics, monthly totals and owner counts. Workbook differences were confined to run IDs, definition hashes and versions. |

| Scenario | HTML bytes | Shared case JSON bytes | Median generation | Median chart readiness |
|---|---:|---:|---:|---:|
| Mixed | 9,738,016 | 747,165 | 15.30 s | 0.84 s |
| Edge | 21,876,754 | 2,028,304 | 21.87 s | 1.41 s |

Generation overlapped the test suite. Treat timings as indicative. A separate before-and-after run showed that the label changes added 40 bytes to each HTML report. Both shared case payloads retained their Phase K sizes.

### Remaining release work

1. **Done locally (macOS):** Candidate qualification passed 806/806 Chrome tests (0 skips) with code fingerprint `d813dc1f75926eb184a69bda0a2be45f41d199902d09b41d5791f11f65591f1b`. Real browser print-dialog cancellation, restored selections/controls, and a second print were verified manually in Google Chrome `159.0.8154.113` on macOS 27.3.
2. Complete the Phase D pilot and tasks 58–60 on Windows using [`packaging/verify_windows_release.ps1`](../packaging/verify_windows_release.ps1) and [`docs/windows-release-verification.md`](../docs/windows-release-verification.md). Verify all eleven packaged scripts, settings, stylesheet and fingerprint, then exercise the launcher, frozen fixture generation, offline Edge and Chrome, printing and recovery.
3. Confirm the previous verified Windows distribution's build identity on Windows (`main` at `75e8cc7` is recorded as the interim prior source reference; local `dist/` holds only October patch zips) and test rollback on a copy of history. Attach evidence to the review before closing task 32 and the final checkpoint. Keep release authorization separate.

The original A–K plan and [stabilization plan](#stabilization-after-phase-k) below explain the implementation sequence. The [checklist](todo.md) tracks completion.

## Recommendation

Keep the generator in Python and write the browser interactions in standalone vanilla JavaScript source files. Generate the same portable HTML snapshot that users open today. A recipient should be able to move that one file to a different computer, disconnect from the network, open it in Edge or Chrome and use every feature.

The first milestone is a corrected version of today's dashboard with regression tests. The second is a smaller, better organized implementation that produces the same results as that corrected version. Keep those milestones separate so that any change in what a user sees has an identifiable cause.

## What stays the same

| Area | Contract to preserve |
|---|---|
| Entry point | Keep `render_dashboard(*, df, analytics, history, owner_history, output_path) -> Path` at its current import path. Preserve the output location, UTF-8 encoding, LF line endings and returned path. Retain the unused `owner_history` keyword for existing callers. |
| Delivery | One offline HTML file, one bundled Plotly runtime, inline CSS, embedded report data and application scripts. No server, external fonts, CDN, runtime fetches, Node installation or browser storage dependency. Previously exported snapshots remain untouched. |
| Design | Keep the current masthead, sidebar, cards, spacing, fonts, colors, chart geometry, label wrapping, transitions and breakpoints. Keep `styles.css` and `theme.py` as the style sources. No redesign or dependency upgrade during migration. |
| Structure | Seven main sections in their current order, two Workload subtabs, two Trends subtabs, eight overview metrics, 14 Plotly charts on the sample report, the native status visual and the six-step guide. Preserve visible IDs, fragment URLs, CSS selectors, accessible names and focus targets. |
| Data | Keep case eligibility, End-step completion, estimated dates, strict backlog boundary, inclusive idle and aged boundaries, coverage rules, exclusions, rounding and Eastern time handling. Preserve the Excel sheets, CSV columns and history schema. Version changes to grouping separately, as documented for v15. |
| Desktop | Leave API access, sign-in, cancellation, diagnostics privacy, launch behavior, staged generation, permissions, recovery and publication in their existing owners. The rendering layer receives credential-free inputs. |

## Three intentional corrections

These three corrections define reference B. Later changes to chart recovery, submitter identity and report labels are recorded [above](#changes-since-phase-t).

1. **Make “Review all observations” show every observation.** Give this specific Overview action an explicit marker. Reuse the Observations clear routine to reset search, reason and three dropdowns, update counts and button states, then let normal navigation focus the table. Preserve sort order. Do this only on activation of that action, including keyboard activation. An ordinary tab switch, the separate KPI “View list” link, a history event or printing should retain the current behavior. The two links share a destination, so the URL alone cannot identify the intent.
2. **Make submitter filters agree with staff charts.** Reuse the same display name and grouping key derived from the full eligible population. Apply them to Observations dropdown options, row filter attributes and sorting, as well as the staff drilldown. Preserve original values in source records and audit exports. A spelling that occurs only on a completed case must not change which open rows are found. Preserve the current handling of missing names.
3. **Distinguish people from unattributed cases.** Keep “Missing Name Data” as a visible, selectable group and place it last in staff views, including the open-workload chart and its data alternative. Include its cases in totals, shares and applicable dated activity. Exclude it from both the submitter count and active submitter count. Count only named submitters with activity in the selected period for the latter. Prefer “named submitters” in counts when missing names are present. Check singular, plural and zero. These are display corrections, with no changes to stored counts.

**Acceptance example** — Five open observations with valid dates in one period, two spellings of Alex Smith and three blank names. Expect five submissions, one known active submitter, one Alex option matching two cases, and an unattributed group of three below Alex. Filtering to Alex, returning to Overview and using “Review all observations” must show five of five. Repeat with only blank names and expect zero named submitters with all cases still available.

## Target responsibilities

| Owner | Purpose |
|---|---|
| `analytics.py` | Own cohort membership, evaluation parsing, submitter identity, valid timing, metrics and coverage. Expose narrowly scoped helpers where the renderer currently imports private analytics functions. |
| `dashboard_views.py` | Prepare report-specific data once from analytics, the filtered population and history. Provide ordered staff summaries, period tables, latest daily snapshots and case rows. Use small named structures for data that has multiple consumers. Keep this layer free of HTML and Plotly. |
| `dashboard_data.py` | Render accessible “View data” tables from the same prepared rows used by charts. Preserve the existing data disclosure markup and filter mapping. |
| `charts/` | Keep Plotly figure construction in Python. Split shared layout and colors, workload, submissions, aging, risk and trends by feature. A common output function handles Plotly embedding, IDs, mode bar configuration, readiness and one-time library inclusion. |
| `dashboard_components.py`, `dashboard_sections.py` | Build reusable HTML elements and compose the seven panels. Keep feature-specific markup with its owner, including `dashboard_observations.py` and the proposed `dashboard_drilldowns.py`. Use `dashboard_content.py` for reusable text, labels and help. |
| `scripts/*.js` | Own event listeners, DOM updates, navigation, drilldowns, filtering, sorting, chart updates, tooltips, responsive controls and printing. Browser code may select and order supplied rows. Python supplies business classifications and formatted values. |
| `dashboard_assets.py` | Load explicitly named local assets, serialize inert data safely, assemble trusted scripts in order and build the Content Security Policy (CSP) from the same sources. |
| `dashboard_html.py` | Coordinate data preparation, charts, sections, document shell, policy and final write. Leave staging, publication and history transactions in `generation.py`. |

These are proposed internal boundaries. Add a module when its first real consumer moves. Keep imports flowing toward data and shared components. No feature module should import the top-level renderer. A short renderer is useful only if duplicated decisions disappear.

## Decisions that protect behavior

### Prepare data once

* Build the presentation inputs from the same filtered population as the analytics bundle. Join related subsets using their existing row identities before sorting. Test a filtered, nonconsecutive index. Avoid aligning independently sorted frames by position. Never add presentation columns to the frames that Excel, CSV or history will consume.
* Select the latest snapshot per Eastern day once, preserving run-time, run-ID and source-order tie breaks. Share it with both history plots and their tables. Compute seven complete days once for the overview, trend plot and count. Calculate rolling averages before year slicing. Reuse submission counts and period groupings for chart, summary, dropdown and “View data”. Preserve zero-filled chart cells and the current nonzero-only activity table.
* Reuse the overall counts and coverage-aware medians already computed by analytics for the evaluation footer. Never average group medians. Keep all existing coverage, missing-value and nondefault threshold behavior. Pass presentation context explicitly when moving the observation table. Isolate remaining DataFrame metadata reads at the preparation boundary and test them before removing fallbacks.

### Share the right drilldown data

Use a single embedded JSON array of open cases for Evaluation Types and Submission Activity. Each row contains only the existing union of fields.

| Fields | Purpose |
|---|---|
| `record_id`, `item_label`, `step_name`, `last_activity_at` | Display labels and tie breaks. Preserve the current localized activity text. |
| `age_days`, `idle_days`, `age_label`, `idle_label` | Sort with unrounded numbers or null. Display Python's half-up labels with the existing unit and missing-value conventions. |
| `evaluation_type`, `owner`, `is_backlog` | Select a group and filter to backlog. Use existing evaluation rules, canonical submitter and membership in the analytics backlog. |

Place this data outside the Risk panel, before its consumers. Parse it once. Give each panel independent selection, filter and focus state. Share the six-column table markup, age-first sorting, backlog filtering, row rendering and summary text. Let the evaluation table own header sorting and type selection. Let the staff card own its bar clicks, dropdown and all-completed message.

Keep Risk's separate, limited dataset and idle-first sort. Its eligibility, missing-timing exclusions, bucket shares and Plotly point selection differ. Preserve the rule that submitter details stay out of Risk markup and hover data. The observation table remains pre-rendered so offline reading and full printing still work when browser enhancements fail.

### Keep script loading and trust explicit

1. Create one ordered list of trusted application scripts and an explicit way to collect Plotly-generated script fragments at the point of conversion. Emit each once. Keep inline chart initialization attached to the correct plot. Preserve the positions of card handlers until tests cover changing them. Include the Plotly library exactly once, before any plot uses it, including empty reports.
2. Generate CSP hashes from the exact approved script bodies used for output with browser line-ending normalization. Deduplicate hashes in deterministic order. Keep the existing policy directives and test contract, including the current handling of inert JSON blocks. Never discover trusted scripts by scanning the assembled document or arbitrary table and card markup. The existing test that inserts an unregistered script while rendering a table must still block it.
3. Load only explicitly listed UTF-8 assets relative to the package. Embed them as ordinary inline scripts without runtime imports. Keep report-specific messages, thresholds and labels in escaped HTML or inert JSON. Retain script-safe JSON escaping, HTML attribute escaping, text-only DOM insertion and tests for quotes, Unicode, ampersands and closing tags. Treat a missing required asset as a generation failure before publication.
4. Preserve the current order of tooltip, navigation, category, trend, data-disclosure, responsive, observation and print behavior. Bind drilldowns before navigation handles initial deep links. Preserve `data-pdf-ready`, `dashboard-chart-ready`, `dashboard-chart-data-change`, `dashboard-select-action-group`, `dashboard-panel-change` and `dashboard-prepare-print`, including the list of pending promises. Check both early and delayed chart completion.
5. Register new files in the code-only fingerprint and Windows bundle as they land. Keep hidden settings, reports, credentials and private data out of those lists. Test nested source paths in diagnostics. The current diagnostics test writes into a flat temporary package and needs parent directories for `scripts/` and `charts/`.

## Work sequence

| Stage | Checklist | Result before moving on |
|---|---|---|
| A · Capture | 01–02 | A reproducible snapshot of the current working version and its behavior. |
| B · Correct | 03–05 | Three isolated fixes and a reviewed, corrected baseline. A useful stopping point on its own. |
| C · Prepare | 06–08 | Shared, reconciled inputs for charts, summaries and data alternatives. |
| D · Embed | 09–11 | One trusted script path and one working JavaScript asset in source and Windows packaging. |
| E · Consolidate | 12–14 | One open-case dataset and one reusable drilldown implementation for the two matching panels. |
| F · Move feature scripts | 15–17 | Risk, trend controls, data disclosure and observations work from JavaScript assets. |
| G · Move page scripts | 18–20 | Tooltips, responsive behavior, navigation and printing work from JavaScript assets. |
| H · Move core charts | 21–23 | Shared appearance, workload and submission figures have focused owners. |
| I · Finish charts | 24–26 | Aging, risk, trends and Plotly embedding are isolated from page layout. |
| J · Compose | 27–29 | Reusable HTML components and section renderers leave a small public entry point. |
| K · Verify | 30–32 | Measured results, dependency decision, regression record and a verified Windows build. |

The order deliberately tests bundling with a small script before moving the drilldowns. Each stage may contain several small commits. Keep mechanical moves separate from behavior changes. Use the first two stages as a self-contained initial delivery. For the rest, keep the last verified report available throughout.

## How to prove parity

Use synthetic data only. Record the exact starting revision and working changes. At planning time `main` was at `75e8cc7` with 11 tracked files modified, including the guide, staff note, colors and observation badges. The working version is the design reference. Recheck for edits before implementation. Keep a recoverable copy of the starting source without disturbing any existing work.

Keep two sets of reference artifacts in separate ignored output folders. Set A captures the original design. Set B includes only the three accepted corrections. Use B for every structural comparison. For each run, use the same browser version, machine, fonts, scale, viewport, input and report timestamp. Wait for fonts, plots and transitions to settle. Compare screenshots, visible text, chart data, table rows and interaction outcomes. Inspect any pixel differences in the affected area. Script formatting and hash changes can alter HTML bytes without changing the screen. Do not accept blanket screenshot updates.

| Area | Required evidence |
|---|---|
| Data scenarios | Sample, empty, 120-row stress, five-case reproducer, all missing names, completed-only, mixed valid and invalid timestamps, nondefault thresholds and constrained status scope. Include a date boundary in Eastern time, multiple same-day runs and a seven-day average spanning New Year. |
| Screens | Capture all seven sections and four subtabs, guide, tooltips, expanded data tables, active drilldowns and filtered observations. Representative widths are 390, 720, 1024, 1440 and 2560 px. Check either side of the 900 px disclosure threshold. Retain the existing wider viewport suite. No lost focus rings, overlaps, clipped labels or new page-level overflow. |
| Interactions | Test keyboard, pointer, touch, rapid clicks, reduced motion, sticky columns, combined filters, both sort directions, missing values last, independent period controls, deep links, Back/Forward, mobile menu and focus return. Test initialization failure and disabled JavaScript separately. |
| Offline and privacy | Copy just the HTML to an empty directory and open via a local file URL with the network blocked. Inspect attempted requests, page errors and CSP violations. Verify exactly one policy, expected script hashes and rejection of unregistered scripts. Exercise special characters in every text context. No new exported fields. |
| Print | Compare US Letter landscape PDFs with 10 mm margins, guide, all eight metrics, all sections, selected years, all observation rows despite filters, and any open drilldowns. Inspect page count, page breaks and clipping. Test print during a pending chart update, double click, cancellation, error and a second successful print. Verify the same screen state afterward, including cleared preparation indicators. |
| Large reports | Use `tools.synthetic_preview` with 10,000 cases, seed 42, timestamp `2026-11-12T17:00:00Z`, both mixed and edge scenarios, and separate fresh history folders. Measure HTML bytes, payload bytes, generation time, chart-ready time, filtering and drilldown response. Compare medians of three like-for-like runs. Investigate repeatable slowdowns or size growth before proceeding. |
| Other outputs | Compare CSV headers and values, workbook sheets, cells and formats, and SQLite snapshot values and run counts. Normalize only incidental timestamps, IDs and paths. Simulate a missing script and a failed render. Existing exports and history must remain intact. |

The earlier one-snapshot experiments found approximately 645 KB and 1.38 MB of duplicated case JSON in the mixed and edge examples. Treat these as estimates. Measure the full multi-year previews separately. Success requires a single shared payload, identical eligible case sets and smaller comparable reports. No performance claim rests on source line count.

### Verification commands for implementation

Use the repository virtual environment. Browser tests are opt-in. Run targeted test files after each task. At every checkpoint run the dashboard group with Chrome and compare the affected screens. Run the full suite before release. Keep artifacts in fresh per-run directories.

```sh
DASHBOARD_PDF_BROWSER=chrome python -m pytest -q tests/test_dashboard_*.py tests/test_trend_years.py tests/test_submission_activity.py tests/test_evaluation_type_summary.py
DASHBOARD_PDF_BROWSER=chrome python -m pytest -q -s tests/test_synthetic_preview.py -k browser
DASHBOARD_PDF_BROWSER=chrome python -m pytest -q -rs
python tools/check_publication.py --working-tree
git diff --check
git diff --cached --check
```

Set `DASHBOARD_PDF_ARTIFACT_DIR` to an ignored, unique directory for captures. Existing tests save selected screenshots and PDFs. Add explicit captures for missing states. Inspect the test summary for unexpected skips and verify that the browser actually started.

On Windows, run `packaging/build_windows.ps1` at the asset pilot and release. It tests against Edge **before** PyInstaller runs. Separately inspect the resulting `_internal` files and run a frozen fixture smoke test using the same asset layout in a test-only build. Launch the shipping executable from a clean folder. Keep the production desktop sign-in path unchanged. If a Windows runner is temporarily unavailable, compare the staged asset paths and contents locally and continue independent source checks. Record the Windows result as outstanding until it has been verified.

## Recovery and completion

* If a checkpoint fails, stop moving code. Reproduce against the prior reference, narrow the issue to the last change and correct it or revert that isolated change. Preserve the user's existing edits. Restore the previous script registration, asset list, tests and packaging together when rolling back an asset migration.
* Keep the last verified executable available until its replacement passes. No migration of stored history or existing reports is planned. A proposed change to persisted metric semantics needs a separate compatibility assessment.
* Finish when the three fixes pass, all other observable behavior matches B, checks above pass, old duplicate code and unused migration imports are gone, and the comparison record identifies what was tested on each platform.
* Defer Jinja2 by default. Reassess after section extraction using a representative section, readability, escaping, dependency cost and Windows packaging. If it offers a clear benefit, propose a separate migration with the same parity checks. No frontend framework or build tool is required for this plan.

## Stabilization after Phase K

This extends the A–K refactor from `967ca52`. Tasks 33–57 established the earlier source baseline. The [release follow-up](todo.md#release-follow-up) covers changes since that review and the work still required before sign-off.

**Release criterion** — Every chart handed to Save PDF / Print must represent the same selection as its controls, summary, legend, accessible rows and printed caption. If the report cannot establish that agreement, it must avoid opening the print dialog, restore usable controls and explain how to recover. Preserve the successful path, including print during a short, legitimate update.

### Sequence and dependencies

| Phase | Tasks | Outcome required before continuing |
|---|---|---|
| L | 33–34 | Reproducible Phase K baseline and controlled failures |
| M | 35–37 | Coherent periods on screen and in print, including resize and update failures |
| N | 38–40 | All expected plots accounted for before enhancement and export, reliable delayed click binding |
| O | 41–43 | Bounded chart updates and PDF preparation, safe retry after late completion |
| P | 44–45 | Legend buttons, trace visibility and printed state agree |
| Q | 46–48 | Decide the missing-name contract and consolidate equivalent preparation logic |
| R | 49–51 | Resolve the collision across affected outputs, with a separate history compatibility decision |
| S | 52–54 | One owner for Plotly conversion, explicit inventory and migration cleanup |
| T | 55–57 | Assets, source tests, appearance, exports and large reports verified on one candidate |
| U | 58–60 | Windows pilot, final executable, offline browsers and rollback evidence |

Start the upstream-name investigation and Windows pilot as soon as the baseline is recorded. These can proceed independently of browser fixes. Keep changes to shared browser events sequential. Task 58 can run early against K. Repeat the platform checks on the final candidate even if the pilot passes. If Windows is unavailable, continue source verification and keep the platform result open.

### L. Preserve the evidence

* Record the actual source revision, working changes, platform, dependency pins, browser, fonts and scale. Preserve the previous distribution, `outputs/ref-B` and `outputs/ref-final`. Use new ignored directories per run. K is the immediate comparison for this repair. The corrected B reference checks design and eligible case sets. Clean `a40d2f1` reproduced the six ordinary B reports.
* The audit recorded 721 Chrome-enabled passes and no skips, 14 plots per report, ten application scripts and 94 compared PDF pages. These are historical results. Re-establish the baseline before editing and account for every added, removed or skipped test.
* Reproduce each failure on K with a test-scoped browser override. Delay a specific operation with a manually released promise, throw synchronously, reject, or complete it after a retry. Use a controlled clock for deadlines and one real-time smoke check. Keep instrumentation out of generated reports. Pair each failing test with its fix in a reversible commit. Retain normal-path tests and the strict page-error checks.

### M. Make period changes safe to print

Use the existing per-chart `*-years` JSON, status region and data-change event. Keep a last confirmed period key per plot. Read fresh data and layout from the trusted payload for retries, since Plotly may mutate objects. Record the previous width attribute and CSS property, including absence. Keep unrelated charts independent and retain the current handling of a second click while the same chart is busy.

| Situation | Required behavior |
|---|---|
| Selection begins | Register the work before calling Plotly. Mark the group busy and the plot unavailable for export. Keep the prior selection until the data change succeeds. |
| Data update succeeds | Apply the matching selection, accessible summary, month-to-date legend, period width and disclosure rows as one operation. Signal data change only after the selected control has changed. |
| Resize fails after the data changed | Keep the new period and all its labels. Retry layout when visible. Check usable geometry and the export image before allowing print. If the chart is unusable, show an actionable status and withhold it from export until recovered. |
| Update throws or rejects | Restore the previous width and confirmed period. If Plotly partially changed the figure, restore that figure from its previous payload. Re-enable printing only when the restored state is confirmed. A failed restoration must remain visibly unavailable. |
| Cleanup | Settle or remove the current pending entry exactly once and clear busy feedback. An older completion must never clear a newer attempt. Readiness is conditional on a coherent figure. |

Reproduce the audit with 2026 → Last 30 days on the multi-year staff heatmap. Check the actual date range, 30 daily columns, 1,036 px minimum width for this fixture, selected button, daily summary and table. Capture the plot at image conversion and inspect the final print DOM. A 30-day image paired with “Peak Dec 2026 (5)” fails. In the reverse direction verify the wide setting disappears. Repeat with monthly completions, the month-to-date legend, All years, single-year chips, empty data and a hidden tab becoming visible.

### N. Handle delayed chart creation

Use the existing server-rendered Plotly containers to identify expected plots before the library adds `.js-plotly-plot`. Validate their unique IDs against the Python figure inventory in tests. Exclude the native status SVG. Keep the count out of application JavaScript. A partial list or an empty selector result cannot prove readiness for a dashboard that expects charts.

Keep the existing document-level `dashboard-chart-ready` event. Risk and staff should bind immediately when their plot API exists, otherwise listen on the document and recheck their own plot until bound. Ignore unrelated events. Make attachment idempotent for a particular DOM element. Rebind if recovery replaces that element. Navigation and print should resolve the current elements by expected ID. Keep the Risk handler available before deep-link activation.

Test both a delayed promise after plotting starts and a delay **before** invoking the original `newPlot`. Release Risk and staff in each order, repeat notifications, and try print at 12, 13 and 14 ready plots. Early export must wait or fail cleanly. With permanent initialization failure preserve the readable report, links, disclosures and fallback controls. Test disabled JavaScript separately.

### O. Bound asynchronous work and make retry safe

Use separate lifetimes for a chart operation and a print attempt. Preserve `dashboard-prepare-print` and its pending list, including navigation resize and the guide and tooltip cleanup. Reuse the existing 30-second chart wait as the initial proposed preparation budget. Validate it against the slowest successful Windows and large-report scenarios. Adjust from measurements if required. Use one elapsed deadline across preparation so fourteen image conversions cannot each restart the clock.

1. Start the print deadline before announcing preparation. Track the attempt, the original disabled states, focus target, timer, listeners and temporary images. Wait for pending updates, every expected chart, fonts, image conversion and decoding. Recheck the attempt and chart state before inserting an image and before calling print.
2. On a timeout or failure, invalidate that attempt, clear its resources, restore controls and screen state, show the existing accessible error and support retry. Keep successful chart choices. Never mark an unresolved chart ready to unblock the button.
3. A timeout does not cancel Plotly. Ignore stale continuations and prevent abandoned writes to live plots. For a hung operation that can still mutate the element, isolate that target and rebuild only the affected plot from the last confirmed data on a fresh element with the same public ID. Re-resolve bindings, responsive sizing and focus. If recovery fails, keep the rest of the report usable and offer an explicit retry or reload. Do not let an abandoned promise enter future pending lists.
4. Stop the preparation timer before handing control to the native dialog. Keep the duplicate-click guard and normal `afterprint` restoration for save and cancel. Handle a thrown print call. Test native browser printing and disabled JavaScript separately from the enhanced button. The page cannot guarantee interception of a browser's own print shortcut.

### P. Keep category toggles truthful

Coordinate trace visibility with the same print preparation contract. Serialize overlapping changes to a plot and preserve the final user intent for quick repeated toggles. Update `aria-pressed` from confirmed visibility and refresh the disclosure where present. On throw, rejection or partial mutation, reconcile with the actual trace or restore its prior state. Avoid unhandled errors and preserve focus. Wait for existing changes before capturing images and prevent new changes during capture. Restore each control's original availability. Preserve independent bucket, point and drilldown behavior.

### Q–R. Resolve submitter identity without losing history

The input cleaner accepts “Missing Name Data” as a name. No source rule reserves it. History uses `(run_id, owner)` as a primary key, and the workbook consumes grouped analytics. Distinguish blank entries from literal names before aggregation so all outputs agree.

**Decision and compatibility**

* Blank submitters retain “Missing Name Data”. A literal matching that label becomes “Missing Name Data (named)”. A literal already ending in “(named)” advances to “(named 2)”. The [v15 rule](../docs/metrics.md#staff-attribution) handles further suffixes independently of who else appears in the report.
* Reuse the same identity in totals, activity, charts, filters, drilldowns, accessible tables and workbook summaries. Preserve raw source values in CSV and keep submitter details out of Risk.
* Version 14 separated blank and named groups but allowed a label to change between snapshots. Version 15 starts a new series without rewriting v13 or v14 aggregates. Translate legacy “Not recorded” values only through v13. Verify rollback against a copy of history.

Minimum fixture for the named interpretation — one literal “Missing Name Data” and one blank produce two groups, one named submitter and two cases. Add uppercase and padded variants, an unrelated near-match, a literal disambiguated name, a completed-only spelling, missing-only groups and a shuffled nonconsecutive index. Verify exact case IDs, denominator totals, strict backlog membership, missing-last order, active named counts, labels and unchanged raw values.

### S. Finish the architecture cleanup

Move the ordered conversion pass and the first-runtime decision into `charts/embed.py`. Keep figure preparation, selected views, legends, controls and section presentation separate from conversion. Validate required, unexpected and duplicate keys and derived IDs before converting. Preserve ordering, Plotly config, scroll wrappers, readiness callback, CSP registration and one runtime ahead of every initializer. Exercise the real conversion path with permuted inputs and empty reports. Keep helper use for individual figures separate from full-report inventory validation.

Migrate remaining private evaluation-parser references to `parse_evaluation_type`. Replace the test-only `_plot_divs` caller with the actual path through the renderer, preserving capture of the real conversion call. Remove the alias, wrapper and unused import only after searching application code, tests, subprocess strings, packaging and documentation. Keep the public render signature, styling and offline architecture. Verify the eleven application scripts against `SCRIPT_ASSETS`. Avoid a new framework, build tool or dependency upgrade.

### T–U. Prove parity and verify distribution

Follow the [original verification matrix](#how-to-prove-parity) and [commands](#verification-commands-for-implementation) with fresh output locations. Run the focused tests named in the checklist after each task. At each checkpoint run the Chrome dashboard group, inspect the diff and compare affected behavior. Run the full Chrome suite at baseline, after browser stabilization and on the final candidate. Use `-rs` to inspect skips. Keep tests for failure recovery and ordinary behavior together.

| Evidence | Release requirement |
|---|---|
| Rendering | Six ordinary scenarios plus both large reports. Compare trace values, period payloads, stable targets, labels, tooltips, tables and interactions. Explain any intended script, CSP or reported data differences. Retain the original seven sections, four subtabs, eight overview metrics and six guide steps. |
| Layout | Exercise 390, 720, 899, 900, 901, 1024, 1440 and 2560 px with keyboard, touch, pointer, reduced motion and both drilldowns. Repeat unexpected pixel differences on the same platform. Investigate persistent differences before accepting them. |
| Printing | On the matched Chrome setup compare sample, empty, stress and active multi-year PDFs against 16, 16, 46 and 16 pages with Risk drilldowns closed. Check sample and stress again with Risk details open against 17 and 55 pages. Compare the selected period, full observations despite filters, guide and drilldowns. Check Windows pagination separately with the same print settings. Inspect clipping, cancellation, state restoration and a second print. |
| Offline and assets | Isolate one HTML file offline. Check attempted requests, console errors, policy violations, unique hashes matching actual scripts, safe text and no duplicate IDs. Withhold each registered asset individually. Check byte-preserved previous outputs, history and staged-file cleanup. |
| Size and speed | Retain the single shared case payload. K mixed and edge HTML sizes were 9,683,171 and 21,821,909 bytes. Open-case JSON was 747,165 and 2,028,304 bytes. Compare three like-for-like 10,000-case runs per scenario with seed 42 and the original timestamp. Investigate repeatable changes to generation, readiness, filter and drilldown times. Distinguish input-to-layout from end-to-end timing. |
| Persistence | Compare CSV content and formula protection, workbook names, cells and formats, SQLite definitions, run counts and owner and monthly rows. Normalize only incidental run IDs, fixture paths and timestamps. Explicitly review any intentional definition change. Recheck atomic failures and opening prior reports. |
| Windows | Use a clean Windows environment per `docs/development.md`. Run `.\packaging\build_windows.ps1` on the exact candidate. Record Edge source tests separately from PyInstaller inspection, production launch and synthetic frozen generation. Capture offline Edge and Chrome results on Windows. Local macOS tests are supplementary. |

**Sign-off and recovery.** Record source and build identities, dependency versions, browser and OS versions, commands, test counts, skips, measurements, intended differences, outstanding issues and the prior verified distribution. Keep raw reports, builds and private material out of Git. If a check fails, isolate the most recent relevant change, restore its matching tests and assets together, and repeat affected checkpoints. Rebuild and rerun release checks after any candidate change. Keep the prior verified distribution intact and test rollback in a separate directory using a copy of history. `b26c453` is a pre-E source reference. Only a verified distribution is a release rollback target. No release or external publication is part of this planning request.
