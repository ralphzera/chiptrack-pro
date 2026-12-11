# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("app")
    + collect_submodules("sqlalchemy")
    + ["bcrypt", "jwt", "multipart", "python_multipart", "email.mime.multipart"]
)

a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=[("static", "static")],
    hiddenimports=hidden,
    excludes=["pytest", "httpx", "tkinter", "matplotlib", "numpy", "pandas", "PIL"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ChipTrackPro",
    console=True,
    upx=False,
    runtime_tmpdir=None,
)
