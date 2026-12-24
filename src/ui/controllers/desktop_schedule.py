"""Tk 主线程管理轮次。工作线程仍使用现有的单户与并发执行入口。"""
import time
from src.services.run_history import Round
from datetime import datetime, timedelta
from tkinter import ttk
from src.core.schedule_manager import (SCHEDULE_MODE_INTERVAL, SCHEDULE_MODE_DAILY_TIMES, ScheduleConfig,
                              compute_next_run_time, format_countdown, parse_positive_int,
                              parse_schedule_times, format_schedule_times)


class ScheduleView:
    def on_schedule_mode_changed(self):
        # 选择“每日定点”时默认等待到设定时间点再执行，避免尚未到点就提前起量
        if self.schedule_mode.get() == SCHEDULE_MODE_DAILY_TIMES:
            self.run_immediately.set(False)
        else:
            self.run_immediately.set(True)
        self.sync_schedule_controls()

    def sync_schedule_controls(self):
        repeat_on = self.repeat_boost.get()
        mode = self.schedule_mode.get()
        radio_state = "normal" if repeat_on else "disabled"
        self.rb_interval.config(state=radio_state)
        self.rb_daily.config(state=radio_state)
        self.run_immediately_chk.config(state=radio_state)
        self.interval_spin.config(state="normal" if (repeat_on and mode == SCHEDULE_MODE_INTERVAL) else "disabled")
        self.schedule_times_entry.config(
            state="normal" if (repeat_on and mode == SCHEDULE_MODE_DAILY_TIMES) else "disabled"
        )
        caption = "一键全量起量" if self.all_videos.get() else "开始素材起量"
        count = len(self.editor.groups) if hasattr(self,"editor") else 1
        if count > 1:
            caption = ("启动循环" if repeat_on else "开始起量") + f"  ·  全部 {count} 批"
        elif repeat_on:
            caption = "启动定时起量"
        self.start_button.config(text=caption)
        if repeat_on:
            self.timing.pack(fill="x",after=self.repeat_button)
        else:
            self.timing.pack_forget()
        if not self.is_running and not self.is_loop_waiting:
            if repeat_on:
                self.loop_banner_title_var.set("定时循环已就绪")
                if mode == SCHEDULE_MODE_DAILY_TIMES:
                    self.loop_banner_detail_var.set(
                        f"全部 {count} 批 · 每天 {self.schedule_times_text.get().strip() or '未填写'} · "
                        f"失败/跳过自动重试 {self.auto_retry_count.get().strip() or '0'} 次"
                    )
                else:
                    self.loop_banner_detail_var.set(
                        f"全部 {count} 批跑完后等待 {self.interval_minutes.get().strip() or '60'} 分钟，再开始下一轮 · "
                        f"失败/跳过自动重试 {self.auto_retry_count.get().strip() or '0'} 次"
                    )
            else:
                self.loop_banner_title_var.set("按顺序执行一轮")
                self.loop_banner_detail_var.set(
                    f"全部 {count} 批依次执行，完成后停止。开启重复起量可按间隔或每日定点运行。"
                )

    def build_schedule_config(self):
        auto_retry = parse_positive_int(self.auto_retry_count.get(), "失败/跳过自动重试次数", minimum=0, maximum=10)
        repeat_enabled = self.repeat_boost.get()
        mode = self.schedule_mode.get()
        interval_minutes = 60
        schedule_times = []
        if repeat_enabled:
            if mode == SCHEDULE_MODE_INTERVAL:
                interval_minutes = parse_positive_int(self.interval_minutes.get(), "循环间隔（分钟）", minimum=1, maximum=1440)
            else:
                schedule_times = parse_schedule_times(self.schedule_times_text.get())
                self.schedule_times_text.set(format_schedule_times(schedule_times))
        return ScheduleConfig(
            repeat_enabled=repeat_enabled,
            mode=mode,
            interval_minutes=interval_minutes,
            schedule_times=schedule_times,
            run_immediately=self.run_immediately.get(),
            auto_retry_count=auto_retry,
            retry_delay_seconds=5,
        )

    def lock_inputs(self, freeze=False):
        def walk(parent):
            for child in parent.winfo_children():
                if isinstance(child, ttk.Button) or (freeze and isinstance(child, (ttk.Entry, ttk.Checkbutton, ttk.Radiobutton))):
                    if child not in (self.stop_button, self.run_now_button) and not child.instate(["disabled"]):
                        self.locked.append(child)
                        child.state(["disabled"])
                else:
                    walk(child)
        walk(self.left_col)
        self.ids_text.config(state="disabled")
        self.global_stop.config(state="normal")
        self.stop_button.config(state="normal")
        self.retry_failed_button.config(state="disabled")
        self.export_failed_button.config(state="disabled")

    def acquire_run_lock(self):
        if not self.run_lock:
            import msvcrt
            self.local.mkdir(exist_ok=True,parents=True)
            self.run_lock = (self.local/"active.lock").open("a+b")
            msvcrt.locking(self.run_lock.fileno(),msvcrt.LK_NBLCK,1)

    def end_session(self):
        if self.batch_run:
            self.batch_run.close()
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.is_running = self.is_loop_waiting = False
        self.pause.clear()
        self.pause_button.config(state="disabled",text="暂停")
        self.emergency.config(state="disabled")
        if self.plan and (self.plan.repeat_enabled or self.plan.auto_retry_count):
            self.allow_submit.set(False)
        if self.run_lock:
            self.run_lock.close()
            self.run_lock = None
        self.plan = self.next_run_at = None
        self.loop_round = 0
        self.run_now_button.pack_forget()
        for child in self.locked:
            child.state(["!disabled"])
        self.locked.clear()
        self.ids_text.config(state="normal")
        for button in (self.run_now_button, self.global_stop, self.stop_button):
            button.config(state="disabled")
        for button in (self.start_button, self.roi_button, self.delete_project_button, self.tasks_button):
            button.config(state="normal")
        for name in ("ad_toggle_button", "select_materials_button"):
            if hasattr(self, name):
                getattr(self, name).config(state="normal")
        self.sync_schedule_controls()
        self.editor.restore_if_idle()
        self.editor.caption()
        self._set_banner_style()
        if self.account_ids:
            self.loop_banner_title_var.set("已停止" if self.stop_event.is_set() else "执行结束")
            self.loop_banner_detail_var.set("可在账户进度中双击查看明细，或切换到批次计划调整配置。")
        self.update_tray_state()
        state = "normal" if self.get_failed_or_skipped_accounts() else "disabled"
        self.retry_failed_button.config(state=state)
        self.export_failed_button.config(state=state)

    def begin_session(self, task_type, plan, concurrency, mode, confirmed):
        self.lock_inputs(True)
        self.plan = plan
        self.scope.set("真实提交中" if self.allow_submit.get() else "仅预览")
        self.settings = self.material_settings()
        self.dispatch_args = task_type, concurrency, mode, confirmed
        self.excluded = set()
        self.attempt = 0
        if plan and plan.repeat_enabled and not plan.run_immediately:
            self.wait_round()
        else:
            self.launch_round()

    def wait_round(self, retry=False):
        self.pause_button.config(state="normal" if self.pause.is_set() else "disabled",text="继续" if self.pause.is_set() else "暂停")
        self.is_running = False
        self.is_loop_waiting = True
        self.retry_wait = retry
        cfg = self.plan
        if retry:
            delay = cfg.retry_delay_seconds
            notes = [str(self.tree.item(self.rows[a], "values")[-1]).lower()
                     for a in self.retry_ids if a in self.rows]
            if any(word in note for note in notes for word in ("timeout","超时","net::","网络")):
                delay = min(30, delay * 2 ** min(3, self.attempt))
            self.next_run_at = datetime.now() + timedelta(seconds=delay)
        else:
            self.next_run_at = compute_next_run_time(cfg.mode, cfg.interval_minutes, cfg.schedule_times)
        if not retry:
            self.run_now_button.pack(fill="x",pady=(self.px(5),0))
        self.run_now_button.config(state="disabled" if retry else "normal")
        self._set_banner_style("waiting")
        self.update_tray_state()
        self.tick_countdown()

    def tick_countdown(self):
        self.timer = None
        if not self.is_loop_waiting:
            return
        if self.exit_prompt or self.pause.is_set():
            self.timer = self.root.after(500, self.tick_countdown)
            return
        seconds = (self.next_run_at - datetime.now()).total_seconds()
        if seconds <= 0:
            self.launch_round()
            return
        title = "自动重试" if self.retry_wait else f"第 {self.loop_round + 1} 轮"
        self.loop_banner_title_var.set(f"{title} · {format_countdown(seconds)}")
        self.loop_banner_detail_var.set(f"{self.next_run_at:%m-%d %H:%M:%S} 开始 · {self.plan.describe()}")
        self.timer = self.root.after(500, self.tick_countdown)

    def trigger_next_round_now(self):
        if self.is_loop_waiting and not self.retry_wait and not self.exit_prompt and not self.pause.is_set():
            if self.timer is not None:
                self.root.after_cancel(self.timer)
                self.timer = None
            self.launch_round()

    def material_settings(self):
        return tuple(var.get() for var in (self.budget, self.duration, self.allow_submit,
            self.verify_history, self.enable_boost_strength, self.all_videos, self.auto_close,
            self.strict_rank, self.rank_count, self.spend_range, self.use_system_chrome, self.concurrency))

    def launch_round(self):
        if self.batch_run:
            return self.batch_run.launch()
        if self.plan and self.settings != self.material_settings():
            self.append_log("起量参数发生变化，已停止定时执行，请重新确认。")
            self.end_session()
            return
        if self.stop_event.is_set():
            self.end_session()
            return
        retry = self.is_loop_waiting and self.retry_wait
        self.run_now_button.pack_forget()
        self.next_run_at = None
        self.is_loop_waiting = False
        self.is_running = True
        self.run_now_button.config(state="disabled")
        if retry:
            self.attempt += 1
            ids = self.retry_ids
        else:
            self.loop_round += 1
            self.attempt = 0
            ids = [a for a in self.account_ids if a not in self.excluded]
        self.round_ids = ids
        self.received_summary = False
        self.failed_accounts = []
        self.skipped_accounts = []
        for account in ids:
            self.status_by_account[account] = "等待中"
            self.tree.item(self.rows[account], values=(self.get_account_seq(account),account,"等待中","","","","",self.active_label), tags=("pending",))
        self.update_progress_text()
        self.render_queue()
        self._set_banner_style("running")
        self.update_tray_state()
        title = f"第 {self.loop_round} 轮" if self.plan else "正在执行"
        if retry:
            title += f" · 重试 {self.attempt}"
        self.loop_banner_title_var.set(title)
        self.loop_banner_detail_var.set(self.plan.describe() if self.plan else "请在任务浏览器内完成登录或检查操作。")
        self.append_log(f"{title} · {len(ids)} 个账户")
        self.pause_button.config(state="normal")
        self.emergency.config(state="normal")
        try:
            if not retry:
                kind = self.dispatch_args[0]
                flag = {"material":"allow_submit","roi":"roi_submit","controls":"confirm_tasks",
                        "delete":"allow_confirm_delete_project","select_materials":"confirm_delete_materials",
                        "ad_toggle":"allow_ad_toggle"}[kind]
                mode = "扫描" if self.last_scan else "提交" if self.last_settings[flag] else "预览"
                values = self.snapshot_settings(True)
                if mode=="提交":
                    self.acquire_run_lock()
                self.session = Round(self.local,ids,values,self.limits(),kind,mode,self.resume_path)
                self.session.diag = self.diag
                self.started_at = time.monotonic()
            self.dispatch(ids, *self.dispatch_args)
        except Exception as exc:
            self.append_log(f"启动失败，请检查参数、目录权限及其他正在运行的实例 {exc}")
            self.end_session()

    def finish_round(self):
        self.refresh_elapsed()
        self.account_starts.clear()
        for account in getattr(self,"round_ids",[]):
            if self.status_by_account.get(account) in ("等待中","执行中"):
                self.update_status(dict(account_id=account,status="已取消" if self.stop_event.is_set() else "失败",
                                        step="未继续执行" if self.stop_event.is_set() else "工作线程中断"),redraw=False)
        self.render_queue()
        if self.session:
            try:
                self.session.end({a:self.status_by_account[a] for a in self.session.data["ids"] if a in self.status_by_account})
                self.diag.summary(self.session.path.stem,self.session.data["states"])
                self.refresh_metrics(True)
            except OSError as exc:
                self.append_log(f"保存历史失败，停止后续轮次 {exc}")
                self.stop_event.set()
        if self.batch_run:
            self.batch_run.finished()
            return
        if not self.plan or self.stop_event.is_set() or not self.received_summary:
            self.end_session()
            return
        # 只按可重试结果重跑，结果不明的账户从本次定时会话的后续轮次隔离。
        retryable = set(self.get_failed_or_skipped_accounts())
        self.retry_ids = []
        for account in self.round_ids:
            state = self.status_by_account.get(account)
            if state in ("失败", "已跳过") and account in retryable:
                self.retry_ids.append(account)
            elif state not in ("已完成", "测试完成"):
                self.excluded.add(account)
                self.append_log(f"{account}：{state}，已从后续定时轮次排除。")
        if self.retry_ids and self.attempt < self.plan.auto_retry_count:
            self.wait_round(retry=True)
        elif self.limits()["rounds"] and self.loop_round >= self.limits()["rounds"]:
            self.append_log("已达到循环轮数上限")
            self.end_session()
        elif self.plan.repeat_enabled and len(self.excluded) < len(self.account_ids):
            self.wait_round()
        else:
            self.end_session()
