# -*- mode: python ; coding: utf-8 -*-
"""Trimmed PyInstaller spec for the Windows WorkflowTransferDashboard bundle.

Keeps Playwright sync_api + driver and Plotly chart/HTML runtime assets while
excluding unused JupyterLab extensions (labextension, widgetbundle.js), unused
Plotly submodules (express, figure_factory, matplotlylib), playwright.async_api,
and test packages.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).parent  # noqa: F821 - injected by PyInstaller

sys.path.insert(0, str(ROOT))
from tools.verify_windows_bundle import prepare_packaging_assets  # noqa: E402

script_assets, app_datas = prepare_packaging_assets(ROOT)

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


a = Analysis(  # noqa: F821 - injected by PyInstaller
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
        "xdist",
        "execnet",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)  # noqa: F821 - injected by PyInstaller

exe = EXE(  # noqa: F821 - injected by PyInstaller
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

coll = COLLECT(  # noqa: F821 - injected by PyInstaller
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="WorkflowTransferDashboard",
)
