<#
.SYNOPSIS
Reproducible Windows release verification for Checkpoint D and Tasks 58-60.

.DESCRIPTION
Runs the production Windows build (unless -SkipBuild is passed), audits all 11
packaged JS assets, stylesheet, example settings, build fingerprint, and absence
of private files, builds a separate test-only frozen fixture smoke runner using
the same PyInstaller asset layout, verifies copied standalone default and custom
reports offline in Microsoft Edge (and Chrome when installed), checks v15 SQLite
history isolation, stages a clean copy of the shipping bundle outside the repo,
and saves structured evidence under outputs/windows-verification-<commit>/.
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$AllowDirty,
    [string]$ExistingHistoryDb = ""
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path $PSScriptRoot -Parent
Set-Location $RepoRoot

if (-not $IsWindows -and $env:OS -ne 'Windows_NT') {
    throw 'Run packaging/verify_windows_release.ps1 on Windows.'
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'Git is required on PATH.'
}

$GitHead = (git rev-parse HEAD).Trim()
$GitShort = (git rev-parse --short HEAD).Trim()
$GitStatus = (git status --porcelain)
if (-not $AllowDirty -and $GitStatus) {
    throw "Working tree is not clean. Commit or stash changes, or pass -AllowDirty for a pilot run.`n$GitStatus"
}

$EvidenceDir = Join-Path $RepoRoot "outputs\windows-verification-$GitShort"
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null

Write-Host "=== Windows Release Verification ($GitShort) ==="
Write-Host "Evidence directory: $EvidenceDir"

# 1. Record environment and code fingerprint
$PythonVersion = (python -c "import sys; print(sys.version.splitlines()[0])").Trim()
$Fingerprint = (python -c "from workflow_dashboard.diagnostics import code_fingerprint; print(code_fingerprint())").Trim()
$OsCaption = (Get-CimInstance Win32_OperatingSystem).Caption
$OsVersion = [System.Environment]::OSVersion.VersionString
pip freeze | Set-Content -Encoding UTF8 (Join-Path $EvidenceDir "pip_freeze.txt")

# 2. Run publication and diff checks
git diff --check
if ($LASTEXITCODE -ne 0) { throw 'git diff --check failed.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'git diff --cached --check failed.' }
python tools/check_publication.py --working-tree | Tee-Object -FilePath (Join-Path $EvidenceDir "publication_check.txt")
if ($LASTEXITCODE -ne 0) { throw 'Publication check failed.' }

# 3. Build production bundle (runs sandboxed Edge launch + full Edge pytest suite)
if (-not $SkipBuild) {
    Write-Host "=== Running packaging/build_windows.ps1 ==="
    & (Join-Path $PSScriptRoot "build_windows.ps1") 2>&1 | Tee-Object -FilePath (Join-Path $EvidenceDir "build_windows.log")
    if ($LASTEXITCODE -ne 0) { throw 'build_windows.ps1 failed.' }
}

$BundleDir = Join-Path $RepoRoot "dist\WorkflowTransferDashboard"
if (-not (Test-Path (Join-Path $BundleDir "WorkflowTransferDashboard.exe"))) {
    throw "Expected production executable at $BundleDir\WorkflowTransferDashboard.exe"
}

# 4. Audit all 11 packaged JS scripts, CSS, example settings, fingerprint, and privacy
Write-Host "=== Auditing packaged bundle ==="
$AuditJson = Join-Path $EvidenceDir "bundle_audit.json"
python tools/verify_windows_bundle.py audit-bundle --bundle-dir $BundleDir --output $AuditJson
if ($LASTEXITCODE -ne 0) { throw 'Bundle audit failed.' }

# 5. Build isolated test-only frozen fixture smoke runner with the exact same asset layout
Write-Host "=== Building test-only frozen fixture smoke runner ==="
$SmokeBuildDir = Join-Path $RepoRoot "build\frozen-fixture-smoke"
$SmokeDistDir = Join-Path $SmokeBuildDir "dist"
$SmokeWorkDir = Join-Path $SmokeBuildDir "work"
$SmokeSpecPath = Join-Path $SmokeBuildDir "FrozenFixtureSmoke.spec"
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $SmokeBuildDir
New-Item -ItemType Directory -Force -Path $SmokeBuildDir | Out-Null

$SpecTemplate = @'
# -*- mode: python ; coding: utf-8 -*-
import ast
from pathlib import Path, PurePosixPath
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parents[1]

plotly_datas = collect_data_files(
    "plotly",
    excludes=["**/labextension/**", "**/widgetbundle.js", "**/widgetbundle.js.map", "**/tests/**"],
)
plotly_hidden = collect_submodules(
    "plotly",
    filter=lambda name: not name.startswith(
        ("plotly.express", "plotly.figure_factory", "plotly.matplotlylib", "plotly.tests", "plotly.data")
    ),
)
metadata_datas = []
for package in ("requests", "pandas", "plotly", "openpyxl"):
    metadata_datas += copy_metadata(package)

def _read_script_assets(path: Path) -> tuple[str, ...]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        target = node.target.id if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) else None
        value = node.value if target else None
        if target == "SCRIPT_ASSETS" and value is not None:
            return tuple(ast.literal_eval(value))
    raise RuntimeError(f"Could not read SCRIPT_ASSETS from {path}")

