# Dashboard refactor checklist

**Next up** — [Qualify the release candidate](#release-follow-up), then complete the Windows pilot, production build and rollback checks. The Phase D pilot, task 32 and final sign-off remain open. See the [plan and local results](plan.md#changes-since-phase-t) for the current implementation and evidence.

Paths below are relative to `workflow_dashboard/` unless they name another directory. Test names refer to files in `tests/`. S means roughly one or two files, M means three to five. For repeated moves, apply that size to each individual move. Each task ends in a functioning report. Use a separate commit per independently reversible change.

**Every checkpoint** — Run the Chrome dashboard group in the plan, compare affected screenshots and behavior to the designated reference, and review the diff for unrelated edits. Record results and any unexpected skips. Run the extra checks shown at each checkpoint. Resolve unexplained differences before migrating the affected feature. For every new application source file, maintain `diagnostics.CODE_FILES`, the asset inventory where applicable and the corresponding tests. As helpers move, update test imports and patches at the point of use. Replace assertions on literal script text only after covering the same behavior.

## A · Capture the current dashboard

- [x] **01 · Establish reference A** (S, no dependencies). Record the exact source snapshot, including existing edits, Python and browser versions, dependency pins and display scale. Use `tools/synthetic_preview.py` and the test fixtures with isolated outputs. Save screenshots, PDFs, report sizes, timing and export comparisons. **Verify** the full Chrome suite, both large scenarios and a repeated deterministic render. Document pre-existing failures separately.
- [x] **02 · Protect the external behavior** (M, after 01). Extend `test_dashboard_navigation.py`, `test_dashboard_interactions.py` and `test_dashboard_pdf.py` where the matrix has gaps. Capture component counts, unique IDs, valid links, chart initialization order, no-script reading and print restoration. Inventory private imports and patches, especially `dashboard_html.to_html` and `dashboard_html._table_html`. **Verify** new baseline checks pass on A and the registered-script test detects an unexpected script.

**Checkpoint A**

- [x] The starting report is reproducible. Keep a comparison record for each fixture. Confirm reference A includes the current Process guide, staff note, colors and status badges.

## B · Fix only the three observed differences

- [x] **03 · Clear filters for the explicit overview action** (M, after 02). Update `dashboard_html.py` and `dashboard_observations.py`. Test a combined search, reason and dropdown filter, then an empty result. **Verify** in `test_dashboard_observations.py` and `test_dashboard_interactions.py` that mouse and Enter both restore all rows, counts and table focus. Ordinary navigation, Back/Forward, the KPI link and print preserve state. Empty reports remain usable.
- [x] **04 · Align submitter identity** (M, after 02). Reuse the grouping logic from `analytics.py` for the HTML-only row attributes and controls in `dashboard_html.py` and `dashboard_observations.py`. Keep audit frames unchanged. **Verify** in `test_submitter_groups.py` and `test_dashboard_observations.py` that whitespace and case variants select both cases, full-population spelling is stable, and distinct names stay distinct.
- [x] **05 · Separate missing names from headcounts** (M, after 04). Update the count pill, activity summary, workload ordering and matching disclosure in `dashboard_html.py` and `dashboard_data.py`. Use the existing missing-name constant. **Verify** with `test_submission_activity.py`, `test_submitter_groups.py` and `test_dashboard_accessibility.py`. Exercise the five-case example, all missing, no missing, missing dates and a period with no activity. Case totals and shares reconcile.

**Checkpoint B**

- [x] Run the full Chrome suite. Compare A and B by section and output. Only the three documented corrections may differ. Save B separately and use it for every following stage. Confirm unchanged workbook, CSV and stored metrics with `test_outputs.py`, `test_history_migration.py` and `test_run_atomicity.py`.

## C · Share presentation inputs

- [x] **06 · Prepare staff views once** (M, after 05). Introduce `dashboard_views.py` and migrate the staff chart, card and disclosure to one ordered set of totals, open, completed, backlog and share values. Reuse a single canonical name mapping. Follow with monthly and recent activity groupings in a separate change. **Verify** `test_submission_activity.py` and `test_submitter_groups.py` reconcile each chart, selector, summary and visible data table across periods.
- [x] **07 · Prepare time series once** (M, after 06). Move daily snapshot selection and recent-closure preparation from `dashboard_html.py` to `dashboard_views.py`. Feed the results to both charts and `dashboard_data.py`. **Verify** `test_outputs.py`, `test_daily_closures.py`, `test_monthly_closures.py` and `test_trend_years.py` cover duplicate runs, date boundaries, rolling context, internal gaps, partial months and a single point.
- [x] **08 · Reconcile evaluation and observation inputs** (M, after 06). Read existing evaluation totals and coverage from `analytics.py` through the presentation layer. Preserve single-type and empty behavior. Pass the presentation context directly to the observation renderer. **Verify** `test_evaluation_type_summary.py`, `test_invalid_durations.py`, `test_rounding_policy.py` and `test_dashboard_pdf.py`. Keep the injected-table test patch compatible with the new call signature and confirm it runs.

**Checkpoint C**

- [x] Compare rows and raw numeric series to B. Check `test_analytics_cohorts.py`, both completeness suites, `test_outputs.py` and history tests. Ensure that rendering leaves input frames, indexes and attributes unchanged and that no repeated grouping survives in the data alternatives.

## D · Prove offline script bundling

- [x] **09 · Unify script registration** (M, after 07–08). In `dashboard_assets.py` and `dashboard_html.py`, use the existing scripts first. Separate trusted Plotly fragments and application scripts from rendered tables. Preserve placement and execution order. **Verify** `test_dashboard_pdf.py` compares both the set and uniqueness of policy hashes, tests line endings and unusual end tags, and blocks inserted scripts and connections. Check that duplicate risk and staff hashes disappear.
- [x] **10 · Prove one asset end to end** (M, after 09). Move `CATEGORY_SCRIPT` to `scripts/categories.js`. Use a fixed package-relative resource list and embed the file once. Update `packaging/WorkflowTransferDashboard.spec`, `diagnostics.py` and the nested-directory fixture in `test_diagnostics.py` in the same change. **Verify** toggles, keyboard activation, accessible pressed state, chart visibility and code fingerprint changes. Confirm an unrelated local file cannot enter the bundle.
- [x] **11 · Test missing assets and packaging** (M, after 10). Extend `test_run_atomicity.py`, `test_diagnostics.py` and asset tests. **Verify** generation from a different working directory, copied HTML with no sibling files, missing asset failure, previous report preservation, no partial history commit and the expected frozen fingerprint. Check that the same inventory drives packaging and asset lookup without importing the dashboard during packaging.

**Checkpoint D**

- [ ] Run the Windows asset pilot described in the plan. Compare bundled JavaScript against source and verify a packaged fixture report offline in Edge. Keep a Windows result separate from source-mode Chrome results. Resolve packaging failures before converting the remaining scripts. *(Local macOS source/spec staging and 259 Chrome/packaging tests passed; Windows `build_windows.ps1` + offline Edge pilot outstanding until verified on a Windows runner.)*

## E · Consolidate the two open-case drilldowns

- [x] **12 · Prepare a single set of rows** (M, after 11). In `dashboard_views.py`, build the allowlisted open-case records in the plan. Temporarily project them into the two existing payload shapes for comparison. **Verify** in `test_evaluation_type_summary.py`, `test_submission_activity.py` and `test_rounding_policy.py` that every row, backlog flag, raw sort value and label agrees with B, including null values and nonconsecutive indexes. No extra fields may reach Risk.
- [x] **13 · Embed and read the rows once** (M, after 12). Place the shared JSON before its consumers in `dashboard_html.py`. Use a single read in `scripts/drilldowns.js` with separate panel state. Migrate the old payload-ID assertions in `test_evaluation_type_summary.py` to the full report and keep their field assertions. **Verify** one payload, no duplicate per-panel arrays, valid empty state, no completed records and safe round-tripping of special characters. Compare byte sizes on both large fixtures.
- [x] **14 · Share the renderer** (M, after 13). Extract table markup to `dashboard_drilldowns.py` and share filter, sort, row building, summary and close handling in `scripts/drilldowns.js`. Move one panel at a time. Keep panel-specific triggers, selection styling and focus callbacks. **Verify** with `test_dashboard_interactions.py`, `test_submission_activity.py` and `test_dashboard_pdf.py`. Open both panels in turn, toggle backlog independently, navigate away and back, print and close. Check empty groups, collapsed controls and focus return.

**Checkpoint E**

- [x] Reconcile each group's IDs with the evaluation and submitter totals. Confirm both panels work together without shared selection state. Check `test_age_idle_action_matrix.py` and `test_ui_refresh.py` for Risk separation. Compare large-case payload sizes and drilldown times to B.

## F · Move feature-specific JavaScript

- [x] **15 · Extract Risk** (M, after 14). Move the card listener to `scripts/risk.js` and supply its existing labels and limited data via the safe data channel. Keep the handler available before navigation processes a risk deep link. **Verify** in `test_age_idle_action_matrix.py` and `test_dashboard_interactions.py` that selecting a point shows one record, selecting a bucket shows its eligible records in idle-first order, and closing restores focus. Preserve disabled buttons, legend selection and exclusions.
- [x] **16 · Extract trends and data disclosure** (M per move, after 15). Move `TREND_SCRIPT` to `scripts/trends.js` and `DATA_SCRIPT` to `scripts/chart-data.js` separately. **Verify** `test_trend_years.py`, `test_dashboard_accessibility.py` and `test_submission_activity.py`. Test independent years, all years, last 30 days, width changes, data rows, month-to-date legend, delayed updates and failed chart updates. Verify busy state clears and printing waits.
- [x] **17 · Extract Observations** (M, after 16). Move listeners from `dashboard_observations.py` to `scripts/observations.js`. Retain pre-rendered rows, data attributes, triage states and the specific reset action from 03. **Verify** `test_dashboard_observations.py` and `test_dashboard_navigation.py` with stacked filters, zero matches, sort toggles, missing values, sticky columns and screen-to-print restoration.

**Checkpoint F**

- [x] Load the HTML offline using deep links and a normal first open. Repeat across multiple tab cycles. Check for duplicate handlers, stale rows or count changes, failed script hashes and page errors.

## G · Move page-level JavaScript

- [x] **18 · Move tooltips and responsive controls** (S per move, after 17). Extract `scripts/tooltips.js` and `scripts/responsive.js` independently. **Verify** `test_dashboard_interactions.py`, `test_dashboard_responsive.py`, `test_dashboard_accessibility.py` and `test_dashboard_fonts.py`. Check keyboard, touch, hover, tooltip placement, Escape precedence and focus when crossing the mobile breakpoint.
- [x] **19 · Move navigation** (M, after 18). Keep `tab_bar` in Python. Extract `scripts/navigation.js`, preserving startup when charts are already ready and when the last chart finishes later. **Verify** `test_dashboard_navigation.py` and `test_dashboard_interactions.py` cover history, nested tabs, scrolling, rapid selection, menu and guide, reduced motion, responsive plot resizing, disabled JavaScript and recovery after an initialization failure.
- [x] **20 · Move print handling** (M, after 19). Extract `scripts/print.js` with status copy supplied by `dashboard_content.py` via safely encoded data. Remove string substitution in application code. Keep the print button lock, pending updates, chart image creation, error reporting and cleanup. **Verify** `test_dashboard_pdf.py` and `test_trend_years.py`, including delayed year changes, repeated clicks, errors, cancel and retry.

**Checkpoint G**

- [x] Run the full Chrome suite. Compare all section captures, focus paths, the guide and print PDFs to B. Verify there are no leftover duplicate handlers or unregistered scripts. Confirm all migrated assets are packaged and fingerprinted before retiring their old script-only Python modules.

## H · Separate shared chart styling, workload and submissions

For stages H–J, move one function family at a time. Keep the previous private import working only while tests still require it. Move tests to the owning module in small batches, including imports inside subprocess strings in `test_theme.py`. Patch the symbol used by the actual caller. Preserve behavioral checks before replacing assertions coupled to literal JavaScript text.

- [x] **21 · Extract shared chart helpers** (M, after 20). Move base layout, empty figures, label wrapping, theme values, category colors and marker helpers to `charts/common.py`. Include `charts/__init__.py` in source identity. **Verify** `test_category_colors.py`, `test_theme.py`, `test_dashboard_theme.py` and `test_dashboard_fonts.py` cover generated shades, missing-name colors, font hooks, margins, empty states and image exports.
- [x] **22 · Move workload figures** (M, after 21). Move overview and detailed bar charts to `charts/workload.py`. Keep the native status SVG and role key in presentation code. **Verify** `test_dashboard_content.py`, `test_dashboard_navigation.py`, `test_donut_charts.py` and `test_submitter_groups.py` cover order, shares, category labels, status variants, thresholds and corrected missing-name placement.
- [x] **23 · Move submission figures** (M, after 21). Extract the stacked staff chart and heatmaps to `charts/submissions.py`. Preserve custom data used by bar clicks, square-root intensity, staff order, column annotations, row totals, period labels and minimum widths. **Verify** `test_submission_activity.py` and `test_dashboard_accessibility.py` at desktop and phone widths, including zero recent submissions and invalid submission dates.

**Checkpoint H**

- [x] Compare trace values, annotation text, colors, widths, legends, hover fields, data alternatives and rendered images to B. Confirm a theme-token change still reaches the charts and Excel in the isolated theme test.

## I · Finish chart extraction

- [x] **24 · Move aging and risk figures** (M per move, after 21). Move aging bars and the workflow matrix into `charts/aging.py`, then the scatter plot into `charts/risk.py`. **Verify** `test_workflow_aging_matrix.py`, `test_age_idle_action_matrix.py`, `test_median_completeness.py`, `test_idle_completeness.py` and `test_audit_regressions.py`. Compare threshold lines, exact boundary membership, unavailable ages, square-root ticks, marker shapes and the selected record for each sampled point.
- [x] **25 · Move trend figures** (M per move, after 21). Extract completions, history lines and year slicing to `charts/trends.py` separately. Keep summaries and controls in their presentation owner. **Verify** daily and monthly closure tests, `test_trend_years.py` and `test_rounding_policy.py`. Check gap handling, reference lines, singleton years, latest missing median, coverage labels, seven completed days and month-to-date rendering.
- [x] **26 · Isolate Plotly output** (M, after 22–25). Move the conversion loop out of `_plot_components` into `charts/embed.py`. Keep figure order explicit and independent of dictionary accidents. Preserve `to_html`, stable IDs, current mode bar removals, scroll wrappers, rendering completion callback and single library inclusion. **Verify** `test_dashboard_content.py` captures the actual conversion call, then run `test_dashboard_pdf.py` and `test_dashboard_navigation.py` on sample and empty reports.

**Checkpoint I**

- [x] Check the initial report, print snapshots and every year switch against B. Verify each chart has exactly one unique target, all expected accessibility alternatives remain available, and readiness cannot be signaled before asynchronous plotting completes.

## J · Simplify HTML composition

- [x] **27 · Move reusable markup** (M per move, after 26). Extract help, headings, count pills, chart cards, legends, status SVG and KPI markup into `dashboard_components.py`. Move observation rows next to their controls in `dashboard_observations.py`. Keep the guide's phase order, definitions and configured thresholds. **Verify** `test_dashboard_content.py`, `test_terminology.py`, `test_dashboard_theme.py` and `test_dashboard_pdf.py`. Recheck escaping and that injected table scripts are still blocked at the new call site.
- [x] **28 · Extract one section per change** (S per move, after 27). In `dashboard_sections.py`, start with Observations, then Evaluation Types, Submission Activity, Risk, Workload, Trends and Overview. Keep the original output order throughout. Move repeated labels into the existing content catalog without editing copy. **Verify** each move against its B capture and corresponding browser tests before starting the next. Reconcile help IDs, panel wrappers, headings, scroll regions and link destinations.
- [x] **29 · Reduce the public renderer to assembly** (M, after 28). Leave `dashboard_html.py` responsible for orchestration, masthead, navigation, ordered sections, footer, dialog, policy and writing the file. Retain the call from `generation.py`. Remove duplicate loops and unused local variables. **Verify** `test_outputs.py`, `test_run_atomicity.py`, `test_dashboard_navigation.py`, `test_dashboard_interactions.py` and the disabled-JavaScript report.

**Checkpoint J**

- [x] Check all visible panel IDs and ordering against B and verify keyboard and print order. Review the import graph for cycles. Check that every source move has a live consumer and that page assembly contains no cohort calculations or hand-maintained duplicate script lists.

## K · Complete verification and record decisions

- [x] **30 · Remove temporary migration code** (S per change, after 29). Search source, tests, subprocess fixtures, packaging and the diagnostics list for old imports, obsolete data IDs and duplicate logic. Remove unused private aliases and retired script holders only after callers move. **Verify** a fresh package import, `test_diagnostics.py`, `test_theme.py`, `test_publication_security.py` and the full Chrome suite. Keep the public signature intact.
- [x] **31 · Measure results and document maintenance** (S, after 30). Compare full previews with B using the plan's measurement protocol. Record HTML and JSON bytes, times and any differences. Document asset enrollment, testing and the template decision in `docs/development.md`. **Verify** both 10,000-case previews reconcile and fit at 390 and 1440 px. Investigate any repeatable regression. Evaluate Jinja2 separately only if section markup still has substantial duplication.
- [ ] **32 · Verify the distributed application** (M, after 31). Run the publication checker, release suite and Windows build from the plan. Inspect the bundle, compare resource paths and fingerprints, and test frozen generation with synthetic input. **Verify** the shipping launcher starts, a generated report works by itself in offline Edge and Chrome, PDF output matches B, and fixture exports and history reconcile. Record exact versions and any environment-specific limitations.

**Final checkpoint**

- [ ] Attach the comparison results, intentional differences, test and skip counts, Windows evidence and rollback reference to the implementation review. Keep private data and local reports out of version control. Mark the release ready only after the outstanding platform checks pass.

## Stabilization after Phase K

Phases L–T describe the original macOS review through `6b54985`. Their completed checks are historical evidence. Use the [release follow-up](#release-follow-up) for the updated source and the Windows checks that still apply.

Paths follow the convention above. Test names below identify files under `tests/`. Use the repository virtual environment and enable Chrome for every browser test. S covers one or two files and M covers three to five. Verification-only steps use isolated artifacts. For every correction, first show the failure on K, verify the fix and run the neighboring successes. For mechanical cleanup, require matching output before and after. Apply the original Chrome checkpoint checks throughout.

### L · Establish a safe starting point

- [x] **33 · Freeze comparisons** (S, first). Record the branch, revision, local edits, runtime versions and existing verified distribution. Preserve B and K. **Verify** with the full Chrome suite, `tools/check_publication.py --working-tree` and a deterministic sample render. Record totals, skips and any differences from the 721-pass audit. Start 46 and 58 independently when practical.
- [x] **34 · Add controlled browser probes** (M, after 33). In `test_dashboard_pdf.py`, `test_trend_years.py` and `test_dashboard_navigation.py`, isolate each test's Plotly overrides and print spy. Support manual release, rejection, synchronous throw and controlled deadlines. **Verify** the control run records all expected plots and no page errors, and the probes distinguish delayed creation from delayed completion. Reserve raw navigation for early-start tests.

**Checkpoint L**

- [x] Confirm the baseline is reproducible, the original reports are untouched and failing cases can be triggered without altering shipping HTML or adding production test switches.

### M · Prevent mismatched chart exports

- [x] **35 · Commit the successful period** (M, after 34). In `scripts/trends.js`, `test_submission_activity.py` and `test_trend_years.py`, separate a successful data update from optional resizing. **Verify** by rejecting only resize after 2026 → Last 30 days. Compare trace dates, width, button, summary and visible rows. Reverse the selection and repeat with monthly legend changes.
- [x] **36 · Recover failed updates** (M, after 35). In `scripts/trends.js`, `test_trend_years.py` and `test_submission_activity.py`, recover the previous confirmed view and width on throw, rejection or partial mutation. **Verify** clean busy state, useful status, unchanged neighboring charts and successful retry. Force rollback failure and confirm no false ready signal.
- [x] **37 · Assert actual print content** (M, after 36). In `scripts/print.js`, `test_dashboard_pdf.py` and `test_trend_years.py`, refuse an inconsistent plot and retain normal waiting for pending success. **Verify** image inputs and printed summary agree, with zero dialog calls on failed recovery and exactly one on a valid retry. Check the 30-day image cannot carry the old December caption.

**Checkpoint M**

- [x] Compare normal and failure-state PDFs. Exercise independent years, All years, recent activity, a hidden tab returning to view, month-to-date and zero-data states. Recheck the successful delayed update path.

### N · Make startup reliable

- [x] **38 · Count the expected plots** (M, after 37). In `scripts/navigation.js`, `scripts/print.js`, `test_dashboard_navigation.py` and `test_dashboard_pdf.py`, use server-created targets and resolve the current nodes. Correct the shared test opener's partial-list check. **Verify** no premature tabs or printing with two actual creations withheld, one released and then both released. Include sample and empty reports.
- [x] **39 · Bind late point clicks once** (M, after 38). In `scripts/risk.js`, `scripts/drilldowns.js` and `test_dashboard_interactions.py`, use the document event and per-element binding checks. **Verify** both late creation orders, unrelated notifications, repeated ready events and an initial Risk deep link. One point must open one correct record and one staff click must select the correct group without immediately toggling it closed.
- [x] **40 · Protect the fallback report** (M, after 39). In `test_dashboard_navigation.py`, `test_dashboard_interactions.py` and `test_dashboard_pdf.py`, exercise a missing initialization, a delayed completion, a later retry and JavaScript disabled. **Verify** readable sections and original anchors, functional fallback controls where enabled, no incomplete PDF and no duplicate listeners. Recheck Back and Forward.

**Checkpoint N**

- [x] Open one copied file offline with and without a fragment, cycle all tabs and subtabs, and check keyboard, pointer, focus return, Risk exclusions and the two independent case filters. Check console and policy violations.

### O · Recover stalled work

- [x] **41 · Retire abandoned chart updates** (M, after 40). In `scripts/trends.js`, `scripts/navigation.js`, `test_trend_years.py` and `test_submission_activity.py`, give each chart a current attempt and bounded recovery. **Verify** a hung update leaves the pending set, retry can succeed and releasing the old call after the retry cannot overwrite the live plot, status, width or readiness. Confirm bindings survive any element replacement.
- [x] **42 · Enforce a preparation deadline** (M, after 41). In `scripts/print.js`, `test_dashboard_pdf.py` and `test_trend_years.py`, cover pending preparation, readiness, fonts, image generation and decode with one deadline. **Verify** each stalled stage independently, including a partially built image set. Confirm error feedback, focus, restored original control availability, zero leftover images and no print call.
- [x] **43 · Isolate late print completions** (M, after 42). In `scripts/print.js` and the same two test files, associate images and cleanup with their attempt. **Verify** late resolve and late rejection before, during and after a retry. Check double clicks, thrown print, a dialog open beyond the preparation deadline, save, cancel and a second successful print.

**Checkpoint O**

- [x] Reproduce the original 31.5-second blocked preparation in real time. Confirm a bounded exit and usable retry. Run the maximum successful preparation scenarios. Check old work cannot clear a newer lock or reopen a dialog.

### P · Reconcile legend interactions

- [x] **44 · Apply confirmed visibility** (M, after 43). In `scripts/categories.js`, `test_dashboard_assets.py` and `test_dashboard_accessibility.py`, reconcile trace visibility, pressed state and the existing data-change event. **Verify** rejected and thrown restyles, a partially changed trace, rapid toggles, Enter, Space, click, focus and retry. Require zero unhandled rejections.
- [x] **45 · Include pending toggles in print** (M, after 44). In `scripts/categories.js`, `scripts/print.js` and `test_dashboard_pdf.py`, coordinate pending legend changes with capture. **Verify** delayed, failed and stalled restyles, restoring the original controls after print or cancellation. Compare actual visible traces with the exported image and preserve drilldown state.

**Checkpoint P**

- [x] Run the complete Chrome suite and compare active multi-year reports with B and K. Test a print request while a period and a legend change are both pending. One failure must leave the other chart's confirmed selection intact.

### Q · Separate identity decisions from cleanup

- [x] **46 · Establish the input contract** (S, after 33). Review `normalization.py`, `docs/metrics.md` and the accepted source values. In `test_submitter_groups.py` reproduce exact, uppercase, padded, null and literal disambiguated labels. **Verify** the current collision and record whether an authoritative reserved value exists. Use the named-value path in the plan if no reservation is established.
- [x] **47 · Share normalization** (M, after 45 and 46). In `analytics.py`, `dashboard_views.py` and `test_submitter_groups.py`, reuse the full-population normalized names and deterministic spelling rule. **Verify** existing case folding, whitespace, blanks, shuffled order, completed-only spelling and nonconsecutive indexes. Require unchanged grouping, source frames and metric definitions in this mechanical step.
- [x] **48 · Share staff ordering** (M, after 47). In `dashboard_views.py`, `charts/workload.py`, `test_submission_activity.py` and `test_submitter_groups.py`, consolidate the common count, missing-last and tie-break ordering. Preserve separate monthly and daily date ordering. **Verify** exact bar order, heatmap labels, dropdowns, backlog tooltips, zero counts and data table rows against K.

**Checkpoint Q**

- [x] Prove no semantic change in the cleanup. Record the decision from 46 with its evidence and the expected effects on stored aggregates before activating a change.

### R · Close the missing-name finding

Tasks 49–51 established that a nonblank literal is a named submitter. The [v15 follow-up](#release-follow-up) keeps those identities stable across snapshots without changing the database schema.

- [x] **49 · Separate identity from display** (M, after 48). In `analytics.py`, `dashboard_views.py`, `test_submitter_groups.py` and `test_submission_activity.py`, represent missingness before aggregation and derive deterministic, unambiguous display values. **Verify** group membership by case ID, totals, backlog, named activity, full-population spelling, existing uppercase behavior and a second literal matching any proposed suffix.
- [x] **50 · Reconcile presentation** (M per slice, after 49). First check `dashboard_observations.py`, `dashboard_sections.py` and `test_dashboard_observations.py`. Then check `charts/common.py`, `charts/submissions.py`, `test_category_colors.py` and `test_submission_activity.py`. **Verify** filters, sorting, selectable labels, missing colors and counts, staff clicks and both drilldowns. Keep the open-case allowlist, Risk isolation and raw source values intact.
- [x] **51 · Prove storage compatibility** (M, after 49, integrate with 50). Review `history.py`, `excel_export.py`, `docs/metrics.md`, `test_history_migration.py` and `test_outputs.py`. **Verify** old-database reads, unique owner rows per run, version and hash policy, clean future snapshots, workbook totals, raw CSV and rollback on copies. Activate the coordinated change only after this evidence passes. Never rewrite old aggregates.

**Checkpoint R**

- [x] Reconcile the same synthetic IDs from normalized input through HTML, CSV, Excel and SQLite. Review the precise expected differences from K. Keep any unresolved compatibility decision visible in the release record.

### S · Finish architectural cleanup

- [x] **52 · Validate the figure inventory** (M, after 51 and 50). In `charts/embed.py`, `test_dashboard_content.py` and `test_run_atomicity.py`, reject missing, unknown or repeated inventory entries and duplicate derived IDs. **Verify** permuting input order gives the same output. Invalid inventory must preserve prior exports and history.
- [x] **53 · Centralize conversion** (M, after 52). In `charts/embed.py`, `dashboard_html.py`, `test_dashboard_content.py`, `test_dashboard_pdf.py` and `test_dashboard_navigation.py`, move ordered conversion and runtime inclusion together. **Verify** the first rendered initializer has the runtime, every plot has one stable target, the native status visual stays separate and all flags, controls, wrappers, readiness events and registered hashes agree.
- [x] **54 · Retire migration leftovers** (M, after 53). Update `analytics.py`, `test_evaluation_type_summary.py`, `dashboard_html.py`, `test_dashboard_content.py` and `dashboard_data.py`. Migrate the private evaluation alias, remove the test-only plot wrapper and unused missing-name import. **Verify** fresh imports, no obsolete consumers or cycles, correct test patch locations and the unchanged public signature. Run `test_theme.py` and `test_diagnostics.py`.

**Checkpoint S**

- [x] Compare generated DOM, data and Plotly initializers before and after each mechanical change. Explain every changed byte in the application scripts or policy. Check `docs/development.md` still describes enrollment, packaging and template decisions correctly.

### T · Qualify a release candidate

Tasks 55–57 and checkpoint T refer to the earlier candidate. Repeat the affected checks for the revision selected for distribution.

- [x] **55 · Make the asset failures permanent tests** (M, after 54). In `test_run_atomicity.py`, `test_dashboard_assets.py` and `test_diagnostics.py`, parameterize over the registered inventory, copying every other asset into each test package. **Verify** each isolated omission fails cleanly, prior HTML, CSV and workbook bytes survive, history is unchanged, staging is clean, errors omit local paths and successful generation from another directory still works.
- [x] **56 · Verify the exact source candidate** (S, after 55). Record the candidate revision. Run the full Chrome suite, publication scan and diff checks. **Verify** the eight scenarios, structural and accessibility checks, offline safety, responsive captures and all four PDF comparisons in the plan. Record counts, skips, browser versions, exceptions and intended differences. Check genuine browser print cancellation as well as the automated print spy.
- [x] **57 · Reconcile volume and persistence** (S, after 56). Use `tools.synthetic_preview`, `test_synthetic_preview.py`, `test_outputs.py` and `test_history_migration.py`. **Verify** three runs each of mixed and edge, both large layouts, payload membership, raw export values, workbook formats, definitions and history rows. Explain reproducible regressions or size growth before promoting the candidate.

**Checkpoint T**

- [x] Confirm code, documentation and local evidence refer to the same revision. Record the separate Windows status. Keep production data and raw local reports outside version control.

### Release follow-up

**Completed since Phase T** — Chart recovery and printing are in `cfbde76`, history in `add6607` and configurable labels in `cc6933a`.

- [x] Validate the full figure mapping before projection and embed the expected plot IDs. Require all 14 live targets for enhanced navigation and printing. Test missing, partial, duplicate and delayed initialization.
- [x] Register `scripts/chart-runtime.js` as the eleventh application script. Share readiness and recovery logic, isolate stale plot updates and release detached plots. Check the packaging spec, diagnostics inventory and each missing asset independently.
- [x] Coordinate print with period changes, category toggles and layout recovery. Verify the exported traces, selected period, legend, summary and accessible rows agree. Share test controls in `tests/browser_probes.py`.
- [x] Stabilize names that collide with “Missing Name Data” across snapshots. Verify v15 history isolation, older series, legacy “Not recorded” handling, raw CSV values and Excel owner totals. Document [upgrade and rollback behavior](../docs/metrics.md#metric-definition-v15-upgrade-and-rollback-behavior).
- [x] Make `university_name`, `office_name`, `team_name` and `dashboard_title` configurable in code, CLI settings and desktop TOML. Update both example files and the [README](../README.md#report-labels). Check the launcher, masthead, print header, guide, browser title and workbook. Verify escaping, long names and unchanged history identity.
- [x] Record [local verification](plan.md#local-verification) on macOS. The Chrome suite passed 803 tests with no skips. A separate 31-test run covered final wording and print spacing. Compare six ordinary reports, six 10,000-case runs and 94 reference PDF pages, plus open Risk drilldowns.

**Before the Windows production build**

- [x] Select and record the exact candidate revision and fingerprint. Rerun the [Chrome suite, publication and diff checks](plan.md#verification-commands-for-implementation) on that revision. Record test counts, skips, versions and any changes from the local comparisons. Keep generated reports outside Git. *(Qualified on macOS 27.3 / Python 3.13.2 / Chrome 159.0.8154.113: application code through `cc6933a`, fingerprint `d813dc1f75926eb184a69bda0a2be45f41d199902d09b41d5791f11f65591f1b`, schema `1`; fixed `_open_navigation` matchMedia race in `tests/test_dashboard_pdf.py`; **806 passed, 0 failed, 0 skipped**; publication check PASS across 124 files / 888 Git objects; diff checks clean; offline default/custom smoke + v13/v15 history isolation PASS.)*
- [x] Cancel a real print dialog, verify that the screen selections and controls are restored, then print again. Record the browser and outcome separately from automated print callbacks. *(Verified manually on macOS 27.3 in Google Chrome 159.0.8154.113 on standalone `outputs/candidate-print-check/standalone-print-test/report.html`: cancelling the native print dialog restored selections and controls cleanly, and a second print succeeded.)*
- [ ] Identify the previous verified distribution and record its build identity. Preserve it and a copy of history for the rollback drill in task 60. *(Interim prior source reference: `main` at `75e8cc7`; local `dist/` contains only October patch zips. Confirm the verified Windows distribution build identity and history copy on Windows before Task 60.)*

### U · Complete Windows verification and sign-off

Use [`packaging/verify_windows_release.ps1`](../packaging/verify_windows_release.ps1) and [`docs/windows-release-verification.md`](../docs/windows-release-verification.md) on a Windows runner to execute the automated build, bundle audit, frozen synthetic smoke generation, offline Edge/Chrome checks, and v15 history isolation before completing the manual GUI confirmations.

- [ ] **58 · Close the Phase D pilot** on a Windows runner. Use a clean checkout and `packaging/build_windows.ps1`. Compare paths and bytes for all eleven packaged scripts against `SCRIPT_ASSETS`, including `scripts/chart-runtime.js`. Verify the build fingerprint. Generate a frozen synthetic fixture with the same asset layout and open the copied report offline in Edge. Record the pilot commit and outcome at checkpoint D.
- [ ] **59 · Verify the production bundle** after task 58 and the release follow-up. Build the exact candidate using the [Windows instructions](../docs/development.md#windows-executable-build). Record sandboxed Edge launch, source test and skip counts, PyInstaller results, packaged JS, CSS, example settings and fingerprint. Inspect for private files. Copy the complete distribution to a clean directory, launch the normal sign-in flow and confirm clean cancellation.
- [ ] **60 · Verify the delivered report and recovery** after task 59. Use an isolated test entry with the final asset layout. Check default and custom labels in standalone offline Edge and Chrome, delayed startup, failed updates and retries, print, PDFs, workbook and CSV. Verify v15 series isolation and rollback with the earlier distribution on a copy of history. Record versions, identities and limitations. Close task 32 and the original final checkpoint only after the evidence is attached.

**Checkpoint U**

- [ ] Match the verified distribution to the reviewed commit. Record its identity and the previous verified rollback target. Any candidate change invalidates affected results and requires a fresh build and release verification. Keep release authorization separate from readiness review.
