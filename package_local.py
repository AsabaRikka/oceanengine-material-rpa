"""本地构建入口。只调用现有工具链，不上传、不发布。"""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
import hashlib
import os
import subprocess
import sys
import re
import shutil
import tempfile

ROOT = Path(__file__).resolve().parent
VERSION = re.search(r'^APP_VERSION = "V([0-9.]+)"',
                    (ROOT/"oceanengine_rpa_desktop.py").read_text(encoding="utf8"),re.M)[1]
NAME = "OceanEngineMaterialRPA-v"+VERSION
MODULES = """account_import account_batches batch_editor all_videos boost_dates boost_flow boost_form boost_result browser_review
budget_limit console_tools control_tasks dashboard desktop_schedule desktop_view diagnostics error_log
lan_update login_recovery material_selection project_ops run_history schedule_manager task_panel ui_theme
windows_tray work_pool""".split()


def put(archive,name,content):
    item = ZipInfo(name,(2020,1,1,0,0,0))
    item.compress_type = ZIP_DEFLATED
    archive.writestr(item,content,compresslevel=5)


def normalize(path):
    target = path.with_suffix(".new")
    with ZipFile(path) as old, ZipFile(target,"x") as out:
        for name in sorted(old.namelist()):
            put(out,name,old.read(name))
    with ZipFile(target) as z:
        if z.testzip() is not None:
            raise RuntimeError("运行库压缩包已损坏")
    os.replace(target,path)


def validate(app):
    from PyInstaller.archive.readers import CArchiveReader
    exe = app/"OceanEngineMaterialRPA.exe"
    archive = CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz")
    missing = set(MODULES + ["psutil","openpyxl","PIL"])-archive.toc.keys()
    if missing:
        raise RuntimeError(f"缺少模块 {missing}")
    if "项目全素材起量" not in str(archive.extract("task_panel").co_consts) and not any(
            "项目全素材起量" in str(getattr(k,"co_consts",[])) for k in archive.extract("task_panel").co_consts):
        import marshal
        if "项目全素材起量".encode() not in marshal.dumps(archive.extract("task_panel")):
            raise RuntimeError("未找到项目全素材起量选项")
    if not (app/"_internal/ms-playwright/chromium-1208/chrome-win64/chrome.exe").is_file():
        raise RuntimeError("浏览器缺失")


def build():
    os.chdir(ROOT)
    work = ROOT/".tmp"
    work.mkdir(exist_ok=True)
    os.environ.update(TEMP=str(work),TMP=str(work),PYINSTALLER_CONFIG_DIR=str(work/"pyinstaller"),
                      PYTHONHASHSEED="0",PYTHONUTF8="1",PLAYWRIGHT_BROWSERS_PATH=str(ROOT/"ms-playwright"))
    dst=ROOT/"dist"
    app=dst/NAME
    if any(p.exists() for p in (app,dst/(NAME+".zip"),dst/(NAME+"-source.zip"))):
        raise FileExistsError("已有同版交付物，请另行保存后再构建")
    doc=Path("docs")/f"V{VERSION}使用说明.md"
    sources=[Path(m+".py") for m in MODULES+["build_release","package_local","publish_release",
             "update_server","stress_videos","oceanengine_rpa_desktop","oceanengine_rpa_desktop_win10"]]
    sources += [Path(x+".py") for x in """test_account_batches test_advisor_guide test_all_videos test_boost_flow test_boost_options test_boost_paging test_boost_result test_boost_review test_budget_limit test_control_tasks test_lan_update test_runtime_delta test_local_release test_login_recovery test_material_selection test_schedule""".split()]
    sources += [doc,Path("docs/LAN发布说明.md"),Path("OceanEngineMaterialRPA-release.spec"),Path("启动素材起量RPA.bat")]
    snapshot={f:f.read_bytes() for f in sources}
    for f,content in snapshot.items():
        if re.search(rb'(?i)(?:password|access_token|secret_key|api_key)\s*=\s*["\x27][^"\x27]{8,}',content):
            raise ValueError(f)
    subprocess.run([sys.executable,"-m","PyInstaller","--log-level","WARN","OceanEngineMaterialRPA-release.spec"],check=True)
    normalize(app/"_internal/base_library.zip")
    validate(app)
    if any(f.read_bytes()!=snapshot[f] for f in sources):
        raise RuntimeError("构建期间源码发生变化")
    shutil.copyfile(doc,app/doc.name)
    for suffix,paths in [("-source",sources),("",sorted(p for p in app.rglob("*") if p.is_file()))]:
        dst_zip=dst/(NAME+suffix+".zip")
        with ZipFile(dst_zip,"x") as out:
            for path in paths:
                if {'.env','.auth','.git','logs','local_data','Cookies','Local State','.updates'}.intersection(path.parts):
                    raise RuntimeError(path)
                name=NAME+suffix+"/"+path.as_posix() if suffix else path.relative_to(dst).as_posix()
                put(out,name,path.read_bytes())
        with ZipFile(dst_zip) as z:
            if z.testzip() is not None:
                raise RuntimeError(dst_zip)
            if suffix and any(z.read(NAME+suffix+"/"+f.as_posix())!=content for f,content in snapshot.items()):
                raise RuntimeError("源码包不一致")
        with dst_zip.open("rb") as src:
            print(dst_zip.name,dst_zip.stat().st_size,hashlib.file_digest(src,"sha256").hexdigest())


if __name__=="__main__":
    build()