script_assets = _read_script_assets(ROOT / "workflow_dashboard" / "dashboard_assets.py")
app_datas = [
    (str(ROOT / "workflow_dashboard" / "styles.css"), "workflow_dashboard"),
    (str(ROOT / "workflow_dashboard" / "desktop_settings.toml.example"), "workflow_dashboard"),
    (str(ROOT / "build" / "build_identity.json"), "workflow_dashboard"),
    *[
        (
            str(ROOT / "workflow_dashboard" / rel_path),
            str(PurePosixPath("workflow_dashboard") / PurePosixPath(rel_path).parent),
        )
        for rel_path in script_assets
    ],
]

a = Analysis(
    [str(ROOT / "tools" / "verify_windows_bundle.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=plotly_datas + metadata_datas + app_datas,
    hiddenimports=plotly_hidden + ["tools.synthetic_preview"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["playwright", "pytest", "_pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FrozenFixtureSmoke", console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FrozenFixtureSmoke")
'@
Set-Content -Encoding UTF8 -Path $SmokeSpecPath -Value $SpecTemplate

python -m PyInstaller --noconfirm --clean --distpath $SmokeDistDir --workpath $SmokeWorkDir $SmokeSpecPath
if ($LASTEXITCODE -ne 0) { throw 'Frozen fixture smoke build failed.' }

$SmokeExe = Join-Path $SmokeDistDir "FrozenFixtureSmoke\FrozenFixtureSmoke.exe"
# Stage smoke outputs under TEMP so custom-label atomic staging paths stay well below
# Windows' 260-character MAX_PATH limit on deep CI checkout directories.
$SmokeOutDir = Join-Path $env:TEMP "wtd-smoke-$GitShort"
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $SmokeOutDir
$SmokeArgs = @("generate-smoke", "--output-dir", $SmokeOutDir)
if ($ExistingHistoryDb) {
    $SmokeArgs += @("--existing-history-db", $ExistingHistoryDb)
}

Write-Host "=== Running frozen synthetic smoke generator from foreign CWD ==="
& $SmokeExe @SmokeArgs
if ($LASTEXITCODE -ne 0) { throw 'Frozen synthetic smoke generation failed.' }

Copy-Item -Force (Join-Path $SmokeOutDir "smoke_manifest.json") (Join-Path $EvidenceDir "smoke_manifest.json")
$Manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $SmokeOutDir "smoke_manifest.json") | ConvertFrom-Json

# 6. Verify copied standalone default and custom HTML reports offline in Edge (and Chrome if installed)
Write-Host "=== Verifying copied standalone reports offline in Edge and Chrome ==="
$PdfDir = Join-Path $EvidenceDir "pdfs"
python tools/verify_windows_bundle.py verify-offline-html `
    --html $Manifest.reports.default.html `
    --browsers msedge chrome `
    --optional chrome `
    --label-mode default `
    --pdf-dir $PdfDir `
    --output (Join-Path $EvidenceDir "offline_default.json")
if ($LASTEXITCODE -ne 0) { throw 'Offline browser verification failed for default-label report.' }

python tools/verify_windows_bundle.py verify-offline-html `
    --html $Manifest.reports.custom.html `
    --browsers msedge chrome `
    --optional chrome `
    --label-mode custom `
    --pdf-dir $PdfDir `
    --output (Join-Path $EvidenceDir "offline_custom.json")
if ($LASTEXITCODE -ne 0) { throw 'Offline browser verification failed for custom-label report.' }

# 7. Stage a clean copy of the production distribution outside the repository for Task 59 launcher check
$CleanStage = Join-Path $env:TEMP "WorkflowTransferDashboard-verify-$GitShort"
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $CleanStage
Copy-Item -Recurse -Force $BundleDir $CleanStage

$Summary = [ordered]@{
    git_head = $GitHead
    git_short = $GitShort
    code_fingerprint = $Fingerprint
    windows_os = "$OsCaption ($OsVersion)"
    python = $PythonVersion
    bundle_dir = $BundleDir
    clean_stage_dir = $CleanStage
    evidence_dir = $EvidenceDir
    default_report_html = $Manifest.reports.default.html
    custom_report_html = $Manifest.reports.custom.html
    manual_checks_remaining = @(
        "Launch $CleanStage\WorkflowTransferDashboard.exe, start normal sign-in flow, confirm clean cancellation (Task 59).",
        "Open copied default HTML in Edge/Chrome, click Save PDF / Print, cancel real print dialog, confirm selections and controls restore, then print again.",
        "Run previous verified Windows distribution against a COPY of history SQLite to confirm rollback reads prior series intact (Task 60)."
    )
}
$Summary | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $EvidenceDir "windows_evidence.json")

Write-Host ""
Write-Host "=== Automated Windows verification PASSED ==="
Write-Host "Evidence written to: $EvidenceDir\windows_evidence.json"
Write-Host "Clean launcher copy staged at: $CleanStage\WorkflowTransferDashboard.exe"
Write-Host ""
Write-Host "Remaining manual GUI checks (see docs/windows-release-verification.md):"
foreach ($item in $Summary.manual_checks_remaining) {
    Write-Host "  - $item"
}
