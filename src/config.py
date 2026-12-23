"""运行路径和版本。更新子进程共用外层用户目录，浏览器内核取自本版。"""
import os
import sys
from pathlib import Path

APP_VERSION = "V3.0.0"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
for bundled_browsers_dir in (APP_DIR / "ms-playwright", APP_DIR / "_internal" / "ms-playwright"):
    if bundled_browsers_dir.exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(bundled_browsers_dir)
        break
WIN10_COMPAT = os.environ.get("OCEANENGINE_RPA_WIN10_COMPAT") == "1"
APP_PROFILE_NAME = "OceanEngineMaterialRPA-Win10" if WIN10_COMPAT else "OceanEngineMaterialRPA"
USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / APP_PROFILE_NAME / "浏览器登录资料"
MANAGE_URL_PREFIX = "https://ad.oceanengine.com/ad/web/std/manage?aadvid="

def data_root():
    if not FROZEN:
        return Path(os.getenv("JULIANG_TEST_HOME", APP_DIR))
    from src.services.lan_update import child_mode
    return APP_DIR.parent.parent if child_mode() else APP_DIR
