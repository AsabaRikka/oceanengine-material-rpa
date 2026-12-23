# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import re
from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct,
)

root = Path(SPECPATH).parent
entry = root / "scripts" / "oceanengine_rpa_desktop.py"
version = re.search(r'^APP_VERSION = "V([0-9.]+)"', (root / "src/config.py").read_text(encoding="utf-8-sig"), re.M)[1]
parts = tuple(map(int, version.split("."))) + (0,)
name = "OceanEngineMaterialRPA"
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=parts, prodvers=parts, fileType=1),
    kids=[
        StringFileInfo([StringTable("080404B0", [
            StringStruct("FileDescription", "巨量引擎素材起量 RPA"),
            StringStruct("ProductName", name),
            StringStruct("FileVersion", version),
            StringStruct("ProductVersion", version),
            StringStruct("OriginalFilename", name + ".exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [2052, 1200])]),
    ],
)
browser_root = root / "runtime" / "browser"
if not browser_root.exists():
    browser_root = root / "ms-playwright"
browser = browser_root / "chromium-1208"
if not (browser / "chrome-win64" / "chrome.exe").is_file():
    raise FileNotFoundError(browser)
datas, binaries, hiddenimports = collect_all("playwright")
datas.append((str(browser), "ms-playwright/" + browser.name))
a = Analysis([str(entry)], pathex=[str(root)], binaries=binaries,
             datas=datas, hiddenimports=hiddenimports, excludes=["numpy","pandas","matplotlib","scipy","lxml","IPython","torch","pytest"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, version=info,
          debug=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name=f"{name}-v{version}")
