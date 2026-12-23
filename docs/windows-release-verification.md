# Windows release verification runbook

This runbook completes the remaining Windows-only release checks tracked in
[`tasks/todo.md`](../tasks/todo.md#u--complete-windows-verification-and-sign-off):
Checkpoint D, Task 32, Tasks 58–60, Checkpoint U, and the Final checkpoint.

## Prerequisites

- Clean Windows checkout of the target release branch at the candidate commit.
- Python 3.12+ virtual environment with dependencies installed (`requirements-dev.txt`,
  `packaging/requirements-build.txt`).
- Git on `PATH` and Microsoft Edge installed (Google Chrome optional for secondary offline check).
- The previous verified Windows distribution (kept outside this repository) and a
  **copy** of history SQLite for the Task 60 rollback drill.

From the repository root, calculate the expected fingerprint for the checked-out
source. Compare it with the bundled build identity and the release evidence.

```powershell
python -c "from workflow_dashboard.diagnostics import code_fingerprint; print(code_fingerprint())"
```

## 1. Automated build, bundle audit, frozen smoke, and offline browser checks

Run from the repository root in PowerShell:

```powershell
.\packaging\verify_windows_release.ps1
```

If you already have a copy of a prior history database to include in the v15
series-isolation check (never point at a live production database):

```powershell
.\packaging\verify_windows_release.ps1 -ExistingHistoryDb "C:\path\to\copy\workflow_history.sqlite"
```

> **Security note:** `-ExistingHistoryDb` is for local, manual rollback and
> isolation drills only. Never pass `-ExistingHistoryDb` (or commit, cache, or
> upload any real history SQLite database or report outputs) in CI; GitHub
> Actions runs `verify_windows_release.ps1` with synthetic temporary history
> only.

This script automates:

1. **Pre-flight & publication checks**: confirms clean Git tree, `git diff --check`,
   `tools/check_publication.py --working-tree`, OS/Python versions, and code fingerprint.
2. **Production build (`packaging/build_windows.ps1`)**: verifies sandboxed Edge launch,
   runs the full Edge pytest suite (`DASHBOARD_PDF_BROWSER=msedge`), generates
   `build/build_identity.json`, and builds `dist/WorkflowTransferDashboard/WorkflowTransferDashboard.exe`.
3. **Bundle audit (Task 58 / Task 59)**: verifies all 11 registered scripts in
   `SCRIPT_ASSETS` (including `scripts/chart-runtime.js`), `styles.css`,
   `desktop_settings.toml.example`, and `build_identity.json` byte-for-byte against
   source and checks that zero private/config/database files entered `dist/`.
4. **Test-only frozen fixture smoke (Task 58 / Task 60)**: builds a separate test-only
   PyInstaller executable (`build/frozen-fixture-smoke/dist/FrozenFixtureSmoke/FrozenFixtureSmoke.exe`)
   using the exact same `app_datas` layout (without modifying `dist/WorkflowTransferDashboard`),
   runs it from a clean foreign working directory to generate default-label and
   custom-label synthetic reports (HTML, Excel, CSV, SQLite), and verifies v15
   history series isolation against a seeded prior v13 snapshot.
5. **Standalone offline Edge & Chrome checks (Task 58 / Task 60)**: retains the two
   synthetic HTML reports in the evidence directory under `standalone-reports/`
   and verifies each in an empty temporary directory. Checks cover offline rendering,
   all 14 charts, zero network requests, zero CSP violations, desktop/mobile layout,
   interactive controls, print preparation, and US Letter landscape PDF generation.
   The release script removes the temporary smoke directory, including its history
   database copies, when verification exits.
6. **Clean staging**: copies `dist/WorkflowTransferDashboard` to
   `%TEMP%\WorkflowTransferDashboard-verify-<commit>` and writes all results to
   `outputs/windows-verification-<commit>/windows_evidence.json` (ignored by Git).

## 2. Manual GUI confirmations (3 quick checks)

1. **Launcher sign-in & clean cancellation (Task 59)**
   - Run `%TEMP%\WorkflowTransferDashboard-verify-<commit>\WorkflowTransferDashboard.exe`.
   - Confirm the launcher window displays the configured dashboard title and clean UI.
   - Start the normal sign-in flow, then cancel cleanly and confirm no orphaned Edge/worker processes remain.
2. **Real browser print-dialog cancellation & second print (Release follow-up / Task 60)**
   - Open the copied standalone HTML report in Microsoft Edge (and Chrome if installed).
   - Switch a trend period (e.g., `2026` → `Last 30 days`) and open a drilldown or filter Observations.
   - Click **Save PDF / Print**, wait for the real browser print dialog to open, click **Cancel**.
   - Confirm the screen selections, controls, and **Save PDF / Print** button are restored cleanly.
   - Click **Save PDF / Print** a second time and save/verify the PDF.
3. **Rollback drill with previous verified distribution (Task 60)**
   - Record the previous verified Windows distribution's path, commit/version, and `build_identity.json` fingerprint.
   - Make a fresh copy of the history SQLite database containing both prior snapshots and the new v15 snapshot.
   - Run the previous verified distribution against that **copy** and confirm it resumes reading its own prior trend series cleanly without data loss or schema errors.

## 3. Sign-off and checklist closure

Once the automated script and three manual confirmations pass:

1. Attach or summarize `outputs/windows-verification-<commit>/windows_evidence.json`
   (keeping raw reports, builds, and private data out of Git).
2. Update [`tasks/plan.md`](../tasks/plan.md) and [`tasks/todo.md`](../tasks/todo.md)
   with the exact Windows OS, Edge/Chrome versions, test/skip counts, build identity,
   and previous verified rollback target, then mark Checkpoint D, Task 32, Tasks 58–60,
   Checkpoint U, and the Final checkpoint complete.
3. Re-run `python tools/check_publication.py --working-tree` and `git diff --check`.
