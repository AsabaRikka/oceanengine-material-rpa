"""Tk 主线程管理轮次。工作线程仍使用现有的单户与并发执行入口。"""
from datetime import datetime, timedelta
from tkinter import ttk
from schedule_manager import (SCHEDULE_MODE_INTERVAL, SCHEDULE_MODE_DAILY_TIMES, ScheduleConfig,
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
        self.start_button.config(text="▶ 启动定时循环起量" if repeat_on else caption)
        if not self.is_running and not self.is_loop_waiting:
            if repeat_on:
                self.loop_banner_title_var.set("定时循环已就绪")
                if mode == SCHEDULE_MODE_DAILY_TIMES:
                    self.loop_banner_detail_var.set(
                        f"定时策略：每天定点 {self.schedule_times_text.get().strip() or '未填写'} · "
                        f"失败/跳过自动重试 {self.auto_retry_count.get().strip() or '0'} 次"
                    )
                else:
                    self.loop_banner_detail_var.set(
                        f"定时策略：每隔 {self.interval_minutes.get().strip() or '60'} 分钟循环一轮 · "
                        f"失败/跳过自动重试 {self.auto_retry_count.get().strip() or '0'} 次"
                    )
            else:
                self.loop_banner_title_var.set("单次起量模式")
                self.loop_banner_detail_var.set(
                    f"勾选左侧“是否重复起量”可开启全天定时自动起量；当前失败/跳过自动重试 {self.auto_retry_count.get().strip() or '0'} 次。"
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

    def end_session(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.is_running = self.is_loop_waiting = False
        self.plan = self.next_run_at = None
        self.loop_round = 0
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
        self._set_banner_style()
        self.update_tray_state()
        state = "normal" if self.get_failed_or_skipped_accounts() else "disabled"
        self.retry_failed_button.config(state=state)
        self.export_failed_button.config(state=state)

    def begin_session(self, task_type, plan, concurrency, mode, confirmed):
        self.lock_inputs(bool(plan and (plan.repeat_enabled or plan.auto_retry_count)))
        self.plan = plan
        self.settings = self.material_settings()
        self.dispatch_args = task_type, concurrency, mode, confirmed
        self.excluded = set()
        self.attempt = 0
        if plan and plan.repeat_enabled and not plan.run_immediately:
            self.wait_round()
        else:
            self.launch_round()

    def wait_round(self, retry=False):
        self.is_running = False
        self.is_loop_waiting = True
        self.retry_wait = retry
        cfg = self.plan
        if retry:
            self.next_run_at = datetime.now() + timedelta(seconds=cfg.retry_delay_seconds)
        else:
            self.next_run_at = compute_next_run_time(cfg.mode, cfg.interval_minutes, cfg.schedule_times)
        self.run_now_button.config(state="disabled" if retry else "normal")
        self._set_banner_style("waiting")
        self.update_tray_state()
        self.tick_countdown()

    def tick_countdown(self):
        self.timer = None
        if not self.is_loop_waiting:
            return
        if self.exit_prompt:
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
        if self.is_loop_waiting and not self.retry_wait and not self.exit_prompt:
            if self.timer is not None:
                self.root.after_cancel(self.timer)
                self.timer = None
            self.launch_round()

    def material_settings(self):
        return tuple(var.get() for var in (self.budget, self.duration, self.allow_submit,
            self.verify_history, self.enable_boost_strength, self.all_videos, self.auto_close,
            self.spend_range, self.use_system_chrome, self.concurrency))

    def launch_round(self):
        if self.plan and self.settings != self.material_settings():
            self.append_log("起量参数发生变化，已停止定时执行，请重新确认。")
            self.end_session()
            return
        if self.stop_event.is_set():
            self.end_session()
            return
        retry = self.is_loop_waiting and self.retry_wait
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
            self.tree.item(self.rows[account], values=(self.get_account_seq(account),account,"等待中","","","",""), tags=("pending",))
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
        self.dispatch(ids, *self.dispatch_args)

    def finish_round(self):
        self.refresh_elapsed()
        self.account_starts.clear()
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
        elif self.plan.repeat_enabled and len(self.excluded) < len(self.account_ids):
            self.wait_round()
        else:
            self.end_session()
