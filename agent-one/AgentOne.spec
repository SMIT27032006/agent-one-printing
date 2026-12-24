# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for standalone AgentOne.exe (zero external Python required).
# NEVER bundles agent_config.json, tokens, logs, backups, or .env files!

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hidden_imports = [
    "keyring.backends.Windows",
    "win32timezone",
    "PIL._imaging",
    "reportlab.graphics",
    "reportlab.pdfbase._fontdata_enc_winansi",
    "reportlab.pdfbase._fontdata_enc_standard",
    "reportlab.pdfbase._fontdata_widths_courier",
    "reportlab.pdfbase._fontdata_widths_helvetica",
]
hidden_imports += collect_submodules("keyring.backends")
hidden_imports += collect_submodules("agent_one")

datas = collect_data_files("certifi")
datas += [
    ("configs/agent_config.development.example.json", "configs"),
    ("configs/agent_config.testing.example.json", "configs"),
    ("configs/agent_config.production.example.json", "configs"),
]

a = Analysis(
    ["agent_one_main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AgentOne",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AgentOne",
)
