"""单次起量队列。每组独立创建历史轮次，运行期间只读取提交前的快照。"""
from dataclasses import dataclass, replace
from datetime import datetime
import re
import time

from boost_dates import RANGES
from boost_flow import validate_values
from run_history import Round
from schedule_manager import format_countdown


@dataclass(frozen=True)
class Batch:
    name: str
    raw: str
    budget: str
    duration: str
    start: str
    spend_range: str
    all_videos: bool
    enable_boost_strength: bool
    verify_history: bool

    def accounts(self):
        return list(dict.fromkeys(re.findall("[^\\s,，;；]+", self.raw)))

    def due(self, now):
        if not self.start:
            return None
        if not re.fullmatch(r"(?:\d{4}-\d\d-\d\d )?\d\d:\d\d", self.start):
            raise ValueError("开始时间请填 HH:MM 或 YYYY-MM-DD HH:MM")
        stamp = self.start if " " in self.start else f"{now:%Y-%m-%d} {self.start}"
        try:
            value = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("开始时间无效") from None
        if value < now.replace(second=0, microsecond=0):
            raise ValueError("开始时间已过，请改时间或留空顺延")
        return value

    def settings(self, shared):
        return dict(shared, budget=self.budget, duration=self.duration,
                    spend_range=self.spend_range, all_videos=self.all_videos,
                    enable_boost_strength=self.enable_boost_strength, verify_history=self.verify_history)

    def describe(self):
        scope = "全项目视频" if self.all_videos else self.spend_range
        return (f"{self.name} · {len(self.accounts())} 户 · {self.budget} 元/任务 · "
                f"{self.duration} 小时 · {scope} · {self.start or '顺序执行'}")


def validate(groups, now):
    seen, times = {}, []
    if not groups:
        raise ValueError("至少需要一个批次")
    for i, group in enumerate(groups, 1):
        try:
            if not group.name or len(group.name)>30:
                raise ValueError("名称请填 1 至 30 个字")
            validate_values(group.budget, group.duration)
            if group.spend_range not in RANGES:
                raise ValueError("消耗范围无效")
            times.append(group.due(now))
            ids = group.accounts()
            if not ids:
                raise ValueError("请填写账户 ID")
            for account in ids:
                if not re.fullmatch("[0-9]+", account):
                    raise ValueError(f"账户 ID 格式错误 {account[:30]}")
                if account in seen:
                    raise ValueError(f"账户 {account} 与第 {seen[account]} 批重复")
                seen[account] = i
        except ValueError as exc:
            raise ValueError(f"第 {i} 批 · {exc}") from exc
    return times


def retry_groups(groups, ids):
    wanted = set(ids)
    result = []
    for g in groups:
        raw = "\n".join(a for a in g.accounts() if a in wanted)
        if raw:
            result.append(replace(g, raw=raw, start=""))
    return result


class BatchRun:
    def __init__(self, ui, groups, submit):
        self.ui = ui
        self.groups = tuple(groups)
        self.times = validate(self.groups, datetime.now())
        self.submit = submit
        self.shared = ui.snapshot_settings(True)
        self.limits = ui.limits()
        self.concurrency = int(self.shared["concurrency"])
        if not 1 <= self.concurrency <= 5:
            raise ValueError("并发数须为 1 至 5")
        self.index = 0
        self.totals = (0,0,0)
        self.failed, self.skipped = [], []
        self.started = None
        self.failures = 0
        self.elapsed = 0
        self.labels = {a:f"{i} · {g.name}" for i,g in enumerate(groups,1) for a in g.accounts()}

    def begin(self):
        ui = self.ui
        ui.batch_run = self
        ui.last_groups = self.groups
        ui.last_task_type = "material"
        ui.current_rpa = None
        ui.last_scan = False
        ui.plan = None
        ui.allow_submit.set(False)
        ui.reset_accounts(list(self.labels))
        ui.lock_inputs(True)
        ui.run_now_button.config(state="disabled")
        ui.emergency.config(state="normal")
        ui.pause_button.config(state="normal")
        ui.metrics_var.set("等待首批开始")
        for a,label in self.labels.items():
            ui.tree.item(ui.rows[a],values=(ui.get_account_seq(a),a,"等待中","","","",label))
        self.wait()

    def wait(self):
        ui = self.ui
        ui.timer = None
        if ui.batch_run is not self:
            return
        if ui.stop_event.is_set():
            ui.end_session()
            return
        g = self.groups[self.index]
        ui.is_running, ui.is_loop_waiting, ui.retry_wait = False, True, True
        ui.next_run_at = self.times[self.index]
        sec = (ui.next_run_at-datetime.now()).total_seconds() if ui.next_run_at else 0
        title = f"分批起量 {self.index+1}/{len(self.groups)} · {'提交' if self.submit else '预览'}"
        ui.loop_banner_detail_var.set(g.describe())
        ui.pause_button.config(state="normal")
        if sec > 0 or ui.exit_prompt or ui.pause.is_set() or (ui.worker and ui.worker.is_alive()):
            ui.loop_banner_title_var.set("暂停中" if ui.pause.is_set() else title+" · "+format_countdown(max(0,sec)))
            ui._set_banner_style("waiting")
            ui.header_status_var.set("● 分批待命")
            ui.update_tray_state()
            ui.timer = ui.root.after(500, self.wait)
            return
        ui.is_running, ui.is_loop_waiting = True, False
        ui.next_run_at = None
        ui.round_ids = g.accounts()
        ui.received_summary = False
        ui.loop_banner_title_var.set(title)
        ui._set_banner_style("running")
        ui.update_tray_state()
        ui.append_log(title+" · "+g.describe())
        try:
            if self.submit:
                ui.acquire_run_lock()
            values = g.settings(self.shared)
            ui.session = Round(ui.local, ui.round_ids, values, self.limits, "material",
                               "提交" if self.submit else "预览")
            ui.session.diag = ui.diag
            ui.session.failures = self.failures
            self.started = time.monotonic()
            ui.started_at = self.started-self.elapsed
            ui.dispatch(ui.round_ids, "material", self.concurrency, None, False)
        except Exception as exc:
            ui.append_log(f"批次启动失败，已停止后续批次 · {exc}")
            ui.end_session()

    def finished(self):
        ui = self.ui
        if not ui.received_summary or ui.stop_event.is_set():
            ui.end_session()
            return
        self.failures = ui.session.failures
        self.failed.extend(ui.failed_accounts)
        self.skipped.extend(ui.skipped_accounts)
        self.totals = tuple(a+b for a,b in zip(self.totals,ui.session.metrics()))
        self.elapsed += time.monotonic()-self.started
        self.index += 1
        if self.index == len(self.groups):
            ui.end_session()
        else:
            self.wait()

    def close(self):
        ui = self.ui
        for a in self.labels:
            if ui.status_by_account.get(a) == "等待中":
                ui.update_status(dict(account_id=a,status="已取消",step="未执行"),redraw=False)
        ui.failed_accounts = list(dict.fromkeys(self.failed + ui.failed_accounts))
        ui.skipped_accounts = list(dict.fromkeys(self.skipped + ui.skipped_accounts))
        ui.render_queue()
        ui.append_log(f"分批起量结束 · {ui.progress_text.get()}")
        ui.batch_run = None
        ui.next_run_at = None
        ui.retry_wait = False
