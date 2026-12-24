"""运行路径和版本。更新子进程共用外层用户目录，浏览器内核取自本版。"""
import os
import sys
from pathlib import Path

APP_VERSION = "V3.2.1"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
def source_browser(root):
    current = root / "runtime" / "browser"
    legacy = root / "ms-playwright"
    return legacy if not current.exists() and legacy.is_dir() else current


browser_dirs = ((APP_DIR / "ms-playwright", APP_DIR / "_internal" / "ms-playwright")
                if FROZEN else (source_browser(APP_DIR),))
for bundled_browsers_dir in browser_dirs:
    if bundled_browsers_dir.exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(bundled_browsers_dir)
        break
WIN10_COMPAT = os.environ.get("OCEANENGINE_RPA_WIN10_COMPAT") == "1"
APP_PROFILE_NAME = "OceanEngineMaterialRPA-Win10" if WIN10_COMPAT else "OceanEngineMaterialRPA"
USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / APP_PROFILE_NAME / "浏览器登录资料"
MANAGE_URL_PREFIX = "https://ad.oceanengine.com/ad/web/std/manage?aadvid="


def browser_profile(legacy, channel):
    # 保留原 Chrome 登录目录。其他内核分别维护自己的资料，避免降级打开。
    suffix = {"chrome": "", "chromium": "-Chromium", "msedge": "-Edge"}[channel]
    return legacy.with_name(legacy.name + suffix)


def data_root():
    if not FROZEN:
        return Path(os.getenv("JULIANG_TEST_HOME", APP_DIR))
    from src.services.lan_update import child_mode
    return APP_DIR.parent.parent if child_mode() else APP_DIR


def history_dir(root):
    legacy = root / "local_data"
    if FROZEN or root != APP_DIR or os.getenv("JULIANG_TEST_HOME"):
        return legacy
    current = root / "runtime" / "data"
    return legacy if not current.exists() and legacy.is_dir() else current
