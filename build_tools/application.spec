# -*- mode: python ; coding: utf-8 -*-
"""Сборка Windows x64 в dist/SWXmlEditor. Запускается через PyInstaller."""

from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import PySide6
from PyInstaller.utils.win32 import versioninfo as win


root = Path(SPECPATH).parent
assets = root / "assets"
form = root / "form.ui"
name = "SWXmlEditor"

if sys.platform != "win32" or sys.maxsize <= 2**32:
    raise SystemExit("Для этой сборки нужен Python x64 под Windows.")

# Одна версия для строки в окне, свойств обоих EXE и списка программ Windows.
label = ET.parse(form).findtext(".//widget[@name='versionLabel']/property[@name='text']/string")
version = (label or "").removeprefix("Version ").strip()
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
    raise SystemExit("В form.ui укажите versionLabel в формате Version 1.0.0")
numbers = tuple(map(int, version.split("."))) + (0,)
info = {
    "CompanyName": "Vortex845",
    "FileDescription": "Stormworks XML Editor",
    "FileVersion": version,
    "InternalName": name,
    "OriginalFilename": name + ".exe",
    "ProductName": "SW XML Editor",
    "ProductVersion": version,
}
metadata = win.VSVersionInfo(
    ffi=win.FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        win.StringFileInfo([win.StringTable("040904B0", [
            win.StringStruct(key, value) for key, value in info.items()
        ])]),
        win.VarFileInfo([win.VarStruct("Translation", [0x0409, 1200])]),
    ],
)

# Не создаём form_ui.py в исходниках и не включаем инструменты Qt Designer в EXE.
uic = Path(PySide6.__file__).parent / "uic.exe"
subprocess.run([uic, "-g", "python", form, "-o", Path(workpath) / "form_ui.py"], check=True)

data = [(str(assets / folder), "assets/" + folder) for folder in ("icons", "images", "styles")]
data += [(str(assets / "fonts" / f"Inter_18pt-{weight}.ttf"), "assets/fonts")
         for weight in ("Regular", "SemiBold")]
data += [(str(assets / "shaders" / f"vehicle.{stage}.qsb"), "assets/shaders")
         for stage in ("vert", "frag")]
data.append((str(root / "License"), "."))
analysis = Analysis(
    [str(root / "mainwindow.py")],
    pathex=[str(root), workpath],
    binaries=[(str(assets / "native" / "depth_win64.dll"), "assets/native")],
    datas=data,
    hiddenimports=["PySide6.QtSvg"],
    excludes=["PySide6.QtUiTools"],
)
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    exclude_binaries=True, name=name, console=False, upx=False,
    icon=str(assets / "icons" / "app_icon.ico"), version=metadata,
)
app = COLLECT(exe, analysis.binaries, analysis.datas, name=name, upx=False)
