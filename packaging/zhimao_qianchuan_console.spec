# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

root = Path.cwd()

a = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[
        (str(root / "web"), "web"),
        (str(root / "requirements.txt"), "."),
    ],
    hiddenimports=[
        "bottle_websocket",
        "gevent",
        "geventwebsocket",
        "playwright",
        "playwright.async_api",
        "playwright_stealth",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="zhimao_qianchuan_console",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="zhimao_qianchuan_console",
)
