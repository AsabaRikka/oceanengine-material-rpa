import re
import threading
import time
import traceback
from contextlib import contextmanager
from src.models.task import RANGES
from src.features.control.control_tasks import run_controls
from src.services.error_log import diagnostic
from src.features.boost.boost_result import ClickedOnly, PendingSubmission
from src.features.roi.editor import RoiEditor
from src.features.advertisement.status import AdStatus
from src.features.project.project_ops import ProjectOps
from src.models.task import SkipAccount, BoostOptions, Progress
from src.browser.session import BrowserSession
from src.browser.manage_page import ManagePage
from src.browser.controls import PageControls
from src.features.material.cleanup import MaterialCleanup
from src.features.boost.account import BoostAccount


class OceanEngineRPA(ProjectOps, RoiEditor, AdStatus, BrowserSession, ManagePage, PageControls, MaterialCleanup, BoostAccount):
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
        self.rank_limit = 0
        self.auto_close = True
        self.close_boost_pages = False
        self.total_accounts = total_accounts

    def emit(self, kind, payload):
        self.ui_queue.put((kind, payload))

    def log(self, message):
        self.emit("log", message)

    def status(self, account_id, status, step="", elapsed="", note=""):
        event = Progress(account_id, self.active_seq, self.total_accounts, status,
                         step, elapsed, note, time.monotonic())
        self.emit("status", event.payload())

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
        options = BoostOptions(budget, duration, allow_submit, enable_boost_strength, verify_history)
        self.single("material", account_ids, options.worker_args(), use_system_chrome)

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
                    if self.session:
                        self.session.outcome(account_id, "已跳过", self.pause, self.log)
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

    def check_stop(self):
        while self.pause.is_set() and not self.stop_event.wait(.15):
            if self.abort_requested:
                break
        if self.emergency.is_set() or self.stop_event.is_set() or self.abort_requested:
            raise RuntimeError("用户停止执行")

    def abort(self):
        """只设置中止标记；浏览器必须由创建它的后台线程负责关闭。"""
        self.abort_requested = True
        self.keep_browser_open = False

    @staticmethod
    def format_elapsed(seconds):
        if seconds < 1:
            return f"{int(seconds * 1000)}ms"
        return f"{seconds:.1f}秒"
