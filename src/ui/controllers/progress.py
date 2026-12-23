import queue
import time
from tkinter import END


class ProgressView:
    def reset_accounts(self, account_ids):
        self.monitor.select(1)
        self.rows.clear()
        self.account_starts.clear()
        self.failed_accounts = []
        self.skipped_accounts = []
        self.status_by_account = {}
        self.account_ids = account_ids
        self.active_label = "" if self.batch_run else self.editor.fields["name"].get()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, account_id in enumerate(account_ids, 1):
            self.status_by_account[account_id] = "等待中"
            self.rows[account_id] = self.tree.insert("", END, values=(index, account_id, "等待中", "", "", "", "", self.active_label))
        self.render_queue()
        self.update_progress_text()

        self.stop_event.clear()
        self.emergency_event.clear()
        self.pause.clear()
        self.session = None
        self.on_accounts_modified()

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
        label = self.batch_run.labels.get(account_id,"") if self.batch_run else getattr(self,"active_label","")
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
                payload.get("note", ""), label,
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
