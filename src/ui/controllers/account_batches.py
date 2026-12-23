from datetime import datetime
import time
from src.services.run_history import Round
from src.core.schedule_manager import format_countdown
from src.models.batch import validate


class BatchRun:
    def __init__(self, ui, groups, submit, plan=None):
        self.ui = ui
        self.groups = tuple(groups)
        self.times = validate(self.groups, datetime.now())
        self.submit = submit
        self.plan = plan
        self.excluded = set()
        self.retrying = False
        self.round_started = None
        self.shared = ui.snapshot_settings(True)
        self.limits = ui.limits()
        self.concurrency = int(self.shared["concurrency"])
        if not 1 <= self.concurrency <= 5:
            raise ValueError("并发数须为 1 至 5")
        self.index = 0
        self.totals = (0,0,0)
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
        ui.plan = self.plan
        ui.loop_round = ui.attempt = 0
        ui.allow_submit.set(False)
        ui.scope.set("真实提交中" if self.submit else "仅预览")
        ui.reset_accounts(list(self.labels))
        ui.lock_inputs(True)
        ui.run_now_button.config(state="disabled")
        ui.emergency.config(state="normal")
        ui.pause_button.config(state="normal")
        ui.metrics_var.set("等待首批开始")
        for a,label in self.labels.items():
            ui.tree.item(ui.rows[a],values=(ui.get_account_seq(a),a,"等待中","","","","",label))
        if self.plan and self.plan.repeat_enabled and not self.plan.run_immediately:
            ui.wait_round()
        else:
            self.launch()

    def launch(self):
        ui = self.ui
        if ui.stop_event.is_set():
            ui.end_session()
            return
        ui.run_now_button.pack_forget()
        self.retrying = ui.is_loop_waiting and ui.retry_wait
        ui.run_now_button.config(state="disabled")
        if self.retrying:
            ui.attempt += 1
            for a in ui.retry_ids:
                ui.update_status(dict(account_id=a,status="等待中",step="即将重试"),redraw=False)
        else:
            ui.loop_round += 1
            ui.attempt = self.index = 0
            self.totals = (0,0,0)
            self.elapsed = 0
            self.round_started = time.monotonic()
            ui.metrics_var.set("等待首批开始")
            for a in self.labels:
                if a not in self.excluded:
                    ui.status_by_account[a] = "等待中"
                    ui.tree.item(ui.rows[a],values=(ui.get_account_seq(a),a,"等待中","","","",
                                                    "",self.labels[a]),tags=("pending",))
            ui.render_queue()
            ui.update_progress_text()
        self.wait()

    def wait(self):
        ui = self.ui
        ui.timer = None
        if ui.batch_run is not self:
            return
        if ui.stop_event.is_set():
            ui.end_session()
            return
        while self.index < len(self.groups):
            g = self.groups[self.index]
            ids = [a for a in g.accounts() if a not in self.excluded]
            if ids:
                break
            self.index += 1
        else:
            self.complete_round()
            return
        ui.is_running, ui.is_loop_waiting, ui.retry_wait = False, True, True
        ui.next_run_at = self.times[self.index] if ui.loop_round == 1 and not self.retrying else None
        sec = (ui.next_run_at-datetime.now()).total_seconds() if ui.next_run_at else 0
        title = f"第 {ui.loop_round} 轮  /  批次 {self.index+1}/{len(self.groups)}  · {'提交' if self.submit else '预览'}"
        if self.retrying:
            title += f" · 重试 {ui.attempt}"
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
        ui.round_ids = ui.retry_ids if self.retrying else ids
        ui.failed_accounts, ui.skipped_accounts = [], []
        ui.received_summary = False
        ui.loop_banner_title_var.set(title)
        ui._set_banner_style("running")
        ui.update_tray_state()
        ui.append_log(title+" · "+g.describe())
        try:
            if self.submit:
                ui.acquire_run_lock()
            values = g.settings(self.shared)
            if not self.retrying:
                ui.session = Round(ui.local, ui.round_ids, values, self.limits, "material",
                                   "提交" if self.submit else "预览")
            ui.session.diag = ui.diag
            ui.session.failures = self.failures
            self.started = time.monotonic()
            ui.started_at = self.started-self.elapsed
            ui.refresh_metrics(True)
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
        retryable = set(ui.get_failed_or_skipped_accounts())
        ui.retry_ids = []
        for account in ui.round_ids:
            state = ui.status_by_account.get(account)
            if account in retryable:
                ui.retry_ids.append(account)
            elif state not in ("已完成","测试完成"):
                self.excluded.add(account)
                ui.append_log(f"{account} · {state}，本次循环不再执行")
        self.elapsed += time.monotonic()-self.started
        if ui.retry_ids and self.plan and ui.attempt < self.plan.auto_retry_count:
            ui.wait_round(retry=True)
            return
        ui.attempt = 0
        self.retrying = False
        self.totals = tuple(a+b for a,b in zip(self.totals,ui.session.metrics()))
        self.index += 1
        self.wait()

    def complete_round(self):
        ui = self.ui
        maximum = self.limits["rounds"]
        ui.append_log(f"第 {ui.loop_round} 轮结束 · {ui.progress_text.get()}")
        if maximum and ui.loop_round >= maximum:
            ui.append_log("已达到循环轮数上限")
        elif self.plan and self.plan.repeat_enabled and len(self.excluded)<len(self.labels):
            ui.wait_round()
            return
        ui.end_session()

    def close(self):
        ui = self.ui
        for a in self.labels:
            if ui.status_by_account.get(a) == "等待中":
                ui.update_status(dict(account_id=a,status="已取消",step="未执行"),redraw=False)
        ui.failed_accounts = [a for a in self.labels if ui.status_by_account.get(a)=="失败"]
        ui.skipped_accounts = [a for a in self.labels if ui.status_by_account.get(a)=="已跳过"]
        ui.render_queue()
        ui.append_log(f"分批起量结束 · {ui.progress_text.get()}")
        ui.batch_run = None
        ui.next_run_at = None
        ui.retry_wait = False
