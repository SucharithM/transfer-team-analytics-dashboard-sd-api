# -*- mode: python ; coding: utf-8 -*-
"""Test-only PyInstaller spec for the frozen synthetic fixture smoke runner."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821 - injected by PyInstaller

sys.path.insert(0, str(ROOT))
from tools.verify_windows_bundle import prepare_packaging_assets  # noqa: E402

script_assets, app_datas = prepare_packaging_assets(ROOT)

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


a = Analysis(  # noqa: F821 - injected by PyInstaller
    [str(ROOT / "tools" / "verify_windows_bundle.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=plotly_datas + metadata_datas + app_datas,
    hiddenimports=plotly_hidden + ["tools.synthetic_preview"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["playwright", "pytest", "_pytest", "xdist", "execnet"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821 - injected by PyInstaller
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FrozenFixtureSmoke", console=True)  # noqa: F821 - injected by PyInstaller
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FrozenFixtureSmoke")  # noqa: F821 - injected by PyInstaller
