# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir build specification for Aceno (Linux & Windows)."""

from __future__ import annotations

from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_all

ROOT_DIR = Path(SPECPATH).resolve().parent
MODEL_FILE = ROOT_DIR / "models" / "hand_landmarker.task"
STATIC_DIR = ROOT_DIR / "src" / "ui" / "web" / "static"
ICON_FILE = ROOT_DIR / "assets" / "aceno-logo.ico"

if not MODEL_FILE.is_file() or MODEL_FILE.stat().st_size == 0:
    raise SystemExit(
        f"Bundled model missing at {MODEL_FILE}. "
        "Run `python scripts/download_model.py` before running PyInstaller."
    )

mp_datas, mp_binaries, mp_hiddenimports = collect_all("mediapipe")

datas = [
    (str(STATIC_DIR), "src/ui/web/static"),
    (str(MODEL_FILE), "models"),
    *mp_datas,
]
binaries = [*mp_binaries]

hiddenimports = [
    *mp_hiddenimports,
    "src.actions.backends.linux",
    "src.actions.backends.linux.audio",
    "src.actions.backends.linux.brightness",
    "src.actions.backends.linux.microphone",
    "src.actions.backends.linux.providers",
    "src.actions.backends.linux.windows",
    "src.actions.backends.windows",
    "src.actions.backends.windows.audio",
    "src.actions.backends.windows.brightness",
    "src.actions.backends.windows.microphone",
    "src.actions.backends.windows.win32_input",
    "src.actions.backends.windows.windows",
]

if sys.platform == "win32":
    hiddenimports.extend(
        [
            "pycaw",
            "pycaw.pycaw",
            "comtypes",
            "comtypes.stream",
            "screen_brightness_control",
        ]
    )

a = Analysis(
    [str(ROOT_DIR / "main.py")],
    pathex=[str(ROOT_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter", "matplotlib.tests"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="aceno",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon=str(ICON_FILE) if sys.platform == "win32" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="aceno",
)
