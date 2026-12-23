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
from login_recovery import LoginRecovery
from browser_review import account_tabs, wait_for_user_close
from boost_dates import RANGES
from all_videos import AllVideos
from control_tasks import MODES, run_controls
from error_log import diagnostic, save_log
from boost_result import ClickedOnly, PendingSubmission, SubmissionReview, capture_task, confirm_submission
from boost_flow import BoostFlow, DEFAULT_BUDGET, DEFAULT_HOURS, validate_values, verify_account
from material_selection import MaterialSelector


from run_history import Round, attach
APP_VERSION = "V2.10.0"
WIN10_COMPAT = os.environ.get("OCEANENGINE_RPA_WIN10_COMPAT") == "1"
APP_PROFILE_NAME = "OceanEngineMaterialRPA-Win10" if WIN10_COMPAT else "OceanEngineMaterialRPA"
USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / APP_PROFILE_NAME / "浏览器登录资料"
MANAGE_URL_PREFIX = "https://ad.oceanengine.com/ad/web/std/manage?aadvid="


class SkipAccount(Exception):
    pass


from project_ops import ProjectOps, identity, projects
from work_pool import parallel


class OceanEngineRPA(ProjectOps):
    def __init__(self, ui_queue, stop_event, storage_state_path=None, sequence_offset=0, total_accounts=0):
        self.ui_queue = ui_queue
        self.stop_event = stop_event
        self.storage_state_path = storage_state_path
        self.sequence_offset = sequence_offset
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.keep_browser_open = False
        self.abort_requested = False
        self.pause = threading.Event()
        self.session = None
        self.feedback = lambda error: None
        self.adaptive = self.close_materials = False
        self.active_seq = None
        self.emergency = threading.Event()
        self.budget_guards = []
        self.spend_range = RANGES[0]
        self.all_videos = False
        self.auto_close = True
        self.close_boost_pages = False
        self.total_accounts = total_accounts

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
                "event_time": time.monotonic(),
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

    def run(self, account_ids, budget, duration, use_system_chrome, allow_submit, enable_boost_strength, verify_history=False):
        self.single("material", account_ids, (budget, duration, allow_submit, enable_boost_strength, verify_history), use_system_chrome)

    def run_roi(self, account_ids, roi_value, use_system_chrome, allow_submit):
        self.single("roi", account_ids, (roi_value, allow_submit), use_system_chrome)

    def run_delete_projects(self, account_ids, use_system_chrome, allow_confirm_delete):
        self.single("delete", account_ids, (allow_confirm_delete,), use_system_chrome)

    def run_ad_toggle(self, account_ids, target_state, use_system_chrome, allow_toggle):
        self.single("ad_toggle", account_ids, (target_state, allow_toggle), use_system_chrome)

    def run_select_materials(self, account_ids, use_system_chrome, confirm_delete=False):
        self.single("select_materials", account_ids, (confirm_delete,), use_system_chrome)

    def single(self, kind, ids, args, chrome):
        try:
            self.emit("summary", self.run_worker(kind, ids, args, chrome))
        except Exception:
            self.log("任务中断 " + traceback.format_exc())
            self.stop_event.set()
        finally:
            self.cleanup_browser()
            self.emit("finished", None)

    def run_worker(self, task_type, account_ids, task_args, use_system_chrome):
        if task_type == "controls":
            return run_controls(self, account_ids, use_system_chrome, *task_args, worker=True)
        self.close_boost_pages = ((task_type == "material" and self.auto_close)
                                  or (task_type == "select_materials" and self.close_materials))
        summary = {"success": 0, "skip": 0, "fail": 0, "stopped": 0, "failed_accounts": [], "skipped_accounts": []}
        try:
            self.open_browser(use_system_chrome)
            if not self.total_accounts:
                self.total_accounts = len(account_ids)
            for local_index, account_id in enumerate(account_ids, 1):
                self.active_seq = self.sequence_offset + local_index
                if self.stop_event.is_set():
                    self.status(account_id, "已停止", "停止执行", note="用户停止")
                    summary["stopped"] += 1
                    if isinstance(account_ids,list):
                        for waiting in account_ids[local_index:]:
                            self.status(waiting,"已取消","未执行")
                            summary["stopped"] += 1
                    break
                try:
                    self.check_stop()
                    if task_type == "material":
                        self.process_account(account_id, *task_args)
                    elif task_type == "roi":
                        self.process_roi_account(account_id, *task_args)
                    elif task_type == "delete":
                        self.process_delete_project_account(account_id, *task_args)
                    elif task_type == "ad_toggle":
                        self.process_ad_toggle_account(account_id, *task_args)
                    elif task_type == "select_materials":
                        self.process_select_materials_account(account_id, *task_args)
                    else:
                        raise RuntimeError(f"不支持的并发任务类型：{task_type}")
                    if self.session:
                        self.session.outcome(account_id, "已完成" if self.session.mode=="提交" else "测试完成",self.pause,self.log)
                    self.feedback("")
                    summary["success"] += 1
                except PendingSubmission as exc:
                    self.record_pending(summary, account_id, exc)
                    self.record_error(account_id, exc, "待核实")
                except SkipAccount as exc:
                    self.status(account_id, "已跳过", "跳过账户", note=str(exc))
                    summary["skip"] += 1
                    summary["skipped_accounts"].append(account_id)
                except Exception as exc:
                    if self.stop_event.is_set():
                        self.status(account_id, "已停止", "停止执行", note="用户停止")
                        summary["stopped"] += 1
                        if isinstance(account_ids,list):
                            for waiting in account_ids[local_index:]:
                                self.status(waiting,"已取消","未执行")
                                summary["stopped"] += 1
                        break
                    message = str(exc).partition("\n")[0] or type(exc).__name__
                    self.record_error(account_id, exc, "失败")
                    self.feedback(message)
                    self.status(account_id, "失败", "账户处理失败", note=message)
                    self.log(diagnostic(exc, account_id, "账户处理失败"))
                    summary["fail"] += 1
                    summary["failed_accounts"].append(account_id)
                finally:
                    if self.close_boost_pages:
                        more = local_index < len(account_ids) and not self.stop_event.is_set()
                        self.close_completed(account_id, self.page, more)
        finally:
            self.emit("worker_finished", summary)
        return summary

    def process_select_materials_account(self, account_id, confirm_delete=False):
        self.check_stop()
        if not self.close_materials:
            self.page = self.context.new_page()
        self.page.set_default_timeout(10_000)
        self.keep_browser_open = True
        with self.timed_step(account_id, "打开账户并等待加载"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
            self.open_and_wait_for_interactive_manage_page(account_id)
        with self.timed_step(account_id, "打开首个项目的视频素材"):
            self.guard_account(account_id)
            row = projects(self.page).first
            key = identity(row)
            row.locator(".oc-promotion-product-adinfo-name").click(timeout=5000)
            def check_target():
                self.guard_account(account_id)
                drawer = self.page.locator(".ovui-drawer:visible").filter(
                    has_text=re.compile(rf"项目ID\s*[:：]\s*{key}(?!\d)"))
                if drawer.count() != 1 or not drawer.filter(has_text="素材名称和ID").count():
                    raise RuntimeError("素材面板与项目不一致")
        with self.timed_step(account_id, "跨页勾选重复投放及审核不通过素材"):
            selector = MaterialSelector(self.page, self.stop_event, self.log)
            selector.guard = check_target
            result = selector.select_all_pages()
        note = (f"已勾选 {result['selected']} 条；重复投放 {result['duplicate']} 条，"
                f"审核不通过 {result['rejected']} 条（可重叠）；{result['pages']} 页")
        if confirm_delete:
            with self.timed_step(account_id, "核对并确认删除问题素材"):
                result['submitted_delete'] = selector.delete_selected(result, confirmed=True)
                if self.close_materials and result['submitted_delete']:
                    try:
                        self.page.locator(".ovui-modal:visible").filter(has_text="确定要删除吗").wait_for(state="hidden", timeout=10000)
                        check_target()
                        if set(result["materials"]).intersection(selector.scan_all_pages()):
                            raise RuntimeError("删除后列表仍有目标素材")
                    except Exception as exc:
                        raise PendingSubmission(f"请核实素材删除结果 {exc}") from exc
            if result['submitted_delete']:
                self.status(account_id, "已完成", "已核实删除" if self.close_materials else "已点击确定，未核实", note=note)
                self.log(f"{account_id}：已完成删除确认点击，自动关页={self.close_materials}。")
            else:
                self.status(account_id, "已完成", "没有问题素材，无需删除", note="未点击删除按钮")
                self.log(f"{account_id}：没有问题素材，无需删除。")
        else:
            self.status(account_id, "测试完成", "问题素材已勾选，未删除", note=note)
            self.log(f"{account_id}：{note}。自动关页={self.close_materials}。")
        return result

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
            extra_options = {"channel": "chrome"} if use_system_chrome else {}
            try:
                self.browser = self.playwright.chromium.launch(**launch_options, **extra_options)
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

    def process_account(self, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history=False):
        self.check_stop()
        if self.keep_browser_open or self.page.is_closed():
            previous = self.page
            self.page = self.context.new_page()
            self.page.set_default_timeout(10_000)
            self.budget_guards.clear()
            if not previous.is_closed():
                try:
                    previous.close()
                    self.log("已释放上一账户标签页，仅保留当前账户。")
                except Exception as exc:
                    self.log(f"释放上一账户标签页失败：{exc}")
        self.keep_browser_open = True
        with account_tabs(self.page, account_id, self.log):
            return self._run_account(account_id, budget, duration, allow_submit, enable_boost_strength, verify_history)

    def _run_account(self, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history):
        self.status(account_id, "执行中", "准备开始")

        with self.timed_step(account_id, "打开账户链接"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)

        with self.timed_step(account_id, "等待页面加载/登录"):
            if self.all_videos:
                self.open_and_wait_for_interactive_manage_page(account_id)
            elif not self.open_and_wait_for_manage_page(account_id):
                raise SkipAccount("未找到素材起量入口，请核对项目资格或页面变化")

        validate_values(budget, duration)
        verify_account(self.page.url, account_id)
        flow = BoostFlow(self.page, self.check_stop, self.log, self.spend_range)
        with flow.handle_guides():
            if self.all_videos:
                result = AllVideos(self, account_id).run(
                    budget, duration, enable_boost_strength, allow_submit, verify_history)
                if not result:
                    raise SkipAccount("所有项目均无可起量视频或入口不可用")
                return result
            return self.run_boost_form(flow, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history)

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

    def record_error(self, account, exc, state):
        if self.session:
            self.session.outcome(account,state,self.pause,self.log)
            try:
                self.session.diag.capture(self.page,account,exc,state)
            except Exception as error:
                self.log(f"诊断记录失败 {error}")

    def record_pending(self, summary, account_id, exc):
        self.log(diagnostic(exc, account_id, "提交结果异常"))
        summary["pending"] = summary.get("pending", 0) + 1
        step = "已点击确定" if isinstance(exc, ClickedOnly) else "请查看调控记录"
        state = "部分完成" if "勿整户重试" in str(exc) and not re.search(r"处理 0 批|完成 0 批",str(exc)) else "待核实"
        self.status(account_id, state, step, note=str(exc))
        self.log(f"{account_id}：{exc}。已排除在一键重试之外。")

    def run_boost_form(self, flow, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history=False):
        with self.timed_step(account_id, "悬停素材起量并新建任务"):
            self.open_material_scale_menu()
            item = self.find_new_task_menu_item()
            if item is None:
                raise RuntimeError("没有找到新建任务")
            if self.is_disabled_menu_item(item):
                raise SkipAccount("新建任务为灰色")
            self.check_stop()
            item.click(timeout=5000)
            flow.form.wait_for(timeout=15000)

        if self.session and self.session.resumed:
            prior = self.session.data["batches"]
            for b in prior:
                if b["key"]["account"] == account_id:
                    self.session.recover(flow.page,account_id,b["key"]["project"])
                    self.status(account_id,"已完成","原批次已处理，跳过重复提交")
                    return True
        with self.timed_step(account_id, f"按{self.spend_range}消耗降序添加最多 100 条视频"):
            selected = flow.add_top_videos()
        with self.timed_step(account_id, "填写并核对起量参数"):
            flow.fill(budget, duration, enable_boost_strength)
        guard = flow.controls.budget_guard
        # 真实提交仍需保存任务标识，以防明确超限后补交时重复创建。
        key = capture_task(flow, account_id, selected) if allow_submit or verify_history else None
        if self.session:
            self.session.scan(account_id,"首个项目",[{1:selected}],budget)
        after = attach(flow,self,key,selected) if allow_submit else None
        review = SubmissionReview(self, flow, key) if verify_history else guard
        try:
            if not flow.finish(account_id, selected, budget, duration, enable_boost_strength, allow_submit):
                self.budget_guards.append(review)
                self.status(account_id, "测试完成", "已填表，未提交",
                            note=f"已添加 {len(selected)} 条视频，{guard.label} {guard.amount} 元")
                return True
            self.log(f"{account_id}：已点击确定，{guard.label} {guard.amount} 元，等待平台结果。")
            result = confirm_submission(self, flow, key, selected, duration, enable_boost_strength,
                                        verify_history=verify_history)
        except PendingSubmission:
            self.budget_guards.append(review)
            raise
        except Exception as exc:
            if after and any(b["key"]["account"] == account_id for b in self.session.data["batches"]):
                raise PendingSubmission("点击后出现异常，禁止整户重试") from exc
            raise
        if after:
            after(result)
        self.status(account_id, "已完成", "账户处理完成", note=result)
        self.log(f"{account_id}：{result}。")
        return True

    def open_and_wait_for_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                return self.wait_for_manage_page_ready(account_id, load_timeout_seconds=20)
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
                    continue
                raise RuntimeError("界面加载超时")
        return False

    def open_and_wait_for_interactive_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                self.wait_for_manage_page_interactive(account_id, load_timeout_seconds=20)
                return
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
                    continue
                raise RuntimeError("界面加载超时")

    def wait_for_manage_page_interactive(self, account_id, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        recovery = LoginRecovery(self.page, MANAGE_URL_PREFIX + str(account_id), self.log)
        login_deadline = time.time() + 300
        loading_started_at = None
        stable_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.page.is_closed():
                raise RuntimeError("任务页已关闭")
            if recovery.poll() or self.close_activation_time_modal():
                loading_started_at = None
                stable_started_at = None
                time.sleep(0.5)
                continue
            if self.page.url.startswith(MANAGE_URL_PREFIX.split("?")[0]):
                verify_account(self.page.url, account_id)
            if self.page.get_by_text(re.compile(r"^(无权访问该账户|暂无该账户权限|账户已被封禁|无权限访问该账户)$")).filter(visible=True).count():
                raise RuntimeError("账户无权限或已停用，请检查登录账户")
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
                elif time.time() - stable_started_at >= 0.4:
                    return
            time.sleep(.2 if manage_loaded else .5)
        raise RuntimeError("等待页面加载超时：5 分钟内没有进入投放管理页面")

    def wait_for_manage_page_ready(self, account_id, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        recovery = LoginRecovery(self.page, MANAGE_URL_PREFIX + str(account_id), self.log)
        login_deadline = time.time() + 300
        page_ready_at = None
        loading_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.page.is_closed():
                raise RuntimeError("任务页已关闭")
            if recovery.poll() or self.close_activation_time_modal():
                page_ready_at = None
                loading_started_at = None
                time.sleep(0.5)
                continue
            if self.page.url.startswith(MANAGE_URL_PREFIX.split("?")[0]):
                verify_account(self.page.url, account_id)
            if self.page.get_by_text(re.compile(r"^(无权访问该账户|暂无该账户权限|账户已被封禁|无权限访问该账户)$")).filter(visible=True).count():
                raise RuntimeError("账户无权限或已停用，请检查登录账户")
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
                if self.has_material_scale_button():
                    return True
                if self.has_project_table_finished_loading():
                    if page_ready_at is None:
                        page_ready_at = time.time()
                        self.log("页面已加载完成，正在检查是否存在素材起量按钮...")
                    elif time.time() - page_ready_at >= 8:
                        self.close_activation_time_modal()
                        return False
            time.sleep(.2 if manage_loaded else .5)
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
        self.check_stop()
        self.page.get_by_role("button", name="素材起量", exact=True).first.hover(timeout=8000)
        self.wait_for_new_task_menu(timeout_ms=5000)

    def has_material_scale_button(self):
        button = self.page.get_by_role("button", name="素材起量", exact=True).first
        return button.is_visible()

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

    def get_ad_switch_descriptors(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0
              && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const enabled = el => {
            const node = el.closest('.oc-switch, .ovui-switch, [role="switch"], button[aria-checked]') || el;
            const checked = normalize(node.getAttribute('aria-checked') || el.getAttribute('aria-checked')).toLowerCase();
            if (checked === 'true') return true;
            if (checked === 'false') return false;
            const input = node.querySelector('input[type="checkbox"]') || (node.matches('input[type="checkbox"]') ? node : null);
            if (input) return !!input.checked;
            const cls = normalize(node.className || el.className || '').toLowerCase();
            if (/\\b(checked|open|active|on)\\b/.test(cls)) return true;
            if (/\\b(off|close|closed|disabled)\\b/.test(cls)) return false;
            const style = window.getComputedStyle(node);
            if (style.backgroundColor.includes('0, 85, 255') || style.backgroundColor.includes('22, 100, 255')) return true;
            const knob = node.querySelector('.ovui-switch__handle, [class*="handle"], [class*="Handler"]');
            if (knob) {
              const rect = node.getBoundingClientRect();
              const knobRect = knob.getBoundingClientRect();
              return (knobRect.left + knobRect.right) / 2 > (rect.left + rect.right) / 2;
            }
            return null;
          };
          const selectors = "[role='row'], tr, .arco-table-tr, .ovui-tr, [class*='table-row'], [class*='tableRow']";
          const rows = Array.from(document.querySelectorAll(selectors)).filter(visible);
          const seen = new Set();
          const result = [];
          for (const row of rows) {
            const text = normalize(row.textContent);
            const switchNodes = Array.from(row.querySelectorAll(
              '.oc-switch, .ovui-switch, [role="switch"], button[aria-checked]'
            )).filter(visible);
            const sw = switchNodes.find(item => item.matches('.ovui-switch, [role="switch"], button[aria-checked]')) || switchNodes[0];
            if (!sw || seen.has(sw)) continue;
            if (text.includes('项目名称') && !text.includes('ID:')) continue;
            if (!/ID\\s*[:：]\\s*\\d+/.test(text)) continue;
            seen.add(sw);
            result.push({enabled: enabled(sw), text: text.slice(0, 260)});
          }
          return result.map((item, row_index) => ({...item, row_index}));
        }
        """
        return self.page.evaluate(script)

    def wait_for_submit_result(self, guard=None, *, reconcile=False):
        deadline = time.time() + (8 if reconcile else 30)
        while time.time() < deadline:
            self.check_stop()
            visible_message = self.get_visible_submit_message()
            if guard is not None and "创建成功" not in (visible_message or ""):
                changed = guard.poll()
                if changed:
                    if reconcile:
                        return "lowered"
                    raise RuntimeError(f"平台提示预算上限，已回填 {guard.amount} 元，未再次提交，请核对")
                if reconcile and changed is None and not (visible_message and "创建" in visible_message and "失败" in visible_message):
                    return "lookup"
            if visible_message and ("创建失败" in visible_message or ("失败" in visible_message and "创建" in visible_message)):
                if reconcile:
                    self.log(f"平台提示：{visible_message[:100]}")
                    return "rejected"
                raise RuntimeError(f"页面提示创建失败：{visible_message}")
            if visible_message and ("任务创建成功" in visible_message or "创建成功" in visible_message):
                return "success"
            time.sleep(0.25)
        if reconcile:
            return "lookup"
        raise PendingSubmission("提交结果待核实，请先查看后台任务，避免重复提交")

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

    def check_stop(self):
        while self.pause.is_set() and not self.stop_event.wait(.15):
            if self.abort_requested:
                break
        if self.emergency.is_set() or self.stop_event.is_set() or self.abort_requested:
            raise RuntimeError("用户停止执行")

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

    def abort(self):
        """只设置中止标记；浏览器必须由创建它的后台线程负责关闭。"""
        self.abort_requested = True
        self.keep_browser_open = False

    @staticmethod
    def format_elapsed(seconds):
        if seconds < 1:
            return f"{int(seconds * 1000)}ms"
        return f"{seconds:.1f}秒"


from desktop_view import DesktopView
from desktop_schedule import ScheduleView


class App(DesktopView, ScheduleView):
    def __init__(self, root):
        self.root = root
        self.ui_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.emergency_event = threading.Event()
        self.batch_run = self.batch_draft = self.last_groups = None
        self.worker = None
        self.current_rpa = None
        self.current_rpas = []
        self.parallel_summaries = []
        self.rows = {}
        self.account_starts = {}
        self.account_ids = []
        self.failed_accounts = []
        self.skipped_accounts = []
        self.status_by_account = {}
        self.budget = StringVar(value=DEFAULT_BUDGET)
        self.duration = StringVar(value=DEFAULT_HOURS)
        self.roi_submit = BooleanVar(value=False)
        self.close_materials = BooleanVar(value=False)
        self.roi_value = StringVar(value="1.25")
        self.use_system_chrome = BooleanVar(value=False)
        self.allow_submit = BooleanVar(value=False)
        self.verify_history = BooleanVar(value=False)
        self.spend_range = StringVar(value=RANGES[0])
        self.all_videos = BooleanVar(value=False)
        self.auto_close = BooleanVar(value=True)
        self.task_filter = StringVar(value=MODES[0])
        self.confirm_tasks = BooleanVar(value=False)
        self.enable_boost_strength = BooleanVar(value=True)
        self.allow_confirm_delete_project = BooleanVar(value=False)
        self.ad_target_state = StringVar(value="暂停")
        self.allow_ad_toggle = BooleanVar(value=False)
        self.confirm_delete_materials = BooleanVar(value=False)
        self.concurrency = StringVar(value="2")
        self.last_task_type = "material"
        self.setup_tools(APP_DIR if getattr(sys,"frozen",False) else Path(os.getenv("JULIANG_TEST_HOME",APP_DIR)), APP_VERSION)
        self.setup_view(APP_VERSION)
        self.root.after(100, self.drain_queue)

    def update_video_mode(self):
        self.range_box.config(state="disabled" if self.all_videos.get() else "readonly")
        self.sync_schedule_controls()

    def refresh_login(self):
        if self.is_running or self.is_loop_waiting:
            return
        ids = self.parse_account_ids(self.ids_text.get("1.0", END))
        if not ids:
            messagebox.showwarning("刷新登录态", "请先输入一个账户 ID。")
            return
        self.stop_event.clear()
        self.session = None
        self.pause.clear()
        self.received_summary = False
        self.round_ids = []
        self.lock_inputs()
        self.is_running = True
        self._set_banner_style("running")
        self.loop_banner_title_var.set("刷新登录态")
        self.loop_banner_detail_var.set("请在浏览器中登录，进入首个账户后自动关闭。")
        rpa = self.current_rpa = OceanEngineRPA(self.ui_queue, self.stop_event)
        self.current_rpas = [rpa]
        chrome = self.use_system_chrome.get()

        def refresh():
            try:
                rpa.open_browser(chrome)
                rpa.page.goto(MANAGE_URL_PREFIX + ids[0], wait_until="domcontentloaded", timeout=60000)
                rpa.open_and_wait_for_interactive_manage_page(ids[0])
                verify_account(rpa.page.url, ids[0])
                rpa.log("登录态已确认，下次执行将读取当前登录资料。")
            except Exception as exc:
                rpa.log(diagnostic(exc, ids[0], "刷新登录态"))
            finally:
                rpa.cleanup_browser()
                rpa.emit("finished", None)
        self.worker = threading.Thread(target=refresh, daemon=True)
        self.worker.start()

    def open_batches(self, groups=None):
        if self.is_running or self.is_loop_waiting or (self.worker and self.worker.is_alive()):
            return
        from batch_editor import BatchEditor
        return BatchEditor(self, groups)

    def start_material(self):
        self.start(task_type="material")

    def start_roi(self):
        self.start(task_type="roi")

    def start_controls(self):
        self.start(task_type="controls")

    def start_delete_projects(self):
        self.start(task_type="delete")

    def start_ad_toggle(self):
        self.start(task_type="ad_toggle")

    def start_select_materials(self):
        self.start(task_type="select_materials")

    def start(self, task_type="material", manual_retry=False):
        if self.is_loop_waiting or (self.worker and self.worker.is_alive()):
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        if self.current_rpa is not None:
            # 上轮由创建浏览器的线程在用户关窗后完成清理。
            self.current_rpa = None
        account_ids = self.parse_account_ids(self.ids_text.get("1.0", END), self.append_log)
        if not account_ids:
            messagebox.showwarning("缺少账户 ID", "请先输入至少一个账户 ID。")
            return
        plan = None
        concurrency, mode, confirmed = 1, None, False
        if task_type == "controls":
            mode, confirmed = self.task_filter.get(), self.confirm_tasks.get()
            self.confirm_tasks.set(False)
            if mode not in MODES:
                messagebox.showwarning("调控任务", "请选择有效的任务状态")
                return
            if confirmed:
                risk = "包含进行中的任务，删除后将停止调控。\n" if mode != MODES[0] else ""
                if not messagebox.askyesno(
                    "确认删除调控任务",
                    f"将删除 {len(account_ids)} 个账户各自首个项目下全部分页中匹配的素材起量任务。\n"
                    f"范围：{mode}。\n{risk}删除不可恢复，确定继续吗？", default="no"):
                    return
            self.append_log(f"调控任务 · {mode} · 各账户首个项目全部分页 · {'实际删除' if confirmed else '仅预览'}")
        if task_type == "roi" and (not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", self.roi_value.get().strip())
                                   or float(self.roi_value.get()) <= 0):
            messagebox.showwarning("缺少 ROI 系数", "ROI 系数须为正数。")
            return
        if task_type == "ad_toggle" and self.ad_target_state.get() not in {"暂停", "开启"}:
            messagebox.showwarning("缺少目标状态", "请选择广告目标状态：暂停或开启。")
            return
        try:
            concurrency = max(1, min(5, int(self.concurrency.get().strip() or "2")))
        except ValueError:
            messagebox.showwarning("并发数错误", "并发数请输入 1 到 5 的整数。")
            return
        if task_type == "select_materials":
            deleting = self.confirm_delete_materials.get()
            if not messagebox.askyesno(
                "确认批量删除问题素材" if deleting else "批量勾选问题素材",
                f"将处理 {len(account_ids)} 个账户，各账户当前列表首个项目的视频素材全部分页。\n"
                + ("已勾选确认删除：将永久删除重复投放或审核不通过的素材，不可恢复。是否继续？"
                   if deleting else f"只选中问题素材，不删除。自动关页={self.close_materials.get()}。是否继续？"), default="no",
            ):
                return
        if task_type == "material":
            try:
                validate_values(self.budget.get().strip(), self.duration.get().strip())
                plan = self.build_schedule_config()
                self.limits()
                if self.scan_only:
                    self.all_videos.set(True)
                    self.update_video_mode()
                    self.allow_submit.set(False)
                if manual_retry:
                    plan.run_immediately = True
                    plan.repeat_enabled = False
                    plan.auto_retry_count = 0
            except ValueError as exc:
                messagebox.showwarning("起量参数错误", str(exc))
                return
            scope = (f"将处理 {len(account_ids)} 个账户下全部项目的所有可选视频，每 100 条拆一个任务。\n"
                     "每个任务单独使用下方预算，不均分。任务越多，总预算越高。\n"
                     if self.all_videos.get() else
                     f"将实际提交 {len(account_ids)} 个账户的起量任务，每个账户按{self.spend_range.get()}消耗降序选最多 100 条视频。\n")
            if self.allow_submit.get() and not messagebox.askyesno(
                "确认提交",
                ("继续原轮次，先核实未确认批次。\n" if self.resume_path else "") +
                scope + plan.describe() + "。\n" +
                ("定时循环会持续创建新任务，直到手动停止。\n" if plan.repeat_enabled else "") +
                f"按账户表单填写起量预算或起量日预算 {self.budget.get()} 元（日预算按天计算），时长 {self.duration.get()} 小时，"
                f"提高起量力度或放量探索：{'开启' if self.enable_boost_strength.get() else '关闭'}。\n如平台明确拒绝超限预算且后台核实无同名任务，将按上限补交一次。确定提交吗？", default="no",
            ):
                return
        if task_type == "delete":
            if self.allow_confirm_delete_project.get():
                ok = messagebox.askyesno(
                    "确认删除项目",
                    f"你已勾选允许最终确认删除项目。确定删除 {len(account_ids)} 个账户各自首个项目吗？删除后不可恢复。", default="no",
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
            if self.roi_submit.get():
                ok = messagebox.askyesno(
                    "确认修改 ROI",
                    f"你已勾选允许提交，确定要批量修改 {len(account_ids)} 个账户的 ROI 系数为 {self.roi_value.get().strip()} 吗？", default="no",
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

        if task_type == "ad_toggle":
            target_state = self.ad_target_state.get()
            if self.allow_ad_toggle.get():
                ok = messagebox.askyesno(
                    "确认修改广告状态",
                    f"你已勾选允许实际修改广告状态。确定要批量将 {len(account_ids)} 个账户当前页的广告切换为“{target_state}”吗？", default="no",
                )
                if not ok:
                    return
            else:
                ok = messagebox.askyesno(
                    "广告状态识别模式",
                    f"当前未勾选实际修改，工具只会识别 {len(account_ids)} 个账户的广告状态，不会点击开关。是否继续？",
                )
                if not ok:
                    return

        self.last_groups = None
        self.last_scan = self.scan_only
        self.last_task_type = task_type
        self.last_settings = self.snapshot_settings()
        self.last_settings["confirm_tasks"] = confirmed
        for flag in ("allow_submit","roi_submit","confirm_delete_materials","allow_confirm_delete_project","allow_ad_toggle","confirm_tasks"):
            if flag != dict(material="allow_submit",roi="roi_submit",select_materials="confirm_delete_materials",
                            delete="allow_confirm_delete_project",ad_toggle="allow_ad_toggle",controls="confirm_tasks")[task_type]:
                self.last_settings[flag] = False
        self.reset_accounts(account_ids)
        self.begin_session(task_type, plan, concurrency, mode, confirmed)

    def reset_accounts(self, account_ids):
        self.rows.clear()
        self.account_starts.clear()
        self.failed_accounts = []
        self.skipped_accounts = []
        self.status_by_account = {}
        self.account_ids = account_ids
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, account_id in enumerate(account_ids, 1):
            self.status_by_account[account_id] = "等待中"
            self.rows[account_id] = self.tree.insert("", END, values=(index, account_id, "等待中", "", "", "", ""))
        self.render_queue()
        self.update_progress_text()

        self.stop_event.clear()
        self.emergency_event.clear()
        self.pause.clear()
        self.session = None
        self.on_accounts_modified()

    def dispatch(self, account_ids, task_type, concurrency, mode, confirmed):
        rpa = OceanEngineRPA(self.ui_queue, self.stop_event)
        self.current_rpa = rpa
        snapshot = self.session.data["settings"] if self.batch_run else None
        def setting(name):
            return snapshot[name] if snapshot is not None else getattr(self,name).get()
        submit = self.batch_run.submit if self.batch_run else self.allow_submit.get()
        rpa.close_materials = self.close_materials.get()
        rpa.emergency = self.emergency_event
        rpa.pause, rpa.adaptive = self.pause, setting('adaptive')
        rpa.session = self.session
        if task_type == "material":
            rpa.spend_range = setting('spend_range')
            rpa.all_videos = setting('all_videos')
            rpa.auto_close = setting('auto_close')
            self.append_log(f"起量设置：{'全项目视频，每批独立预算' if rpa.all_videos else rpa.spend_range}，自动关页={rpa.auto_close}，"
                            f"提交={submit}，核验={setting('verify_history')}")
        self.current_rpas = []
        self.parallel_summaries = []
        target = rpa.run
        args = (
            account_ids,
            setting('budget').strip(),
            setting('duration').strip(),
            setting('use_system_chrome'),
            submit,
            setting('enable_boost_strength'),
            setting('verify_history'),
        )
        if task_type == "controls":
            target = run_controls
            args = (rpa, account_ids, setting('use_system_chrome'), mode, confirmed)
        if task_type == "roi":
            target = rpa.run_roi
            args = (
                account_ids,
                self.roi_value.get().strip(),
                setting('use_system_chrome'),
                self.roi_submit.get(),
            )
        if task_type == "delete":
            target = rpa.run_delete_projects
            args = (
                account_ids,
                setting('use_system_chrome'),
                self.allow_confirm_delete_project.get(),
            )
        if task_type == "ad_toggle":
            target = rpa.run_ad_toggle
            args = (
                account_ids,
                self.ad_target_state.get(),
                setting('use_system_chrome'),
                self.allow_ad_toggle.get(),
            )
        if task_type == "select_materials":
            target = rpa.run_select_materials
            args = (account_ids, setting('use_system_chrome'), self.confirm_delete_materials.get())
        if concurrency > 1:
            self.worker = threading.Thread(
                target=self.run_parallel_task,
                args=(task_type, account_ids, args, concurrency, setting('use_system_chrome')),
                daemon=True,
            )
        else:
            self.current_rpas = [rpa]
            self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()
        for var in (self.allow_submit, self.roi_submit, self.confirm_delete_materials,
                    self.allow_ad_toggle, self.allow_confirm_delete_project):
            if not self.plan or not (self.plan.repeat_enabled or self.plan.auto_retry_count):
                var.set(False)

    def run_parallel_task(self, task_type, account_ids, args, concurrency, use_system_chrome):
        parallel(self, task_type, account_ids, args, concurrency, use_system_chrome, OceanEngineRPA)

    def parallel_task_args(self, task_type, args):
        if task_type == "controls":
            return args[3:5]
        if task_type == "material":
            return (args[1], args[2], args[4], args[5], args[6] if len(args) > 6 else False)
        if task_type == "roi":
            return (args[1], args[3])
        if task_type == "delete":
            return (args[2],)
        if task_type == "ad_toggle":
            return (args[1], args[3])
        if task_type == "select_materials":
            return (args[2],)
        return args

    def append_parallel_log(self, summary):
        self.ui_queue.put(("log", "并发账户处理结束。"
            f"成功 {summary['success']} 个，跳过 {summary['skip']} 个，失败 {summary['fail']} 个"
            + (f"，待核实 {summary['pending']} 个。" if summary.get("pending") else "。")))

    def emergency_stop(self):
        self.emergency_event.set()
        self.stop_event.set()
        self.pause.clear()
        self.stop()
        self.append_log("紧急停止已生效，禁止后续确认。已发出的请求无法撤销。")

    def stop(self):
        self.stop_event.set()
        self.pause.clear()
        if self.emergency_event.is_set():
            self.emergency.config(state="disabled")
        self.pause_button.config(state="disabled",text="暂停")
        if self.is_loop_waiting:
            self.end_session()
            self.append_log("已取消定时等待。")
            return
        self.global_stop.config(state="disabled")
        for rpa in list(self.current_rpas or ([self.current_rpa] if self.current_rpa else [])):
            rpa.abort()
        self.start_button.config(state="disabled")
        self.delete_project_button.config(state="disabled")
        self.tasks_button.config(state="disabled")
        self.ad_toggle_button.config(state="disabled")
        self.select_materials_button.config(state="disabled")
        self.retry_failed_button.config(state="disabled")
        self.export_failed_button.config(state="disabled")
        self.stop_button.config(state="disabled")
        self.append_log("正在停止，当前操作结束后将关闭任务浏览器。")

    def drain_queue(self):
        # 限制单次事件循环的工作量，保留消息顺序，合并账户列表重绘。
        refresh = None
        for _ in range(80):
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.append_log(payload)
            elif kind == "status":
                self.update_status(payload, redraw=False)
                refresh = payload["account_id"]
            elif kind == "tray":
                payload()
                if self.exiting:
                    return
            elif kind == "summary":
                self.received_summary = True
                self.apply_summary(payload)
                refresh = None
            elif kind == "worker_finished":
                self.parallel_summaries.append(payload)
            elif kind == "finished":
                self.finish_round()
        if refresh is not None:
            self.render_queue(current_account=refresh)
        self.refresh_elapsed()
        if self.pause.is_set():
            self.show_pause()
        if self.is_running:
            self.refresh_metrics()
        self.root.after(100 if self.ui_queue.empty() else 5, self.drain_queue)

    @staticmethod
    def format_elapsed(seconds):
        minutes, seconds = divmod(max(0, int(seconds)), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{seconds:02}"

    def refresh_elapsed(self):
        now = time.monotonic()
        for account, start in self.account_starts.items():
            row = self.rows[account]
            value = self.format_elapsed(now - start)
            if self.tree.set(row, "total_elapsed") != value:
                self.tree.set(row, "total_elapsed", value)

    def update_status(self, payload, *, redraw=True):
        account_id = payload["account_id"]
        if self.batch_run:
            label = self.batch_run.labels[account_id]
            payload = dict(payload, note=f"{label}  {payload.get('note', '')}")
        row_id = self.rows.get(account_id)
        seq = self.get_account_seq(account_id) or payload.get("seq")
        if not row_id:
            row_id = self.tree.insert("", END, values=(seq, account_id, "", "", "", "", ""))
            self.rows[account_id] = row_id
        status = payload.get("status", "")
        # 用工作线程的事件时间，避免界面排队影响最终耗时。后台回查不重启计时。
        now = payload.get("event_time", time.monotonic())
        if status == "执行中":
            self.account_starts.setdefault(account_id, now)
        total_elapsed = self.tree.set(row_id, "total_elapsed")
        if account_id in self.account_starts:
            total_elapsed = self.format_elapsed(now - self.account_starts[account_id])
            if status and status != "执行中":
                del self.account_starts[account_id]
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
                total_elapsed,
                payload.get("note", ""),
            ),
        )
        tag = {"已完成":"success", "测试完成":"success", "执行中":"running", "待核实":"retrying",
               "失败":"fail", "已跳过":"skip", "已停止":"stopped","已取消":"stopped","部分完成":"retrying"}.get(status, "pending")
        self.tree.item(row_id, tags=(tag,))
        self.tree.see(row_id)
        if redraw:
            self.render_queue(current_account=account_id)
        self.update_progress_text(current_seq=seq, total=len(self.account_ids) or payload.get("total"))
        if payload.get("step") == "回查确认已创建":
            self.append_log(f"回查更新：{self.progress_text.get()}")

    def apply_summary(self, payload):
        self.failed_accounts = list(dict.fromkeys(payload.get("failed_accounts", self.failed_accounts)))
        self.skipped_accounts = list(dict.fromkeys(payload.get("skipped_accounts", self.skipped_accounts)))
        self.update_progress_text()
        self.render_queue()
        self.append_log(
            f"汇总：成功 {payload.get('success', 0)} 个，"
            f"跳过 {payload.get('skip', 0)} 个，失败 {payload.get('fail', 0)} 个"
            + (f"，待核实 {payload['pending']} 个。" if payload.get("pending") else "。")
        )

    def get_account_seq(self, account_id):
        try:
            return self.account_ids.index(account_id) + 1
        except ValueError:
            return ""

    def update_progress_text(self, current_seq=None, total=None):
        total_count = total or len(self.account_ids)
        done_count = sum(1 for status in self.status_by_account.values() if status in {"测试完成", "已完成", "已跳过", "失败", "已停止", "已取消", "部分完成", "待核实"})
        success_count = sum(1 for status in self.status_by_account.values() if status in {"测试完成", "已完成"})
        skip_count = sum(1 for status in self.status_by_account.values() if status == "已跳过")
        fail_count = sum(1 for status in self.status_by_account.values() if status == "失败")
        current = current_seq or min(done_count + 1, total_count) if total_count else 0
        pending_count = list(self.status_by_account.values()).count("待核实")
        partial = list(self.status_by_account.values()).count("部分完成")
        self.kpi_total_var.set(str(total_count))
        self.kpi_success_var.set(str(success_count))
        self.kpi_skip_var.set(str(skip_count))
        self.kpi_fail_var.set(str(fail_count))
        self.progressbar.config(value=100 * done_count / max(total_count, 1))
        self.progress_text.set(
            f"账户 {current}/{total_count}，已完成 {done_count}/{total_count}，"
            f"成功 {success_count}，跳过 {skip_count}，失败 {fail_count}"
            + (f"，部分完成 {partial}" if partial else "")
            + (f"，待核实 {pending_count}" if pending_count else "")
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
            elif status in ("待核实","部分完成","已停止","已取消"):
                marker = "?"
                tag = "fail"
            elif status == "失败":
                marker = "!"
                tag = "fail"
            elif account_id == current_account or status == "执行中":
                marker = "▶"
                tag = "current"
            self.queue_list.insert(END, f"{marker} {index}. {account_id}  {status}\n", (tag,))
            if account_id == current_account:
                self.queue_list.see(f"{index}.0")
        self.queue_list.config(state="disabled")

    def get_failed_or_skipped_accounts(self):
        targets = set(self.failed_accounts) | set(self.skipped_accounts)
        ordered = [account_id for account_id in self.account_ids if account_id in targets]
        extras = [account_id for account_id in self.failed_accounts + self.skipped_accounts if account_id not in ordered]
        return [a for a in dict.fromkeys(ordered + extras)
                if self.status_by_account.get(a) in ("失败", "已跳过")]

    def retry_failed_or_skipped(self):
        if self.is_loop_waiting or (self.worker and self.worker.is_alive()):
            messagebox.showinfo("正在执行", "当前已有任务在执行。")
            return
        retry_accounts = self.get_failed_or_skipped_accounts()
        if not retry_accounts:
            messagebox.showinfo("没有可重试账号", "当前没有可重试的跳过或失败账号。")
            return
        if self.last_groups:
            from account_batches import retry_groups
            self.open_batches(retry_groups(self.last_groups, retry_accounts))
            return
        if hasattr(self, "last_settings"):
            self.apply_settings(self.last_settings)
        self.ids_text.delete("1.0", END)
        self.ids_text.insert("1.0", "\n".join(retry_accounts))
        self.on_accounts_modified()
        self.scan_only = getattr(self, "last_scan",False)
        try:
            self.start(task_type=self.last_task_type, manual_retry=True)
        finally:
            self.scan_only = False
            from console_tools import DANGEROUS
            for flag in DANGEROUS:
                getattr(self,flag).set(False)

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

    def export_log(self):
        path = filedialog.asksaveasfilename(
            title="导出报错日志", initialdir=str(APP_DIR), initialfile="log.txt",
            defaultextension=".txt", filetypes=[("文本文件", "*.txt")])
        if not path:
            return
        try:
            rows = [self.tree.item(item, "values") for item in self.tree.get_children()]
            save_log(path, APP_VERSION, rows, self.log_text.get("1.0", "end-1c"))
        except OSError as exc:
            messagebox.showerror("日志导出失败", str(exc))
            return
        self.append_log("已导出脱敏报错日志。")

    def clear_log(self):
        self.log_text.delete("1.0", END)

    @staticmethod
    def parse_account_ids(raw, log=None):
        values = re.split(r"[\s,，;；]+", raw.strip())
        valid = [value for value in values if re.fullmatch(r"\d+", value)]
        unique = list(dict.fromkeys(valid))
        if log and len(unique) != len(valid):
            log(f"已忽略 {len(valid) - len(unique)} 条重复账户 ID，本轮仅处理 {len(unique)} 个不同账户。")
        return unique


def main():
    global APP_DIR
    frozen = getattr(sys, "frozen", False)
    if frozen:
        import lan_update
        folder = APP_DIR
        if lan_update.child_mode():
            APP_DIR = folder.parent.parent
        elif lan_update.check(folder, APP_VERSION[1:]):
            return
    from ui_theme import enable_windows_dpi_awareness
    enable_windows_dpi_awareness()
    root = Tk()
    App(root)
    if frozen and lan_update.child_mode():
        root.after_idle(lan_update.ready, folder, APP_VERSION[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
