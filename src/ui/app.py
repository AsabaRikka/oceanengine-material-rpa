import queue
import threading
from tkinter import END, BooleanVar, StringVar
from tkinter import messagebox
from src.models.task import RANGES
from src.features.control.control_tasks import MODES
from src.services.error_log import diagnostic
from src.features.boost.boost_flow import DEFAULT_BUDGET, DEFAULT_HOURS, verify_account
from src.ui.desktop_view import DesktopView
from src.ui.controllers.desktop_schedule import ScheduleView
from src.config import MANAGE_URL_PREFIX, APP_VERSION, data_root
from src.core.runner import OceanEngineRPA
from src.ui.controllers.start import StartActions
from src.ui.controllers.dispatch import DispatchActions
from src.ui.controllers.progress import ProgressView
from src.ui.controllers.results import ResultActions


class App(DesktopView, ScheduleView, StartActions, DispatchActions, ProgressView, ResultActions):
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
        self.strict_rank = BooleanVar(value=False)
        self.rank_count = StringVar(value="100")
        self.video_mode = StringVar(value="auto")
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
        self.setup_tools(data_root(), APP_VERSION)
        self.setup_view(APP_VERSION)
        self.root.after(100, self.drain_queue)

    def update_video_mode(self):
        self.video_mode.set("all" if self.all_videos.get() else "strict" if self.strict_rank.get() else "auto")
        self.rank_entry.config(state="normal" if self.video_mode.get()=="strict" else "disabled")
        self.range_box.config(state="disabled" if self.all_videos.get() else "readonly")
        self.sync_schedule_controls()

    def choose_video_mode(self):
        mode = self.video_mode.get()
        self.allow_submit.set(False)
        self.all_videos.set(mode == "all")
        self.strict_rank.set(mode == "strict")
        self.update_video_mode()
        self.editor.caption()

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
