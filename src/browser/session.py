import re

from playwright.sync_api import sync_playwright
from src.browser.browser_review import wait_for_user_close
from src.config import USER_DATA_DIR, WIN10_COMPAT, browser_profile
from src.services.error_log import redact


CHANNELS = {"chromium": "内置 Chromium", "chrome": "系统 Chrome", "msedge": "系统 Edge"}
_last_working = {}


def channels(system, preferred=None):
    order = ("chrome", "msedge", "chromium") if system else tuple(CHANNELS)
    first = preferred or _last_working.get(system)
    if first in order:
        order = (first,) + tuple(n for n in order if n != first)
    for name in order:
        yield name, {} if name == "chromium" else {"channel": name}


def launch_reason(exc):
    text = str(exc)
    reason = redact(text.partition("\n")[0])[:180]
    exit_code = re.search(r"process did exit: exitCode=(-?\d+)", text)
    if exit_code:
        reason += f"（退出码 {exit_code[1]}）"
    for token, label in (("ProcessSingleton", "浏览器资料目录锁冲突"),
                         ("profile is in use", "浏览器资料正在使用"),
                         ("Access is denied", "访问被拒绝"),
                         ("Executable doesn't exist", "浏览器程序缺失")):
        if token.lower() in text.lower():
            return f"{label}，{reason}"
    return reason


class BrowserSession:
    def open_browser(self, use_system_chrome):
        if self.storage_state_path:
            self.playwright = sync_playwright().start()
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            launch_options = {"headless": False, "args": launch_args, "timeout": 60_000}
            try:
                for channel, options in channels(use_system_chrome, getattr(self, "login_channel", None)):
                    self.check_stop()
                    try:
                        self.browser = self.playwright.chromium.launch(**launch_options, **options)
                        break
                    except Exception as exc:
                        self.log(f"{CHANNELS[channel]}并发启动失败：{launch_reason(exc)}")
                else:
                    raise RuntimeError("并发浏览器均启动失败，请查看启动日志")
                self.context = self.browser.new_context(
                    storage_state=self.storage_state_path,
                    viewport={"width": 1366, "height": 820},
                )
                self.page = self.context.new_page()
                self.page.set_default_timeout(10_000)
                self.log("已启动独立并发浏览器 Context。")
                return
            except Exception:
                self.cleanup_browser()
                raise
        self.playwright = sync_playwright().start()
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if WIN10_COMPAT:
            launch_args.extend([
                "--disable-gpu-compositing",
                "--disable-accelerated-2d-canvas",
                "--disable-accelerated-video-decode",
                "--disable-accelerated-mjpeg-decode",
                "--disable-quic",
                "--disable-features=CalculateNativeWinOcclusion,Vulkan,UseSkiaRenderer",
                "--use-gl=swiftshader",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
            ])
        else:
            launch_args.append("--disable-software-rasterizer")

        launch_options = {
            "headless": False,
            "args": launch_args,
            "viewport": {"width": 1366, "height": 820},
            "timeout": 60_000,
        }

        errors = []
        for channel, extra_options in channels(use_system_chrome):
            self.check_stop()
            name = CHANNELS[channel]
            try:
                profile = browser_profile(USER_DATA_DIR, channel)
                first_use = not profile.exists()
                profile.mkdir(parents=True, exist_ok=True)
                self.log(f"正在启动{name}...")
                self.context = self.playwright.chromium.launch_persistent_context(
                    str(profile),
                    **launch_options,
                    **extra_options,
                )
                self.log(f"已启动{name}。")
                if first_use:
                    self.log(f"{name}首次使用独立资料目录，如出现登录页请登录一次。")
                self.login_channel = _last_working[use_system_chrome] = channel
                break
            except Exception as exc:
                self.check_stop()
                message = launch_reason(exc)
                errors.append(f"{name}: {message}")
                self.log(f"{name}启动失败：{message}")
                self.context = None

        if self.context is None:
            raise RuntimeError("浏览器启动失败，请检查内置浏览器是否完整或安装 Chrome/Edge。" + "；".join(errors))

        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(10_000)

    def close_completed(self, account_id, page, more=False):
        if not self.auto_close:
            return
        self.budget_guards.clear()
        if page is None:
            return
        try:
            # 持久化浏览器关闭最后一页会退出，先为下一个账户预留一页。
            if more and len(self.context.pages) == 1:
                self.page = self.context.new_page()
                self.page.set_default_timeout(10_000)
                self.keep_browser_open = False
            if not page.is_closed():
                page.close()
            self.log(f"{account_id}：本账户处理结束，已关闭任务页，窗口剩余 {len(self.context.pages)} 页。")
        except Exception as exc:
            self.log(f"{account_id}：关页异常，批次结束时将统一清理。{exc}")

    def cleanup_browser(self):
        retain = self.keep_browser_open or self.active_seq is not None
        if retain and not self.close_boost_pages and self.context is not None and not self.stop_event.is_set():
            try:
                wait_for_user_close(self.context, self.log, self.budget_guards, self.stop_event)
            except Exception as exc:
                self.log(f"等待关窗时发生异常，继续清理任务浏览器：{exc}")
            self.keep_browser_open = False
        try:
            if self.context is not None:
                self.context.close()
        except Exception as exc:
            self.log(f"关闭浏览器上下文时出现异常：{exc}")
        finally:
            self.context = None
            self.page = None
        try:
            if self.browser is not None:
                self.browser.close()
        except Exception as exc:
            self.log(f"关闭并发浏览器时出现异常：{exc}")
        finally:
            self.browser = None
        try:
            if self.playwright is not None:
                self.playwright.stop()
        except Exception as exc:
            self.log(f"停止 Playwright 时出现异常：{exc}")
        finally:
            self.playwright = None
