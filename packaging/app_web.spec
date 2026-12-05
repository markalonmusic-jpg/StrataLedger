# -*- mode: python ; coding: utf-8 -*-
# The webview skeleton build (3.1-B): pyinstaller --noconfirm --distpath <out>\dist --workpath <out>\build
#     packaging\app_web.spec
# Run from the repo root. Onedir, windowed. pywebview's own PyInstaller hook adds the WebView2 DLLs.
# The pages and the schema baselines go in as data, at the paths config.RESOURCE_DIR expects. The tests package
# (and with it the test-only HTTP adapter) is excluded and never added as data (static rule 6,
# tests/test_static_api.py).
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))

a = Analysis(
    [os.path.join(ROOT, 'app_web.pyw')],
    pathex=[ROOT],
    binaries=[],
    datas=[
        (os.path.join(ROOT, 'app', 'web'), os.path.join('app', 'web')),
        (os.path.join(ROOT, 'migrations'), 'migrations'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tests', 'pytest', 'customtkinter', 'tkinter', '_tkinter', 'pdfplumber', 'pypdfium2', 'pdfminer'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MelaraWeb',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ROOT, 'StrataLedger_Icon.ico'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='MelaraWeb',
)
