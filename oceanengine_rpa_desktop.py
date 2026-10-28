import queue
import re
import os
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, X, BooleanVar, StringVar, Tk, Text
from tkinter import filedialog, messagebox, ttk

def get_app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = get_app_dir()
for bundled_browsers_dir in (APP_DIR / "ms-playwright", APP_DIR / "_internal" / "ms-playwright"):
    if bundled_browsers_dir.exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(bundled_browsers_dir)
        break

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


APP_VERSION = "V2.1.1"
WIN10_COMPAT = os.environ.get("OCEANENGINE_RPA_WIN10_COMPAT") == "1"
APP_PROFILE_NAME = "OceanEngineMaterialRPA-Win10" if WIN10_COMPAT else "OceanEngineMaterialRPA"
USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / APP_PROFILE_NAME / "浏览器登录资料"
MANAGE_URL_PREFIX = "https://ad.oceanengine.com/ad/web/std/manage?aadvid="


class SkipAccount(Exception):
    pass


class OceanEngineRPA:
    def __init__(self, ui_queue, stop_event):
        self.ui_queue = ui_queue
        self.stop_event = stop_event
        self.playwright = None
        self.context = None
        self.page = None
        self.keep_browser_open = False
        self.abort_requested = False
        self.active_seq = None
        self.total_accounts = 0

    def emit(self, kind, payload):
        self.ui_queue.put((kind, payload))

    def log(self, message):
        self.emit("log", message)

    def status(self, account_id, status, step="", elapsed="", note=""):
        self.emit(
            "status",
            {
                "account_id": account_id,
                "seq": self.active_seq,
                "total": self.total_accounts,
                "status": status,
                "step": step,
                "elapsed": elapsed,
                "note": note,
            },
        )

    @contextmanager
    def timed_step(self, account_id, step_name):
        started_at = time.perf_counter()
        self.status(account_id, "执行中", step_name)
        self.log(f"{account_id}：{step_name}...")
        try:
            yield
        except SkipAccount:
            raise
        except Exception as exc:
            elapsed = self.format_elapsed(time.perf_counter() - started_at)
            self.status(account_id, "失败", step_name, elapsed, str(exc))
            self.log(f"{account_id}：{step_name}失败，耗时 {elapsed}，原因：{exc}")
            raise
        else:
            elapsed = self.format_elapsed(time.perf_counter() - started_at)
            self.status(account_id, "执行中", step_name, elapsed, "完成")
            self.log(f"{account_id}：{step_name}完成，耗时 {elapsed}")

    def run(self, account_ids, budget, duration, use_system_chrome, allow_submit, enable_boost_strength):
        summary = {"success": 0, "skip": 0, "fail": 0, "stopped": 0, "failed_accounts": [], "skipped_accounts": []}
        try:
            self.open_browser(use_system_chrome)
            self.total_accounts = len(account_ids)
            for index, account_id in enumerate(account_ids, 1):
                self.active_seq = index
                if self.stop_event.is_set():
                    self.status(account_id, "已停止", "停止执行", note="用户停止")
                    summary["stopped"] += 1
                    break
                try:
                    self.process_account(account_id, budget, duration, allow_submit, enable_boost_strength)
                    summary["success"] += 1
                except SkipAccount as exc:
                    self.status(account_id, "已跳过", "跳过账户", note=str(exc))
                    self.log(f"{account_id}：已跳过，原因：{exc}")
                    summary["skip"] += 1
                    summary["skipped_accounts"].append(account_id)
                except Exception as exc:
                    if self.stop_event.is_set():
                        self.status(account_id, "已停止", "停止执行", note="用户停止")
                        summary["stopped"] += 1
                        break
                    message = str(exc).splitlines()[0]
                    self.status(account_id, "失败", "账户处理失败", note=message)
                    self.log(f"{account_id}：执行失败，已记录并继续下一个账户。原因：{exc}")
                    summary["fail"] += 1
                    summary["failed_accounts"].append(account_id)
            self.log(
                "全部账户处理流程结束。"
                f"成功 {summary['success']} 个，跳过 {summary['skip']} 个，失败 {summary['fail']} 个。"
            )
        except Exception:
            self.log("执行异常：\n" + traceback.format_exc())
        finally:
            self.emit("summary", summary)
            self.cleanup_browser()
            self.emit("finished", None)

    def run_roi(self, account_ids, roi_value, use_system_chrome, allow_submit):
        summary = {"success": 0, "skip": 0, "fail": 0, "stopped": 0, "failed_accounts": [], "skipped_accounts": []}
        try:
            self.open_browser(use_system_chrome)
            self.total_accounts = len(account_ids)
            for index, account_id in enumerate(account_ids, 1):
                self.active_seq = index
                if self.stop_event.is_set():
                    self.status(account_id, "已停止", "停止执行", note="用户停止")
                    summary["stopped"] += 1
                    break
                try:
                    self.process_roi_account(account_id, roi_value, allow_submit)
                    summary["success"] += 1
                except SkipAccount as exc:
                    self.status(account_id, "已跳过", "跳过账户", note=str(exc))
                    self.log(f"{account_id}：ROI 修改流程已跳过，原因：{exc}")
                    summary["skip"] += 1
                    summary["skipped_accounts"].append(account_id)
                except Exception as exc:
                    if self.stop_event.is_set():
                        self.status(account_id, "已停止", "停止执行", note="用户停止")
                        summary["stopped"] += 1
                        break
                    message = str(exc).splitlines()[0]
                    self.status(account_id, "失败", "ROI 修改失败", note=message)
                    self.log(f"{account_id}：ROI 修改失败，已记录并继续下一个账户。原因：{exc}")
                    summary["fail"] += 1
                    summary["failed_accounts"].append(account_id)
            self.log(
                "批量修改 ROI 系数流程结束。"
                f"成功 {summary['success']} 个，跳过 {summary['skip']} 个，失败 {summary['fail']} 个。"
            )
        except Exception:
            self.log("执行异常：\n" + traceback.format_exc())
        finally:
            self.emit("summary", summary)
            self.cleanup_browser()
            self.emit("finished", None)

    def run_delete_projects(self, account_ids, use_system_chrome, allow_confirm_delete):
        summary = {"success": 0, "skip": 0, "fail": 0, "stopped": 0, "failed_accounts": [], "skipped_accounts": []}
        try:
            self.open_browser(use_system_chrome)
            self.total_accounts = len(account_ids)
            for index, account_id in enumerate(account_ids, 1):
                self.active_seq = index
                if self.stop_event.is_set():
                    self.status(account_id, "已停止", "停止执行", note="用户停止")
                    summary["stopped"] += 1
                    break
                try:
                    self.process_delete_project_account(account_id, allow_confirm_delete)
                    summary["success"] += 1
                except SkipAccount as exc:
                    self.status(account_id, "已跳过", "跳过账户", note=str(exc))
                    self.log(f"{account_id}：删除项目流程已跳过，原因：{exc}")
                    summary["skip"] += 1
                    summary["skipped_accounts"].append(account_id)
                except Exception as exc:
                    if self.stop_event.is_set():
                        self.status(account_id, "已停止", "停止执行", note="用户停止")
                        summary["stopped"] += 1
                        break
                    message = str(exc).splitlines()[0]
                    self.status(account_id, "失败", "删除项目失败", note=message)
                    self.log(f"{account_id}：删除项目失败，已记录并继续下一个账户。原因：{exc}")
                    summary["fail"] += 1
                    summary["failed_accounts"].append(account_id)
            self.log(
                "批量删除项目流程结束。"
                f"成功 {summary['success']} 个，跳过 {summary['skip']} 个，失败 {summary['fail']} 个。"
            )
        except Exception:
            self.log("执行异常：\n" + traceback.format_exc())
        finally:
            self.emit("summary", summary)
            self.cleanup_browser()
            self.emit("finished", None)

    def open_browser(self, use_system_chrome):
        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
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
        launch_plan = []
        if use_system_chrome:
            launch_plan.extend([
                ("系统 Chrome", {"channel": "chrome"}),
                ("系统 Edge", {"channel": "msedge"}),
                ("内置 Chromium", {}),
            ])
        else:
            launch_plan.extend([
                ("内置 Chromium", {}),
                ("系统 Chrome", {"channel": "chrome"}),
                ("系统 Edge", {"channel": "msedge"}),
            ])

        for name, extra_options in launch_plan:
            try:
                self.log(f"正在启动{name}...")
                self.context = self.playwright.chromium.launch_persistent_context(
                    str(USER_DATA_DIR),
                    **launch_options,
                    **extra_options,
                )
                self.log(f"已启动{name}。")
                break
            except Exception as exc:
                message = str(exc).splitlines()[0]
                errors.append(f"{name}: {message}")
                self.log(f"{name}启动失败：{message}")
                self.context = None

        if self.context is None:
            raise RuntimeError("浏览器启动失败，请检查内置浏览器是否完整或安装 Chrome/Edge。" + "；".join(errors))

        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(10_000)

    def process_account(self, account_id, budget, duration, allow_submit, enable_boost_strength):
        self.status(account_id, "执行中", "准备开始")

        with self.timed_step(account_id, "打开账户链接"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=60_000)

        with self.timed_step(account_id, "等待页面加载/登录"):
            if not self.open_and_wait_for_manage_page(account_id):
                raise SkipAccount("页面已加载，但该账户没有素材起量按钮")

        with self.timed_step(account_id, "打开素材起量菜单"):
            self.open_material_scale_menu()

        with self.timed_step(account_id, "检查新建任务是否可点"):
            item = self.find_new_task_menu_item()
            if item is None:
                raise RuntimeError("没有找到“新建任务”菜单项")
            if self.is_disabled_menu_item(item):
                raise SkipAccount("新建任务为灰色")

        with self.timed_step(account_id, "点击新建任务"):
            item = self.find_new_task_menu_item()
            if item is None or self.is_disabled_menu_item(item):
                raise RuntimeError("新建任务不存在或不可点击")
            item.click(force=True)
            self.wait_for_visible_text("新建素材起量调控任务", timeout_ms=15_000)

        with self.timed_step(account_id, "选择全部素材"):
            self.select_all_materials(timeout_ms=15_000)

        with self.timed_step(account_id, f"填写起量预算 {budget}"):
            self.fill_input_after_label("起量预算", budget)

        with self.timed_step(account_id, f"填写调控时长 {duration}"):
            self.fill_input_after_label("调控时长", duration)

        if enable_boost_strength:
            with self.timed_step(account_id, "开启提高起量力度"):
                self.enable_boost_strength_switch()

        if not allow_submit:
            self.status(account_id, "测试完成", "已填表，未提交", note="未勾选提交开关")
            self.log(f"{account_id}：测试模式已填好表单，未点击“确定”。")
            return True

        with self.timed_step(account_id, "点击确定并等待结果"):
            self.click_confirm_button()
            self.wait_for_submit_result()

        self.status(account_id, "已完成", "账户处理完成", note="任务已提交")
        self.log(f"{account_id}：处理完成。")
        return True

    def process_roi_account(self, account_id, roi_value, allow_submit):
        self.status(account_id, "执行中", "准备修改 ROI")

        with self.timed_step(account_id, "打开账户链接"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=60_000)

        with self.timed_step(account_id, "等待页面加载/登录"):
            self.open_and_wait_for_interactive_manage_page(account_id)

        with self.timed_step(account_id, "打开 ROI 系数编辑"):
            self.click_roi_edit_button(account_id)

        with self.timed_step(account_id, f"填写 ROI 系数 {roi_value}"):
            self.fill_roi_value(roi_value)

        if allow_submit:
            with self.timed_step(account_id, "点击确定"):
                self.click_confirm_button()
                self.wait_for_roi_submit_result()
        else:
            self.keep_browser_open = True
            self.status(account_id, "已完成", "测试到 ROI 填表完成", note="未勾选提交，已保留浏览器窗口")
            self.log(f"{account_id}：ROI 系数已填入但未提交；如需真实修改，请勾选提交开关后重新执行。")
            return True

        self.status(account_id, "已完成", "ROI 系数修改完成", note=f"ROI={roi_value}")
        self.log(f"{account_id}：ROI 系数修改完成。")
        return True

    def process_delete_project_account(self, account_id, allow_confirm_delete):
        self.status(account_id, "执行中", "准备删除项目")

        with self.timed_step(account_id, "打开账户链接"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=60_000)

        with self.timed_step(account_id, "等待页面加载/登录"):
            self.open_and_wait_for_interactive_manage_page(account_id)

        with self.timed_step(account_id, "选中第一个项目"):
            checkbox = self.find_first_project_checkbox()
            if checkbox is None:
                raise SkipAccount("当前账户没有可删除项目")
            checkbox.scroll_into_view_if_needed(timeout=3_000)
            if not self.is_checkbox_checked(checkbox):
                checkbox.click(timeout=3_000, force=True)
            self.wait_for_delete_project_button(timeout_ms=5_000)

        with self.timed_step(account_id, "点击删除"):
            delete_button = self.find_delete_project_button()
            if delete_button is None:
                raise RuntimeError("找不到项目列表上方的“删除”按钮")
            if self.is_disabled_button(delete_button):
                raise RuntimeError("“删除”按钮不可点击")
            delete_button.click(timeout=3_000, force=True)
            self.wait_for_delete_confirm_dialog(timeout_ms=8_000)

        if not allow_confirm_delete:
            self.keep_browser_open = True
            self.status(account_id, "测试完成", "已到删除确认弹窗", note="未勾选确认删除，未点击最终确定")
            self.log(f"{account_id}：测试模式已打开删除确认弹窗，未点击“确定”。")
            return True

        with self.timed_step(account_id, "确认删除项目"):
            confirm_button = self.find_delete_confirm_button()
            if confirm_button is None:
                raise RuntimeError("找不到删除确认弹窗里的“确定”按钮")
            confirm_button.click(timeout=3_000, force=True)
            self.wait_for_delete_result()

        self.status(account_id, "已完成", "项目删除完成", note="已确认删除")
        self.log(f"{account_id}：项目删除完成。")
        return True

    def open_and_wait_for_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                return self.wait_for_manage_page_ready(load_timeout_seconds=20)
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=60_000)
                    continue
                raise RuntimeError("界面加载超时")
        return False

    def open_and_wait_for_interactive_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                self.wait_for_manage_page_interactive(load_timeout_seconds=20)
                return
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=60_000)
                    continue
                raise RuntimeError("界面加载超时")

    def wait_for_manage_page_interactive(self, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        login_deadline = time.time() + 300
        loading_started_at = None
        stable_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.close_activation_time_modal():
                loading_started_at = None
                stable_started_at = None
                time.sleep(0.5)
                continue
            manage_loaded = self.is_manage_page_loaded()
            page_loading = self.is_page_still_loading()
            if manage_loaded and page_loading:
                stable_started_at = None
                if loading_started_at is None:
                    loading_started_at = time.time()
                    self.log("页面仍在加载中，等待加载完成...")
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    raise TimeoutError("界面加载超时")
                time.sleep(1)
                continue
            if manage_loaded:
                loading_started_at = None
                if stable_started_at is None:
                    stable_started_at = time.time()
                elif time.time() - stable_started_at >= 1:
                    return
            time.sleep(1)
        raise RuntimeError("等待页面加载超时：5 分钟内没有进入投放管理页面")

    def wait_for_manage_page_ready(self, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        login_deadline = time.time() + 300
        page_ready_at = None
        loading_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.close_activation_time_modal():
                page_ready_at = None
                loading_started_at = None
                time.sleep(0.5)
                continue
            manage_loaded = self.is_manage_page_loaded()
            page_loading = self.is_page_still_loading()
            if manage_loaded and page_loading:
                if loading_started_at is None:
                    loading_started_at = time.time()
                    self.log("页面仍在加载中，等待加载完成...")
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    raise TimeoutError("界面加载超时")
                time.sleep(1)
                continue
            if manage_loaded:
                loading_started_at = None
                if self.find_material_scale_button(quiet=True):
                    return True
                if self.has_project_table_finished_loading():
                    if page_ready_at is None:
                        page_ready_at = time.time()
                        self.log("页面已加载完成，正在检查是否存在素材起量按钮...")
                    elif time.time() - page_ready_at >= 3:
                        self.close_activation_time_modal()
                        return False
            time.sleep(1)
        raise RuntimeError("等待页面加载超时：5 分钟内没有进入投放管理页面")

    def close_activation_time_modal(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const text = document.body ? normalize(document.body.innerText || '') : '';
          if (!text.includes('激活时间窗')) return false;

          const buttons = Array.from(document.querySelectorAll('button, [role="button"]')).filter(visible);
          const noUse = buttons.find(el => normalize(el.textContent).includes('暂时不用'));
          if (noUse) {
            noUse.click();
            return true;
          }

          const closeCandidates = Array.from(document.querySelectorAll(
            '[aria-label="Close"], [aria-label="close"], [aria-label="关闭"], [class*="close"], [class*="Close"], [class*="modal-close"], svg, i, span, button'
          )).filter(visible).map(el => {
            const rect = el.getBoundingClientRect();
            return {
              el,
              text: normalize(el.textContent),
              cls: String(el.className || '').toLowerCase(),
              aria: String(el.getAttribute('aria-label') || '').toLowerCase(),
              rect,
            };
          });
          const explicitClose = closeCandidates.find(item =>
            item.text === '×' || item.text === 'x' || item.text === '关闭' || item.cls.includes('close') || item.aria.includes('close') || item.aria.includes('关闭')
          );
          if (explicitClose) {
            explicitClose.el.click();
            return true;
          }

          const dialogNodes = Array.from(document.querySelectorAll('[role="dialog"], [class*="modal"], [class*="Modal"], div')).filter(visible)
            .filter(el => normalize(el.textContent).includes('激活时间窗'))
            .map(el => ({ el, rect: el.getBoundingClientRect(), len: normalize(el.textContent).length }))
            .filter(item => item.rect.width >= 300 && item.rect.height >= 160)
            .sort((a, b) => a.len - b.len);
          const dialog = dialogNodes[0];
          if (!dialog) return false;

          const x = dialog.rect.right - 44;
          const y = dialog.rect.top + 42;
          const target = document.elementFromPoint(x, y);
          if (target) {
            const options = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0 };
            target.dispatchEvent(new PointerEvent('pointerdown', options));
            target.dispatchEvent(new MouseEvent('mousedown', options));
            target.dispatchEvent(new PointerEvent('pointerup', options));
            target.dispatchEvent(new MouseEvent('mouseup', options));
            target.dispatchEvent(new MouseEvent('click', options));
            if (typeof target.click === 'function') target.click();
            return true;
          }
          return false;
        }
        """
        try:
            for _ in range(3):
                if self.page.evaluate(script):
                    self.log("已关闭‘激活时间窗’弹窗。")
                    time.sleep(0.6)
                    if not self.has_activation_time_modal():
                        return True
                else:
                    return False
        except Exception:
            return False
        return not self.has_activation_time_modal()

    def has_activation_time_modal(self):
        script = """
        () => {
          const text = document.body ? String(document.body.innerText || '') : '';
          return text.includes('激活时间窗');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def is_manage_page_loaded(self):
        script = """
        () => {
          const text = document.body ? document.body.innerText || '' : '';
          return text.includes('数据概览') || text.includes('新建项目') || text.includes('项目名称') || text.includes('共') && text.includes('记录');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def is_page_still_loading(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const nodes = Array.from(document.querySelectorAll(
            '.ovui-spin, .ovui-loading, .arco-spin, .ant-spin, [class*="loading"], [class*="Loading"], [class*="spin"], [class*="Spin"]'
          )).filter(visible);
          if (nodes.some(el => normalize(el.textContent).includes('加载中'))) return true;
          const text = document.body ? normalize(document.body.innerText || '') : '';
          return text.includes('加载中...');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def has_project_table_finished_loading(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const text = document.body ? normalize(document.body.innerText || '') : '';
          if (text.includes('加载中')) return false;
          return text.includes('项目名称') || text.includes('新建项目') || text.includes('暂无数据') || text.includes('共') && text.includes('项');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def open_material_scale_menu(self):
        last_error = ""
        for attempt in range(1, 6):
            self.check_stop()
            if self.find_new_task_menu_item() is not None:
                return
            if attempt == 1:
                self.close_dropdowns()
            target = self.find_material_scale_button(quiet=False)
            if target is None:
                raise RuntimeError("没有找到“素材起量”按钮")
            target.scroll_into_view_if_needed(timeout=5_000)
            time.sleep(0.2)
            try:
                self.click_material_scale_target(target, attempt)
                self.wait_for_new_task_menu(timeout_ms=5_000)
                return
            except Exception as exc:
                last_error = str(exc)
                time.sleep(0.6)
        raise RuntimeError(f"第 5 次点击后仍未出现“新建任务”菜单项；最后错误：{last_error}")

    def click_material_scale_target(self, element, attempt):
        if attempt == 1:
            element.click(timeout=5_000)
            return
        if attempt == 2:
            element.click(force=True, timeout=5_000)
            return
        if attempt == 3:
            self.click_element_center_by_js(element)
            return
        element.evaluate(
            """
            (el, attempt) => {
              const visible = item => {
                if (!item || !item.getBoundingClientRect) return false;
                const rect = item.getBoundingClientRect();
                const style = window.getComputedStyle(item);
                return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
              };
              const candidates = [
                el.querySelector('button[data-auto-id="OCDropdownButton"]'),
                el.querySelector('button'),
                el.querySelector('[role="button"]'),
                el,
              ].filter(visible);
              const target = candidates[Math.min(attempt - 4, candidates.length - 1)] || el;
              const rect = target.getBoundingClientRect();
              const x = rect.right - Math.min(12, Math.max(4, rect.width / 4));
              const y = rect.top + rect.height / 2;
              const hit = document.elementFromPoint(x, y) || target;
              const options = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0 };
              hit.dispatchEvent(new PointerEvent('pointerdown', options));
              hit.dispatchEvent(new MouseEvent('mousedown', options));
              hit.dispatchEvent(new PointerEvent('pointerup', options));
              hit.dispatchEvent(new MouseEvent('mouseup', options));
              hit.dispatchEvent(new MouseEvent('click', options));
              if (typeof hit.click === 'function') hit.click();
            }
            """,
            attempt,
        )

    def find_material_scale_button(self, quiet):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const rowSelectors = "[role='row'], tr, .arco-table-tr, .ovui-tr, [class*='table-row']";
          const rows = Array.from(document.querySelectorAll(rowSelectors));
          const scopes = rows.length ? rows : [document];
          for (const scope of scopes) {
            const dropdowns = Array.from(scope.querySelectorAll('[data-auto-id="oc-dropdown"], .oc-dropdown-wrapper'));
            const dropdown = dropdowns.find(item => normalize(item.textContent) === text && visible(item));
            if (dropdown) {
              const button = dropdown.querySelector('button[data-auto-id="OCDropdownButton"], button, [role="button"]');
              if (visible(button)) return button;
              if (visible(dropdown)) return dropdown;
            }
          }
          const dropdown = Array.from(document.querySelectorAll('[data-auto-id="oc-dropdown"], .oc-dropdown-wrapper'))
            .find(item => normalize(item.textContent) === text && visible(item));
          if (dropdown) {
            const button = dropdown.querySelector('button[data-auto-id="OCDropdownButton"], button, [role="button"]');
            if (visible(button)) return button;
            if (visible(dropdown)) return dropdown;
          }
          return null;
        }
        """
        handle = self.page.evaluate_handle(script, "素材起量")
        element = handle.as_element()
        if element is None and not quiet:
            self.log("当前页面没有定位到“素材起量”按钮。")
        return element

    def wait_for_new_task_menu(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            if self.find_new_task_menu_item() is not None:
                return
            time.sleep(0.15)
        raise RuntimeError("没有出现“新建任务”菜单项")

    def find_new_task_menu_item(self):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const poppers = Array.from(document.querySelectorAll(
            '.ovui-dropdown__popper--show, .ovui-dropdown-content, .ovui-popper, .oc-dropdown-menu, .oc-popover, .arco-trigger-popup, .ant-dropdown, [role="menu"]'
          )).filter(visible);
          const scopes = poppers.length ? poppers : [document];
          for (const scope of scopes) {
            const items = Array.from(scope.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"]'));
            const item = items.find(el => normalize(el.textContent) === text && visible(el));
            if (item) return item;
          }
          const fallback = Array.from(document.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"], div, span'))
            .filter(visible)
            .find(el => normalize(el.textContent) === text);
          if (fallback) {
            return fallback.closest('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"]') || fallback;
          }
          return null;
        }
        """
        return self.page.evaluate_handle(script, "新建任务").as_element()

    def is_disabled_menu_item(self, element):
        return bool(
            element.evaluate(
                """
                el => {
                  const cls = String(el.className || '').toLowerCase();
                  const style = window.getComputedStyle(el);
                  return el.disabled === true || el.getAttribute('aria-disabled') === 'true' || cls.includes('disabled') || style.cursor === 'not-allowed';
                }
                """
            )
        )

    def is_disabled_button(self, element):
        return bool(
            element.evaluate(
                """
                el => {
                  const target = el.closest('button, [role="button"]') || el;
                  const cls = String(target.className || el.className || '').toLowerCase();
                  const style = window.getComputedStyle(target);
                  return target.disabled === true
                    || target.getAttribute('aria-disabled') === 'true'
                    || cls.includes('disabled')
                    || cls.includes('is-disabled')
                    || style.cursor === 'not-allowed'
                    || style.pointerEvents === 'none';
                }
                """
            )
        )

    def find_first_project_checkbox(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const checkboxIn = root => {
            const nodes = Array.from(root.querySelectorAll(
              'input[type="checkbox"], [role="checkbox"], .ovui-checkbox, .oc-checkbox, [class*="checkbox"], [class*="Checkbox"]'
            )).filter(visible);
            for (const node of nodes) {
              const clickable = node.closest('label, [role="checkbox"], .ovui-checkbox, .oc-checkbox, [class*="checkbox"], [class*="Checkbox"]') || node;
              if (visible(clickable)) return clickable;
            }
            return null;
          };
          const rowSelectors = "[role='row'], tr, .arco-table-tr, .ovui-tr, [class*='table-row'], [class*='TableRow']";
          const rows = Array.from(document.querySelectorAll(rowSelectors)).filter(visible);
          const dataRows = rows
            .map(row => ({ row, text: normalize(row.textContent), rect: row.getBoundingClientRect() }))
            .filter(item => {
              if (!item.text) return false;
              if (item.text.includes('项目名称') && item.text.includes('投放设置')) return false;
              return item.text.includes('ID:') || item.text.includes('预算') || item.text.includes('ROI系数') || item.text.includes('投放中');
            })
            .sort((a, b) => a.rect.top - b.rect.top);
          for (const item of dataRows) {
            const checkbox = checkboxIn(item.row);
            if (checkbox) return checkbox;
          }

          const bodyCheckboxes = Array.from(document.querySelectorAll(
            'input[type="checkbox"], [role="checkbox"], .ovui-checkbox, .oc-checkbox, [class*="checkbox"], [class*="Checkbox"]'
          )).filter(visible).map(el => {
            const clickable = el.closest('label, [role="checkbox"], .ovui-checkbox, .oc-checkbox, [class*="checkbox"], [class*="Checkbox"]') || el;
            return { el: clickable, rect: clickable.getBoundingClientRect(), text: normalize(clickable.textContent) };
          }).filter(item => item.rect.top > 280 && item.rect.left < 180)
            .sort((a, b) => a.rect.top - b.rect.top);
          return bodyCheckboxes.length ? bodyCheckboxes[0].el : null;
        }
        """
        return self.page.evaluate_handle(script).as_element()

    def is_checkbox_checked(self, element):
        script = """
        el => {
          const root = el.closest('label, [role="checkbox"], .ovui-checkbox, .oc-checkbox, [class*="checkbox"], [class*="Checkbox"]') || el;
          const input = root.querySelector('input[type="checkbox"]') || (root.matches('input[type="checkbox"]') ? root : null);
          if (input) return !!input.checked;
          const aria = String(root.getAttribute('aria-checked') || el.getAttribute('aria-checked') || '').toLowerCase();
          if (aria === 'true') return true;
          const cls = String(root.className || el.className || '').toLowerCase();
          return cls.includes('checked') || cls.includes('selected') || cls.includes('active');
        }
        """
        try:
            return bool(element.evaluate(script))
        except Exception:
            return False

    def wait_for_delete_project_button(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            self.check_stop()
            button = self.find_delete_project_button()
            if button is not None and not self.is_disabled_button(button):
                return button
            time.sleep(0.2)
        raise RuntimeError("选中项目后没有出现可点击的“删除”按钮")

    def find_delete_project_button(self):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const directButtons = Array.from(document.querySelectorAll('button, [role="button"], .oc-button, .ovui-button'))
            .filter(visible)
            .filter(el => normalize(el.textContent) === text)
            .filter(visible);
          if (directButtons.length) {
            directButtons.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
            return directButtons[0];
          }
          const candidates = Array.from(document.querySelectorAll('span, div'))
            .filter(visible)
            .filter(el => normalize(el.textContent) === text)
            .map(el => el.closest('button, [role="button"], .oc-button, .ovui-button'))
            .filter(visible);
          candidates.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
          return candidates[0] || null;
        }
        """
        return self.page.evaluate_handle(script, "删除").as_element()

    def wait_for_delete_confirm_dialog(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            self.check_stop()
            if self.has_delete_confirm_dialog():
                return
            time.sleep(0.2)
        raise RuntimeError("点击删除后没有出现删除确认弹窗")

    def has_delete_confirm_dialog(self):
        script = """
        () => {
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const scopes = Array.from(document.querySelectorAll('[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="modal"], [class*="Modal"]')).filter(visible);
          return scopes.some(scope => {
            const text = String(scope.innerText || scope.textContent || '');
            return text.includes('确定要删除吗') || (text.includes('删除') && text.includes('不可恢复'));
          });
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def find_delete_confirm_button(self):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const scopes = Array.from(document.querySelectorAll('[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="modal"], [class*="Modal"]')).filter(visible);
          for (const scope of scopes) {
            const scopeText = String(scope.innerText || scope.textContent || '');
            if (!scopeText.includes('删除')) continue;
            const buttons = Array.from(scope.querySelectorAll('button, [role="button"], .oc-button, .ovui-button')).filter(visible);
            const button = buttons.reverse().find(el => normalize(el.textContent) === text);
            if (button) return button;
          }
          return null;
        }
        """
        return self.page.evaluate_handle(script, "确定").as_element()

    def wait_for_delete_result(self):
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            visible_message = self.get_visible_submit_message()
            if visible_message and ("失败" in visible_message or "错误" in visible_message):
                raise RuntimeError(f"页面提示删除失败：{visible_message}")
            if visible_message and "删除" in visible_message and ("成功" in visible_message or "已删除" in visible_message):
                return
            if not self.has_delete_confirm_dialog():
                return
            time.sleep(0.4)
        raise RuntimeError("点击确定后 20 秒内没有确认到删除结果")

    def wait_for_visible_text(self, text, timeout_ms):
        locator = self.page.get_by_text(text, exact=True)
        locator.first.wait_for(state="visible", timeout=timeout_ms)
        return locator.first

    def click_visible_text(self, text, timeout_ms):
        locator = self.page.get_by_text(text, exact=True)
        locator.first.wait_for(state="visible", timeout=timeout_ms)
        locator.first.click(force=True)

    def select_all_materials(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        last_error = ""
        while time.time() < deadline:
            self.check_stop()
            element = self.find_all_materials_option()
            if element is not None:
                try:
                    element.scroll_into_view_if_needed(timeout=2_000)
                    time.sleep(0.1)
                    element.click(timeout=2_000)
                    if self.wait_for_all_materials_selected(timeout_ms=2_000):
                        return
                    last_error = "点击后未确认选中“全部素材”"
                except Exception as exc:
                    last_error = str(exc)
                    try:
                        self.click_element_center_by_js(element)
                        if self.wait_for_all_materials_selected(timeout_ms=2_000):
                            return
                        last_error = "JS 点击后未确认选中“全部素材”"
                    except Exception as js_exc:
                        last_error = str(js_exc)
            time.sleep(0.2)
        raise RuntimeError(f"找不到可点击的“全部素材”选项；最后错误：{last_error}")

    def wait_for_all_materials_selected(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            if self.is_all_materials_selected():
                return True
            time.sleep(0.15)
        return False

    def is_all_materials_selected(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const selected = el => {
            const cls = String(el.className || '').toLowerCase();
            const aria = String(el.getAttribute('aria-checked') || el.getAttribute('aria-selected') || '').toLowerCase();
            const checkedInput = el.querySelector('input[type="radio"], input[type="checkbox"]');
            const style = window.getComputedStyle(el);
            return aria === 'true'
              || (checkedInput && checkedInput.checked)
              || cls.includes('active')
              || cls.includes('checked')
              || cls.includes('selected')
              || cls.includes('is-focus')
              || style.borderColor.includes('0, 85, 255')
              || style.borderColor.includes('22, 100, 255')
              || style.color.includes('0, 85, 255')
              || style.color.includes('22, 100, 255');
          };
          const scopes = Array.from(document.querySelectorAll(
            '[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="drawer"], [class*="Drawer"]'
          )).filter(visible);
          if (!scopes.length) scopes.push(document);
          for (const scope of scopes) {
            const nodes = Array.from(scope.querySelectorAll(
              '.oc-radio-group-item, .ovui-radio-item, [role="radio"], label, button, [role="button"], div, span'
            )).filter(visible);
            const all = nodes
              .filter(node => normalize(node.textContent) === '全部素材')
              .map(node => node.closest('.oc-radio-group-item, .ovui-radio-item, [role="radio"], label, button, [role="button"]') || node)
              .filter(visible);
            const base = nodes
              .filter(node => normalize(node.textContent) === '基础素材')
              .map(node => node.closest('.oc-radio-group-item, .ovui-radio-item, [role="radio"], label, button, [role="button"]') || node)
              .filter(visible);
            if (base.some(selected)) return false;
            if (all.some(selected)) return true;
            if (all.length && !base.length) return true;
          }
          return false;
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def find_all_materials_option(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const score = el => {
            const rect = el.getBoundingClientRect();
            const area = Math.max(0, rect.width) * Math.max(0, rect.height);
            const dialog = el.closest('[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="drawer"], [class*="Drawer"]');
            return (dialog ? 1000000 : 0) - area;
          };
          const scopes = Array.from(document.querySelectorAll(
            '[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="drawer"], [class*="Drawer"]'
          )).filter(visible);
          if (!scopes.length) scopes.push(document);

          const candidates = [];
          for (const scope of scopes) {
            const nodes = Array.from(scope.querySelectorAll(
              '.oc-radio-group-item, .ovui-radio-item, [role="radio"], label, button, [role="button"], div, span'
            ));
            for (const node of nodes) {
              if (!visible(node) || normalize(node.textContent) !== '全部素材') continue;
              const clickable = node.closest('.oc-radio-group-item, .ovui-radio-item, [role="radio"], label, button, [role="button"]') || node;
              if (visible(clickable) && normalize(clickable.textContent) === '全部素材') candidates.push(clickable);
              else candidates.push(node);
            }
          }

          candidates.sort((a, b) => score(b) - score(a));
          return candidates[0] || null;
        }
        """
        return self.page.evaluate_handle(script).as_element()

    def fill_input_after_label(self, label, value):
        script = """
        label => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const labelNodes = Array.from(document.querySelectorAll('label, div, span, p'))
            .filter(el => visible(el) && normalize(el.textContent) === label);
          for (const node of labelNodes) {
            const root = node.closest('.ovui-form-item, .oc-form-item, .arco-form-item, .ant-form-item, [class*="form-item"], [class*="FormItem"]') || node.parentElement;
            const input = root && Array.from(root.querySelectorAll('input')).find(item => visible(item) && !item.disabled && !item.readOnly);
            if (input) return input;
          }
          const allInputs = Array.from(document.querySelectorAll('input')).filter(item => visible(item) && !item.disabled && !item.readOnly);
          for (const node of labelNodes) {
            const labelRect = node.getBoundingClientRect();
            const input = allInputs.find(item => {
              const rect = item.getBoundingClientRect();
              return rect.top >= labelRect.top - 10 && rect.top <= labelRect.bottom + 80 && rect.left >= labelRect.left;
            });
            if (input) return input;
          }
          return null;
        }
        """
        element = self.page.evaluate_handle(script, label).as_element()
        if element is None:
            raise RuntimeError(f"找不到输入框：{label}")
        element.fill(str(value))
        element.evaluate(
            """
            (el, value) => {
              el.value = String(value);
              el.dispatchEvent(new Event('input', { bubbles: true }));
              el.dispatchEvent(new Event('change', { bubbles: true }));
            }
            """,
            str(value),
        )

    def enable_boost_strength_switch(self):
        switch = self.find_boost_strength_switch()
        if switch is None:
            raise RuntimeError("找不到“提高起量力度”开关")
        if self.is_switch_enabled(switch):
            self.log("“提高起量力度”已开启，无需重复点击。")
            return
        switch.scroll_into_view_if_needed(timeout=3_000)
        try:
            switch.click(timeout=2_000, force=True)
        except Exception:
            self.click_element_center_by_js(switch)
        deadline = time.time() + 3
        while time.time() < deadline:
            self.check_stop()
            if self.is_switch_enabled(switch):
                return
            time.sleep(0.2)
        raise RuntimeError("点击后未确认“提高起量力度”已开启")

    def find_boost_strength_switch(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const switches = root => Array.from(root.querySelectorAll(
            '.oc-switch, .ovui-switch, [role="switch"], button[aria-checked], input[type="checkbox"]'
          )).filter(visible);
          const clickableSwitch = el => {
            if (!el) return null;
            const inner = el.querySelector && el.querySelector('.ovui-switch, [role="switch"], button[aria-checked], input[type="checkbox"]');
            return visible(inner) ? inner : el;
          };
          const scopes = Array.from(document.querySelectorAll(
            '[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, [class*="drawer"], [class*="Drawer"]'
          )).filter(visible);
          if (!scopes.length) scopes.push(document);

          for (const scope of scopes) {
            const labels = Array.from(scope.querySelectorAll('label, div, span, p'))
              .filter(el => visible(el) && normalize(el.textContent).includes('提高起量力度'));
            for (const label of labels) {
              const root = label.closest('.footer-style, .ovui-form-item, .oc-form-item, .arco-form-item, .ant-form-item, [class*="form-item"], [class*="FormItem"]') || label.parentElement;
              const inRoot = root && switches(root)[0];
              if (inRoot) return clickableSwitch(inRoot);

              const labelRect = label.getBoundingClientRect();
              const nearby = switches(scope)
                .map(el => ({ el, rect: el.getBoundingClientRect() }))
                .filter(item =>
                  item.rect.left <= labelRect.left + 40
                  && item.rect.right >= labelRect.left - 120
                  && item.rect.top >= labelRect.top - 18
                  && item.rect.bottom <= labelRect.bottom + 24
              )
                .sort((a, b) => Math.abs(a.rect.top - labelRect.top) - Math.abs(b.rect.top - labelRect.top))[0];
              if (nearby) return clickableSwitch(nearby.el);
            }
          }

          const recorded = document.querySelector('.footer-style > .oc-switch > .ovui-switch, .footer-style .oc-switch, .footer-style .ovui-switch');
          return visible(recorded) ? clickableSwitch(recorded) : null;
        }
        """
        return self.page.evaluate_handle(script).as_element()

    def is_switch_enabled(self, element):
        script = """
        el => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim().toLowerCase();
          const node = el.closest('.oc-switch, .ovui-switch, [role="switch"], button[aria-checked]') || el;
          const checked = normalize(node.getAttribute('aria-checked') || el.getAttribute('aria-checked'));
          if (checked === 'true') return true;
          const input = node.querySelector('input[type="checkbox"]') || (node.matches('input[type="checkbox"]') ? node : null);
          if (input) return !!input.checked;
          const cls = normalize(node.className || el.className || '');
          if (cls.includes('checked') || cls.includes('open') || cls.includes('on') || cls.includes('active')) return true;
          const style = window.getComputedStyle(node);
          if (style.backgroundColor.includes('0, 85, 255') || style.backgroundColor.includes('22, 100, 255')) return true;
          const knob = node.querySelector('.ovui-switch__handle, [class*="handle"], [class*="Handler"]');
          if (knob) {
            const rect = node.getBoundingClientRect();
            const knobRect = knob.getBoundingClientRect();
            return (knobRect.left + knobRect.right) / 2 > (rect.left + rect.right) / 2;
          }
          return false;
        }
        """
        try:
            return bool(element.evaluate(script))
        except Exception:
            return False

    def click_roi_edit_button(self, account_id=""):
        last_error = ""
        for attempt in range(1, 7):
            self.check_stop()
            if self.wait_for_roi_editor_state(timeout_ms=300) in ("roi", "input"):
                return
            try:
                self.close_active_dialog()
            except Exception:
                pass

            candidates = self.find_roi_edit_candidates()
            if not candidates:
                last_error = "找不到 ROI 系数编辑按钮"
            for index, candidate in enumerate(candidates[:8], 1):
                self.check_stop()
                try:
                    self.click_roi_candidate(candidate, attempt, index)
                    state = self.wait_for_roi_editor_state(timeout_ms=6_000)
                    if state == "roi":
                        return
                    if state == "budget":
                        self.log("检测到误打开“项目日预算”弹窗，已关闭并继续查找 ROI 编辑按钮。")
                        self.close_active_dialog()
                        last_error = "误打开项目日预算弹窗"
                        continue
                    if state == "input":
                        return
                    self.close_active_dialog()
                    self.close_dropdowns()
                except Exception as exc:
                    last_error = str(exc).splitlines()[0]
                    self.close_active_dialog()
                    self.close_dropdowns()

            try:
                fallback = self.click_roi_edit_near_label_by_dom()
                if fallback.get("clicked"):
                    self.log(f"第 {attempt} 次改用 ROI 文本右侧图标兜底点击。")
                    state = self.wait_for_roi_editor_state(timeout_ms=6_000)
                    if state == "roi":
                        return
                    if state == "budget":
                        self.log("兜底点击误打开“项目日预算”弹窗，已关闭并重试。")
                        self.close_active_dialog()
                        last_error = "兜底点击误打开项目日预算弹窗"
                    elif state == "input":
                        return
                    else:
                        last_error = f"兜底点击后未出现 ROI 输入框，页面状态：{state}"
                        self.close_active_dialog()
                        self.close_dropdowns()
                else:
                    last_error = fallback.get("reason") or last_error
            except Exception as exc:
                last_error = str(exc).splitlines()[0]
                self.close_active_dialog()
                self.close_dropdowns()
            time.sleep(0.5)
        self.save_roi_failure_diagnostics(account_id, last_error)
        raise RuntimeError(f"点击 ROI 编辑后没有出现输入框；最后错误：{last_error}")

    def click_roi_candidate(self, candidate, attempt, index):
        try:
            candidate.scroll_into_view_if_needed(timeout=1_500)
            time.sleep(0.15)
        except Exception as exc:
            self.log(f"ROI 编辑按钮滚动失败，改用备用点击方式。原因：{str(exc).splitlines()[0]}")
        if attempt == 1 and index == 1:
            candidate.click(timeout=3_000)
            return
        if attempt <= 2:
            candidate.click(timeout=3_000, force=True)
            return
        self.click_element_center_by_js(candidate)

    def click_roi_edit_near_label_by_dom(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const compact = value => normalize(value).replace(/\\s+/g, '');
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const disabled = el => {
            const target = el.closest('button, [role="button"]') || el;
            const cls = String(target.className || el.className || '').toLowerCase();
            const style = window.getComputedStyle(target);
            return target.disabled === true
              || target.getAttribute('aria-disabled') === 'true'
              || cls.includes('disabled')
              || cls.includes('is-disabled')
              || style.cursor === 'not-allowed'
              || style.pointerEvents === 'none';
          };
          const fireClick = el => {
            const target = el.closest('button, [role="button"], .ml-2, iconpark-icon, [class*="edit"], [class*="Edit"]') || el;
            if (!visible(target) || disabled(target)) return false;
            target.scrollIntoView({ block: 'center', inline: 'center' });
            const rect = target.getBoundingClientRect();
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            const hit = document.elementFromPoint(x, y) || target;
            const options = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0 };
            hit.dispatchEvent(new PointerEvent('pointerdown', options));
            hit.dispatchEvent(new MouseEvent('mousedown', options));
            hit.dispatchEvent(new PointerEvent('pointerup', options));
            hit.dispatchEvent(new MouseEvent('mouseup', options));
            hit.dispatchEvent(new MouseEvent('click', options));
            if (typeof hit.click === 'function') hit.click();
            if (hit !== target && typeof target.click === 'function') target.click();
            return true;
          };
          const labelRects = [];
          const pushLabel = (el, rect, text) => {
            if (!el || !rect || rect.width <= 0 || rect.height <= 0) return;
            const clean = compact(text || el.textContent || '');
            if (!clean.includes('ROI系数') && !clean.includes('项目ROI')) return;
            if (clean.includes('项目日预算') || clean.includes('预算方式')) return;
            labelRects.push({ el, rect, text: clean });
          };
          Array.from(document.querySelectorAll('div, span, p, label, dt, dd'))
            .filter(visible)
            .forEach(el => {
              const text = compact(el.textContent);
              if ((text.includes('ROI系数') || text.includes('项目ROI')) && text.length <= 60) {
                pushLabel(el, el.getBoundingClientRect(), text);
              }
            });
          const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
          let textNode;
          while ((textNode = walker.nextNode())) {
            const text = compact(textNode.nodeValue);
            if (!text.includes('ROI系数') && !text.includes('项目ROI')) continue;
            const rawText = String(textNode.nodeValue || '');
            const match = rawText.match(/ROI\\s*系数|项目\\s*ROI/);
            const range = document.createRange();
            if (match) {
              range.setStart(textNode, match.index);
              range.setEnd(textNode, match.index + match[0].length);
            } else {
              range.selectNodeContents(textNode);
            }
            const rect = range.getBoundingClientRect();
            range.detach();
            pushLabel(textNode.parentElement, rect, text);
          }
          if (!labelRects.length) return { clicked: false, reason: '未找到 ROI 系数文本' };
          const clickables = Array.from(document.querySelectorAll(
            'button, [role="button"], iconpark-icon, .ml-2, .ml-2 svg, svg, i, [class*="edit"], [class*="Edit"]'
          )).filter(el => visible(el) && !disabled(el));
          const overlapY = (a, b, pad = 18) => a.bottom >= b.top - pad && a.top <= b.bottom + pad;
          const score = (labelRect, rect) => {
            const dy = Math.abs((rect.top + rect.bottom) / 2 - (labelRect.top + labelRect.bottom) / 2);
            const dx = Math.abs(rect.left - labelRect.right);
            return dy * 1000 + dx;
          };
          for (const label of labelRects.sort((a, b) => a.rect.top - b.rect.top)) {
            const candidates = clickables
              .map(el => ({ el, rect: el.getBoundingClientRect() }))
              .filter(item =>
                item.rect.left >= label.rect.left - 4
                && item.rect.left <= label.rect.right + 180
                && overlapY(item.rect, label.rect, 20)
                && item.rect.width <= 80
                && item.rect.height <= 80
              )
              .sort((a, b) => score(label.rect, a.rect) - score(label.rect, b.rect));
            for (const item of candidates) {
              if (fireClick(item.el)) {
                return { clicked: true, reason: '', label: label.text };
              }
            }
          }
          return { clicked: false, reason: 'ROI 文本附近没有可点击编辑图标' };
        }
        """
        result = self.page.evaluate(script)
        return result if isinstance(result, dict) else {"clicked": False, "reason": "兜底点击没有返回结果"}

    def save_roi_failure_diagnostics(self, account_id, reason):
        if not account_id or self.page is None:
            return
        try:
            logs_dir = APP_DIR / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            safe_account = re.sub(r"[^0-9A-Za-z_-]+", "_", str(account_id))
            html_path = logs_dir / f"roi_failed_{safe_account}.html"
            png_path = logs_dir / f"roi_failed_{safe_account}.png"
            html_path.write_text(self.page.content(), encoding="utf-8", errors="ignore")
            self.page.screenshot(path=str(png_path), full_page=True)
            self.log(f"{account_id}：已保存 ROI 失败诊断：{html_path.name}、{png_path.name}。原因：{reason}")
        except Exception as exc:
            self.log(f"{account_id}：保存 ROI 失败诊断失败：{str(exc).splitlines()[0]}")

    def find_roi_edit_candidates(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const compact = value => normalize(value).replace(/\\s+/g, '');
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const disabled = el => {
            const target = el.closest('button, [role="button"]') || el;
            const cls = String(target.className || el.className || '').toLowerCase();
            const style = window.getComputedStyle(target);
            return target.disabled === true
              || target.getAttribute('aria-disabled') === 'true'
              || cls.includes('disabled')
              || cls.includes('is-disabled')
              || style.cursor === 'not-allowed'
              || style.pointerEvents === 'none';
          };
          const clickables = selector => Array.from(document.querySelectorAll(selector)).filter(el => visible(el) && !disabled(el));
          const result = [];
          const push = el => {
            if (!visible(el) || disabled(el)) return;
            const target = el.closest('button, [role="button"], .ml-2, iconpark-icon, [class*="edit"], [class*="Edit"]') || el;
            if (visible(target) && !disabled(target) && !result.includes(target)) result.push(target);
          };
          const isRoiLabel = el => {
            if (!visible(el)) return false;
            const text = compact(el.textContent);
            if (!text.includes('ROI系数') && !text.includes('项目ROI')) return false;
            if (text.includes('预算') || text.includes('项目日预算') || text.includes('元')) return false;
            return text.length <= 40;
          };
          const labels = Array.from(document.querySelectorAll('div, span, p, label, dt, dd')).filter(isRoiLabel);
          const labelRects = labels.map(el => ({ el, rect: el.getBoundingClientRect(), text: compact(el.textContent) }));
          const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
          let textNode;
          while ((textNode = walker.nextNode())) {
            const text = compact(textNode.nodeValue);
            if (!text.includes('ROI系数') && !text.includes('项目ROI')) continue;
            if (text.includes('项目日预算') || text.includes('预算方式')) continue;
            const rawText = String(textNode.nodeValue || '');
            const match = rawText.match(/ROI\\s*系数|项目\\s*ROI/);
            const range = document.createRange();
            if (match) {
              range.setStart(textNode, match.index);
              range.setEnd(textNode, match.index + match[0].length);
            } else {
              range.selectNodeContents(textNode);
            }
            const rect = range.getBoundingClientRect();
            range.detach();
            if (rect.width > 0 && rect.height > 0) {
              labelRects.push({ el: textNode.parentElement, rect, text });
            }
            const parent = textNode.parentElement;
            if (parent && isRoiLabel(parent) && !labels.includes(parent)) labels.push(parent);
          }
          const overlapY = (a, b, pad = 14) => a.bottom >= b.top - pad && a.top <= b.bottom + pad;
          const scoreCandidate = (labelRect, rect) => {
            const dy = Math.abs((rect.top + rect.bottom) / 2 - (labelRect.top + labelRect.bottom) / 2);
            const dx = Math.max(0, rect.left - labelRect.right);
            return dy * 1000 + dx;
          };
          for (const item of labelRects) {
            const rect = item.rect;
            const candidates = clickables('button, [role="button"], iconpark-icon, .ml-2, .ml-2 svg, svg, i, [class*="edit"], [class*="Edit"]')
              .map(el => ({ el, rect: el.getBoundingClientRect() }))
              .filter(item =>
                item.rect.left >= rect.left - 4
                && item.rect.left <= rect.right + 260
                && overlapY(item.rect, rect, 18)
                && item.rect.width <= 80
                && item.rect.height <= 80
              )
              .sort((a, b) => scoreCandidate(rect, a.rect) - scoreCandidate(rect, b.rect));
            if (candidates.length) {
              candidates.forEach(item => push(item.el));
            }
          }
          return result;
        }
        """
        handle = self.page.evaluate_handle(script)
        properties = handle.get_properties()
        candidates = []
        for key in sorted(properties, key=lambda value: int(value) if value.isdigit() else 9999):
            element = properties[key].as_element()
            if element is not None:
                candidates.append(element)
        return candidates

    def wait_for_roi_input(self, timeout_ms):
        if self.wait_for_roi_input_quiet(timeout_ms):
            return
        raise RuntimeError("点击 ROI 编辑后没有出现输入框")

    def wait_for_roi_input_quiet(self, timeout_ms):
        return self.wait_for_roi_editor_state(timeout_ms) in ("roi", "input")

    def wait_for_roi_editor_state(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        last_state = "none"
        while time.time() < deadline:
            state = self.get_roi_editor_state()
            if state in ("roi", "budget", "input"):
                return state
            last_state = state
            time.sleep(0.2)
        return last_state

    def get_roi_editor_state(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const compact = value => normalize(value).replace(/\\s+/g, '');
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const scopes = Array.from(document.querySelectorAll(
            '[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, .ovui-popover, .oc-popover, [class*="drawer"], [class*="Drawer"]'
          )).filter(visible);
          const activeScopes = scopes.length ? scopes : [document];
          for (const scope of activeScopes) {
            const text = compact(scope.innerText || scope.textContent || '');
            const inputs = Array.from(scope.querySelectorAll('input, textarea')).filter(el => visible(el) && !el.disabled && !el.readOnly);
            if (!inputs.length) continue;
            if (
              text.includes('修改项目预算')
              || text.includes('项目日预算')
              || text.includes('预算方式')
              || (text.includes('预算') && text.includes('元') && !text.includes('ROI系数'))
            ) {
              return 'budget';
            }
            if (text.includes('ROI系数') || text.includes('项目ROI') || text.includes('ROI')) return 'roi';
            if (scope !== document) return 'input';
          }
          return 'none';
        }
        """
        try:
            return self.page.evaluate(script)
        except Exception:
            return "none"

    def find_roi_input(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const compact = value => normalize(value).replace(/\\s+/g, '');
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const scopes = Array.from(document.querySelectorAll('[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, .ovui-popover, .oc-popover, [class*="drawer"], [class*="Drawer"]'))
            .filter(visible);
          if (!scopes.length) scopes.push(document);
          for (const scope of scopes) {
            const text = compact(scope.innerText || scope.textContent || '');
            if (
              text.includes('修改项目预算')
              || text.includes('项目日预算')
              || text.includes('预算方式')
              || (text.includes('预算') && text.includes('元') && !text.includes('ROI系数'))
            ) {
              continue;
            }
            const inputs = Array.from(scope.querySelectorAll('input, textarea')).filter(el => visible(el) && !el.disabled && !el.readOnly);
            const placeholder = inputs.find(el => String(el.getAttribute('placeholder') || '').includes('请输入'));
            if (placeholder) return placeholder;
            if (inputs.length) return inputs[0];
          }
          return null;
        }
        """
        return self.page.evaluate_handle(script).as_element()

    def fill_roi_value(self, roi_value):
        input_element = self.find_roi_input()
        if input_element is None:
            raise RuntimeError("找不到 ROI 系数输入框")
        input_element.click()
        input_element.fill(str(roi_value))
        input_element.evaluate(
            """
            (el, value) => {
              el.value = String(value);
              el.dispatchEvent(new Event('input', { bubbles: true }));
              el.dispatchEvent(new Event('change', { bubbles: true }));
            }
            """,
            str(roi_value),
        )

    def close_active_dialog(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const scopes = Array.from(document.querySelectorAll(
            '[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal, .ovui-popover, .oc-popover, [class*="drawer"], [class*="Drawer"]'
          )).filter(visible);
          for (const scope of scopes.reverse()) {
            const close = Array.from(scope.querySelectorAll(
              '[aria-label="Close"], [aria-label="close"], [aria-label="关闭"], [class*="close"], [class*="Close"], button, [role="button"], svg, i'
            )).filter(visible).find(el => {
              const text = normalize(el.textContent);
              const cls = String(el.className || '');
              const aria = String(el.getAttribute('aria-label') || '');
              const rect = el.getBoundingClientRect();
              const scopeRect = scope.getBoundingClientRect();
              return text === '取消'
                || text === '关闭'
                || aria.toLowerCase().includes('close')
                || aria.includes('关闭')
                || cls.toLowerCase().includes('close')
                || (rect.left > scopeRect.right - 90 && rect.top < scopeRect.top + 90);
            });
            if (close) {
              close.click();
              return true;
            }
          }
          return false;
        }
        """
        try:
            closed = bool(self.page.evaluate(script))
            if not closed:
                self.page.keyboard.press("Escape")
            time.sleep(0.2)
            return closed
        except Exception:
            return False

    def click_confirm_button(self):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const dialogs = Array.from(document.querySelectorAll('[role="dialog"], .ovui-modal, .oc-modal, .arco-modal, .ant-modal')).filter(visible);
          const scopes = dialogs.length ? dialogs : [document];
          for (const scope of scopes) {
            const buttons = Array.from(scope.querySelectorAll('button, [role="button"]')).reverse();
            const button = buttons.find(el => normalize(el.textContent) === text && visible(el));
            if (button) return button;
          }
          return null;
        }
        """
        button = self.page.evaluate_handle(script, "确定").as_element()
        if button is None:
            raise RuntimeError("找不到“确定”按钮")
        button.click(force=True)

    def wait_for_roi_submit_result(self):
        deadline = time.time() + 15
        while time.time() < deadline:
            self.check_stop()
            visible_message = self.get_visible_submit_message()
            if visible_message and ("失败" in visible_message or "错误" in visible_message):
                raise RuntimeError(f"页面提示修改失败：{visible_message}")
            if visible_message and ("成功" in visible_message or "已保存" in visible_message):
                return
            if self.find_roi_input() is None:
                return
            time.sleep(0.4)
        raise RuntimeError("点击确定后 15 秒内没有确认到 ROI 修改结果")

    def wait_for_submit_result(self):
        deadline = time.time() + 30
        while time.time() < deadline:
            self.check_stop()
            visible_message = self.get_visible_submit_message()
            if visible_message and ("创建失败" in visible_message or ("失败" in visible_message and "创建" in visible_message)):
                raise RuntimeError(f"页面提示创建失败：{visible_message}")
            if visible_message and ("任务创建成功" in visible_message or "创建成功" in visible_message):
                return
            try:
                title_visible = self.page.get_by_text("新建素材起量调控任务", exact=True).first.is_visible(timeout=1_000)
            except Exception:
                title_visible = False
            if not title_visible:
                return
            time.sleep(0.5)
        raise RuntimeError("提交后 30 秒内没有确认到结果")

    def get_visible_submit_message(self):
        script = """
        () => {
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const selectors = [
            '[role="alert"]',
            '[class*="message"]',
            '[class*="Message"]',
            '[class*="toast"]',
            '[class*="Toast"]',
            '[class*="notification"]',
            '[class*="Notification"]',
            '.ovui-message',
            '.oc-message',
            '.arco-message',
            '.ant-message'
          ].join(',');
          const nodes = Array.from(document.querySelectorAll(selectors)).filter(visible);
          const texts = nodes.map(el => normalize(el.textContent)).filter(Boolean);
          return texts.find(text => text.includes('创建成功') || text.includes('任务创建成功') || text.includes('创建失败') || (text.includes('创建') && text.includes('失败'))) || '';
        }
        """
        return self.page.evaluate(script)

    def close_dropdowns(self):
        self.page.keyboard.press("Escape")
        time.sleep(0.1)

    def click_element_center_by_js(self, element):
        element.evaluate(
            """
            el => {
              const rect = el.getBoundingClientRect();
              const x = rect.left + rect.width / 2;
              const y = rect.top + rect.height / 2;
              const target = document.elementFromPoint(x, y) || el;
              const options = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0 };
              target.dispatchEvent(new PointerEvent('pointerdown', options));
              target.dispatchEvent(new MouseEvent('mousedown', options));
              target.dispatchEvent(new PointerEvent('pointerup', options));
              target.dispatchEvent(new MouseEvent('mouseup', options));
              target.dispatchEvent(new MouseEvent('click', options));
              if (typeof target.click === 'function') target.click();
            }
            """
        )

    def check_stop(self):
        if self.stop_event.is_set():
            raise RuntimeError("用户停止执行")

    def cleanup_browser(self):
        if self.keep_browser_open and not self.stop_event.is_set():
            self.log("测试模式保留浏览器窗口，方便你检查并手动提交。")
            return
        try:
            if self.context is not None:
                self.context.close()
        except Exception as exc:
            self.log(f"关闭浏览器上下文时出现异常：{exc}")
        finally:
            self.context = None
            self.page = None
        try:
            if self.playwright is not None:
                self.playwright.stop()
        except Exception as exc:
            self.log(f"停止 Playwright 时出现异常：{exc}")
        finally:
            self.playwright = None

    def abort(self):
        self.abort_requested = True
        self.keep_browser_open = False
        try:
            if self.context is not None:
                self.context.close()
        except Exception:
            pass

    @staticmethod
    def format_elapsed(seconds):
        if seconds < 1:
            return f"{int(seconds * 1000)}ms"
        return f"{seconds:.1f}秒"


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(f"巨量引擎素材起量 RPA {APP_VERSION}")
        self.root.geometry("1280x760")
        self.ui_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        self.current_rpa = None
        self.rows = {}
        self.account_ids = []
        self.failed_accounts = []
        self.skipped_accounts = []
        self.status_by_account = {}
        self.budget = StringVar(value="99999")
        self.duration = StringVar(value="24")
        self.roi_value = StringVar(value="1.25")
        self.use_system_chrome = BooleanVar(value=False)
        self.allow_submit = BooleanVar(value=False)
        self.enable_boost_strength = BooleanVar(value=False)
        self.allow_confirm_delete_project = BooleanVar(value=False)
        self.last_task_type = "material"
        self.progress_text = StringVar(value="账户 0/0，已完成 0/0，成功 0，跳过 0，失败 0")
        self.build_ui()
        self.root.after(100, self.drain_queue)

    def build_ui(self):
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill=BOTH, expand=True)
        ttk.Label(outer, text=f"巨量引擎素材起量 RPA {APP_VERSION}", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            outer,
            text="输入账户 ID 后，工具会逐个打开 aadvid=账户ID，执行素材起量流程，并显示每一步耗时。",
            foreground="#4b5563",
        ).pack(anchor="w", pady=(4, 12))

        config = ttk.LabelFrame(outer, text="执行参数", padding=10)
        config.pack(fill=X)

        queue_area = ttk.Frame(config)
        queue_area.pack(fill=X)
        input_frame = ttk.Frame(queue_area)
        input_frame.pack(side=LEFT, fill=BOTH, expand=True)
        ttk.Label(input_frame, text="账户 ID 列表（每行一个，也支持逗号/空格分隔）").pack(anchor="w")
        self.ids_text = Text(input_frame, height=7, font=("Consolas", 10))
        self.ids_text.pack(fill=X, pady=(6, 10))

        queue_frame = ttk.Frame(queue_area)
        queue_frame.pack(side=RIGHT, fill=BOTH, padx=(12, 0))
        ttk.Label(queue_frame, textvariable=self.progress_text).pack(anchor="w")
        self.queue_list = Text(queue_frame, height=7, width=42, font=("Consolas", 10), wrap="none")
        self.queue_list.pack(fill=BOTH, pady=(6, 10))
        self.queue_list.tag_configure("current", background="#2563eb", foreground="#ffffff")
        self.queue_list.tag_configure("success", foreground="#047857")
        self.queue_list.tag_configure("skip", foreground="#6b7280")
        self.queue_list.tag_configure("fail", foreground="#dc2626")
        self.queue_list.tag_configure("pending", foreground="#111827")

        fields = ttk.Frame(config)
        fields.pack(fill=X)
        ttk.Label(fields, text="起量预算").pack(side=LEFT)
        ttk.Entry(fields, textvariable=self.budget, width=12).pack(side=LEFT, padx=(8, 18))
        ttk.Label(fields, text="调控时长").pack(side=LEFT)
        ttk.Entry(fields, textvariable=self.duration, width=12).pack(side=LEFT, padx=(8, 18))
        ttk.Label(fields, text="ROI 系数").pack(side=LEFT)
        ttk.Entry(fields, textvariable=self.roi_value, width=12).pack(side=LEFT, padx=(8, 18))
        ttk.Checkbutton(fields, text="优先使用系统 Chrome（不勾选则使用内置 Chromium）", variable=self.use_system_chrome).pack(side=LEFT)

        ttk.Checkbutton(
            config,
            text="允许点击“确定”提交任务（不勾选时只测试到填表完成）",
            variable=self.allow_submit,
        ).pack(anchor="w", pady=(8, 0))
        ttk.Checkbutton(
            config,
            text="素材起量提交前开启“提高起量力度”",
            variable=self.enable_boost_strength,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(
            config,
            text="允许最终确认删除项目（不勾选时只停在删除确认弹窗，不点确定）",
            variable=self.allow_confirm_delete_project,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Label(
            config,
            text="首次运行如果弹出浏览器未登录，请在弹出的浏览器里登录；登录资料会保存在当前目录的“浏览器登录资料”文件夹。",
            foreground="#6b7280",
        ).pack(anchor="w", pady=(6, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill=X, pady=12)
        self.start_button = ttk.Button(actions, text="开始素材起量", command=self.start_material)
        self.start_button.pack(side=LEFT)
        self.roi_button = ttk.Button(actions, text="批量修改 ROI 系数", command=self.start_roi)
        self.roi_button.pack(side=LEFT, padx=8)
        self.delete_project_button = ttk.Button(actions, text="批量删除项目", command=self.start_delete_projects)
        self.delete_project_button.pack(side=LEFT, padx=8)
        self.stop_button = ttk.Button(actions, text="停止", command=self.stop, state="disabled")
        self.stop_button.pack(side=LEFT, padx=8)
        self.retry_failed_button = ttk.Button(actions, text="一键重试跳过及失败账号", command=self.retry_failed_or_skipped, state="disabled")
        self.retry_failed_button.pack(side=LEFT, padx=8)
        self.export_failed_button = ttk.Button(actions, text="导出跳过及失败账号", command=self.export_failed_or_skipped, state="disabled")
        self.export_failed_button.pack(side=LEFT, padx=8)
        ttk.Button(actions, text="清空日志", command=self.clear_log).pack(side=RIGHT)

        progress = ttk.LabelFrame(outer, text="执行进度", padding=8)
        progress.pack(fill=BOTH, expand=True)
        columns = ("seq", "account", "status", "step", "elapsed", "note")
        self.tree = ttk.Treeview(progress, columns=columns, show="headings", height=9)
        for key, text, width in [
            ("seq", "序号", 70),
            ("account", "账户 ID", 170),
            ("status", "状态", 90),
            ("step", "当前步骤", 220),
            ("elapsed", "本步耗时", 100),
            ("note", "备注", 340),
        ]:
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill=BOTH, expand=True)

        log_frame = ttk.LabelFrame(outer, text="日志", padding=8)
        log_frame.pack(fill=BOTH, expand=True, pady=(10, 0))
        self.log_text = Text(log_frame, height=10, font=("Consolas", 10), bg="#111827", fg="#e5e7eb")
        self.log_text.pack(fill=BOTH, expand=True)

    def start_material(self):
        self.last_task_type = "material"
        self.start(task_type="material")

    def start_roi(self):
        self.last_task_type = "roi"
        self.start(task_type="roi")

    def start_delete_projects(self):
        self.last_task_type = "delete"
        self.start(task_type="delete")

    def start(self, task_type="material"):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        if self.current_rpa is not None:
            self.current_rpa.keep_browser_open = False
            self.current_rpa.cleanup_browser()
            self.current_rpa = None
        account_ids = self.parse_account_ids(self.ids_text.get("1.0", END))
        if not account_ids:
            messagebox.showwarning("缺少账户 ID", "请先输入至少一个账户 ID。")
            return
        if task_type == "roi" and not self.roi_value.get().strip():
            messagebox.showwarning("缺少 ROI 系数", "请先输入 ROI 系数。")
            return
        if task_type == "material" and self.allow_submit.get():
            ok = messagebox.askyesno("确认提交", "你已勾选允许点击“确定”提交任务。确定要让工具自动提交吗？")
            if not ok:
                return
        if task_type == "delete":
            if self.allow_confirm_delete_project.get():
                ok = messagebox.askyesno(
                    "确认删除项目",
                    f"你已勾选允许最终确认删除项目。确定要批量删除 {len(account_ids)} 个账户中的项目吗？删除后不可恢复。",
                )
                if not ok:
                    return
            else:
                ok = messagebox.askyesno(
                    "删除测试模式",
                    "当前未勾选允许最终确认删除项目，工具只会选中项目并打开删除确认弹窗，不会点击“确定”。是否继续？",
                )
                if not ok:
                    return
        if task_type == "roi":
            if self.allow_submit.get():
                ok = messagebox.askyesno(
                    "确认修改 ROI",
                    f"你已勾选允许提交，确定要批量修改 {len(account_ids)} 个账户的 ROI 系数为 {self.roi_value.get().strip()} 吗？",
                )
                if not ok:
                    return
            else:
                ok = messagebox.askyesno(
                    "ROI 测试模式",
                    "当前未勾选允许提交，工具只会打开 ROI 编辑弹窗并填入数值，不会点击确定。是否继续？",
                )
                if not ok:
                    return

        self.rows.clear()
        self.failed_accounts = []
        self.skipped_accounts = []
        self.status_by_account = {}
        self.account_ids = account_ids
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, account_id in enumerate(account_ids, 1):
            self.status_by_account[account_id] = "等待中"
            self.rows[account_id] = self.tree.insert("", END, values=(index, account_id, "等待中", "", "", ""))
        self.render_queue()
        self.update_progress_text()

        self.stop_event.clear()
        self.start_button.config(state="disabled")
        self.roi_button.config(state="disabled")
        self.delete_project_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.retry_failed_button.config(state="disabled")
        self.export_failed_button.config(state="disabled")
        rpa = OceanEngineRPA(self.ui_queue, self.stop_event)
        self.current_rpa = rpa
        target = rpa.run
        args = (
            account_ids,
            self.budget.get().strip() or "99999",
            self.duration.get().strip() or "24",
            self.use_system_chrome.get(),
            self.allow_submit.get(),
            self.enable_boost_strength.get(),
        )
        if task_type == "roi":
            target = rpa.run_roi
            args = (
                account_ids,
                self.roi_value.get().strip(),
                self.use_system_chrome.get(),
                self.allow_submit.get(),
            )
        if task_type == "delete":
            target = rpa.run_delete_projects
            args = (
                account_ids,
                self.use_system_chrome.get(),
                self.allow_confirm_delete_project.get(),
            )
        self.worker = threading.Thread(
            target=target,
            args=args,
            daemon=True,
        )
        self.worker.start()

    def stop(self):
        self.stop_event.set()
        if self.current_rpa is not None:
            self.current_rpa.abort()
        self.start_button.config(state="disabled")
        self.delete_project_button.config(state="disabled")
        self.retry_failed_button.config(state="disabled")
        self.export_failed_button.config(state="disabled")
        self.stop_button.config(state="disabled")
        self.append_log("已发送停止指令，当前步骤结束后会停止。")

    def drain_queue(self):
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.append_log(payload)
            elif kind == "status":
                self.update_status(payload)
            elif kind == "summary":
                self.apply_summary(payload)
            elif kind == "finished":
                self.start_button.config(state="normal")
                self.roi_button.config(state="normal")
                self.delete_project_button.config(state="normal")
                self.stop_button.config(state="disabled")
                has_retryable = bool(self.get_failed_or_skipped_accounts())
                self.retry_failed_button.config(state="normal" if has_retryable else "disabled")
                self.export_failed_button.config(state="normal" if has_retryable else "disabled")
        self.root.after(100, self.drain_queue)

    def update_status(self, payload):
        account_id = payload["account_id"]
        row_id = self.rows.get(account_id)
        seq = payload.get("seq") or self.get_account_seq(account_id)
        if not row_id:
            row_id = self.tree.insert("", END, values=(seq, account_id, "", "", "", ""))
            self.rows[account_id] = row_id
        status = payload.get("status", "")
        if status:
            self.status_by_account[account_id] = status
            if status == "失败" and account_id not in self.failed_accounts:
                self.failed_accounts.append(account_id)
            if status == "已跳过" and account_id not in self.skipped_accounts:
                self.skipped_accounts.append(account_id)
        self.tree.item(
            row_id,
            values=(
                seq,
                account_id,
                status,
                payload.get("step", ""),
                payload.get("elapsed", ""),
                payload.get("note", ""),
            ),
        )
        self.tree.see(row_id)
        self.render_queue(current_account=account_id)
        self.update_progress_text(current_seq=seq, total=payload.get("total"))

    def apply_summary(self, payload):
        self.failed_accounts = list(dict.fromkeys(payload.get("failed_accounts", self.failed_accounts)))
        self.skipped_accounts = list(dict.fromkeys(payload.get("skipped_accounts", self.skipped_accounts)))
        self.update_progress_text()
        self.render_queue()
        self.append_log(
            f"汇总：成功 {payload.get('success', 0)} 个，"
            f"跳过 {payload.get('skip', 0)} 个，失败 {payload.get('fail', 0)} 个。"
        )

    def get_account_seq(self, account_id):
        try:
            return self.account_ids.index(account_id) + 1
        except ValueError:
            return ""

    def update_progress_text(self, current_seq=None, total=None):
        total_count = total or len(self.account_ids)
        done_count = sum(1 for status in self.status_by_account.values() if status in {"测试完成", "已完成", "已跳过", "失败", "已停止"})
        success_count = sum(1 for status in self.status_by_account.values() if status in {"测试完成", "已完成"})
        skip_count = sum(1 for status in self.status_by_account.values() if status == "已跳过")
        fail_count = sum(1 for status in self.status_by_account.values() if status == "失败")
        current = current_seq or min(done_count + 1, total_count) if total_count else 0
        self.progress_text.set(
            f"账户 {current}/{total_count}，已完成 {done_count}/{total_count}，"
            f"成功 {success_count}，跳过 {skip_count}，失败 {fail_count}"
        )

    def render_queue(self, current_account=None):
        self.queue_list.config(state="normal")
        self.queue_list.delete("1.0", END)
        for index, account_id in enumerate(self.account_ids, 1):
            status = self.status_by_account.get(account_id, "等待中")
            marker = "○"
            tag = "pending"
            if status in {"测试完成", "已完成"}:
                marker = "✓"
                tag = "success"
            elif status == "已跳过":
                marker = "-"
                tag = "skip"
            elif status == "失败":
                marker = "!"
                tag = "fail"
            elif account_id == current_account or status == "执行中":
                marker = "▶"
                tag = "current"
            line_start = self.queue_list.index(END)
            self.queue_list.insert(END, f"{marker} {index}. {account_id}  {status}\n")
            line_end = self.queue_list.index(END)
            self.queue_list.tag_add(tag, line_start, line_end)
            if tag == "current":
                self.queue_list.see(line_start)
        self.queue_list.config(state="disabled")

    def get_failed_or_skipped_accounts(self):
        targets = set(self.failed_accounts) | set(self.skipped_accounts)
        ordered = [account_id for account_id in self.account_ids if account_id in targets]
        extras = [account_id for account_id in self.failed_accounts + self.skipped_accounts if account_id not in ordered]
        return list(dict.fromkeys(ordered + extras))

    def retry_failed_or_skipped(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        retry_accounts = self.get_failed_or_skipped_accounts()
        if not retry_accounts:
            messagebox.showinfo("没有可重试账号", "当前没有可重试的跳过或失败账号。")
            return
        self.ids_text.delete("1.0", END)
        self.ids_text.insert("1.0", "\n".join(retry_accounts))
        self.start(task_type=self.last_task_type)

    def export_failed_or_skipped(self):
        export_accounts = self.get_failed_or_skipped_accounts()
        if not export_accounts:
            messagebox.showinfo("没有可导出账号", "当前没有可导出的跳过或失败账号。")
            return
        default_name = f"跳过及失败账号_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            title="导出跳过及失败账号",
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        Path(path).write_text("\n".join(export_accounts), encoding="utf-8")
        self.append_log(f"已导出跳过及失败账号：{path}")

    def retry_failed(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        if not self.failed_accounts:
            messagebox.showinfo("没有失败账号", "当前没有可重试的失败账号。")
            return
        self.ids_text.delete("1.0", END)
        self.ids_text.insert("1.0", "\n".join(self.failed_accounts))
        self.start(task_type=self.last_task_type)

    def retry_skipped(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        if not self.skipped_accounts:
            messagebox.showinfo("没有跳过账号", "当前没有可重试的跳过账号。")
            return
        self.ids_text.delete("1.0", END)
        self.ids_text.insert("1.0", "\n".join(self.skipped_accounts))
        self.start(task_type=self.last_task_type)

    def export_failed(self):
        if not self.failed_accounts:
            messagebox.showinfo("没有失败账号", "当前没有可导出的失败账号。")
            return
        default_name = f"失败账号_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            title="导出失败账号",
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        Path(path).write_text("\n".join(self.failed_accounts), encoding="utf-8")
        self.append_log(f"已导出失败账号：{path}")

    def export_skipped(self):
        if not self.skipped_accounts:
            messagebox.showinfo("没有跳过账号", "当前没有可导出的跳过账号。")
            return
        default_name = f"跳过账号_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            title="导出跳过账号",
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        Path(path).write_text("\n".join(self.skipped_accounts), encoding="utf-8")
        self.append_log(f"已导出跳过账号：{path}")

    def append_log(self, message):
        self.log_text.insert(END, f"[{time.strftime('%H:%M:%S')}] {message}\n")
        self.log_text.see(END)

    def clear_log(self):
        self.log_text.delete("1.0", END)

    @staticmethod
    def parse_account_ids(raw):
        values = re.split(r"[\s,，;；]+", raw.strip())
        return [value for value in values if re.fullmatch(r"\d+", value)]


def main():
    root = Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()










