# Run on Windows from a Python virtual environment.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not $IsWindows -and $env:OS -ne 'Windows_NT') { throw 'Build this executable on Windows.' }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'Git is required for the publication-check tests. Install Git for Windows with command-line access, or add its cmd folder to this session''s PATH, then rerun the build.'
}
python -m pip install -r requirements-bootstrap.txt
if ($LASTEXITCODE -ne 0) { throw 'Installer update failed.' }
python -m pip install -r requirements-dev.txt -r packaging/requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
# Avoid stale permissions in Windows' shared pytest temp root.
New-Item -ItemType Directory -Force -Path build | Out-Null
$previousDashboardBrowser = $env:DASHBOARD_PDF_BROWSER
try {
    $env:DASHBOARD_PDF_BROWSER = 'msedge'
    python -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); browser = p.chromium.launch(channel='msedge'); browser.close(); p.stop()"
    if ($LASTEXITCODE -ne 0) { throw 'Edge could not launch for release verification. Install Microsoft Edge and permit browser automation, then rerun. No executable will be built.' }
    python -m pytest -q --basetemp=build/pytest-temp
    if ($LASTEXITCODE -ne 0) { throw 'Release tests, including Edge browser checks, failed; no executable will be built.' }
}
finally {
    if ($null -eq $previousDashboardBrowser) {
        Remove-Item Env:DASHBOARD_PDF_BROWSER -ErrorAction SilentlyContinue
    }
    else {
        $env:DASHBOARD_PDF_BROWSER = $previousDashboardBrowser
    }
}
python -m workflow_dashboard.build_identity --output build/build_identity.json
if ($LASTEXITCODE -ne 0) { throw 'Build identity generation failed.' }
# Keep dependencies beside the executable instead of extracting them on every launch.
python -m PyInstaller --noconfirm --clean --onedir --windowed --name WorkflowTransferDashboard --collect-all playwright --collect-all plotly --add-data 'workflow_dashboard/styles.css;workflow_dashboard' --add-data 'workflow_dashboard/desktop_settings.toml.example;workflow_dashboard' --add-data 'build/build_identity.json;workflow_dashboard' desktop_launcher.py
if ($LASTEXITCODE -ne 0) { throw 'Windows build failed.' }
Write-Host 'Built dist/WorkflowTransferDashboard/WorkflowTransferDashboard.exe. Distribute the entire WorkflowTransferDashboard folder, including _internal.'
