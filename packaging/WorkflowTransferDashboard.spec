# -*- mode: python ; coding: utf-8 -*-
"""Trimmed PyInstaller spec for the Windows WorkflowTransferDashboard bundle.

Keeps Playwright sync_api + driver and Plotly chart/HTML runtime assets while
excluding unused JupyterLab extensions (labextension, widgetbundle.js), unused
Plotly submodules (express, figure_factory, matplotlylib), playwright.async_api,
and test packages.
"""

import ast
from pathlib import Path, PurePosixPath

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).parent

pw_datas, pw_binaries, pw_hidden = collect_all("playwright")
pw_datas = [
    item for item in pw_datas if "async_api" not in str(item[0]).replace("\\", "/")
]
pw_hidden = [
    name for name in pw_hidden if not name.startswith("playwright.async_api")
]

plotly_datas = collect_data_files(
    "plotly",
    excludes=[
        "**/labextension/**",
        "**/widgetbundle.js",
        "**/widgetbundle.js.map",
        "**/tests/**",
    ],
)
plotly_hidden = collect_submodules(
    "plotly",
    filter=lambda name: not name.startswith(
        (
            "plotly.express",
            "plotly.figure_factory",
            "plotly.matplotlylib",
            "plotly.tests",
            "plotly.data",
        )
    ),
)

metadata_datas = []
for package in ("playwright", "requests", "pandas", "plotly", "openpyxl"):
    metadata_datas += copy_metadata(package)

def _read_script_assets(path: Path) -> tuple[str, ...]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        target = None
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target, value = node.targets[0].id, node.value
        if target == "SCRIPT_ASSETS" and value is not None:
            items = ast.literal_eval(value)
            if isinstance(items, tuple) and all(isinstance(item, str) for item in items):
                return items
    raise RuntimeError(f"Could not read SCRIPT_ASSETS from {path}")


script_assets = _read_script_assets(ROOT / "workflow_dashboard" / "dashboard_assets.py")
app_datas = [
    (str(ROOT / "workflow_dashboard" / "styles.css"), "workflow_dashboard"),
    (
        str(ROOT / "workflow_dashboard" / "desktop_settings.toml.example"),
        "workflow_dashboard",
    ),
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
    [str(ROOT / "desktop_launcher.py")],
    pathex=[str(ROOT)],
    binaries=pw_binaries,
    datas=pw_datas + plotly_datas + metadata_datas + app_datas,
    hiddenimports=pw_hidden + plotly_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "playwright.async_api",
        "plotly.express",
        "plotly.figure_factory",
        "plotly.matplotlylib",
        "pytest",
        "_pytest",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WorkflowTransferDashboard",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="WorkflowTransferDashboard",
)
