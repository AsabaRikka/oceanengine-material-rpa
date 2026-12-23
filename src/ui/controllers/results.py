import re
import time
from pathlib import Path
from tkinter import END
from tkinter import filedialog, messagebox
from src.services.error_log import save_log
from src.config import APP_VERSION, data_root


class ResultActions:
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
            from src.models.batch import retry_groups
            self.open_batches(retry_groups(self.last_groups, retry_accounts))
            return
        self.editor.begin_temporary()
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
            self.editor.restore_if_idle()
            from src.ui.console_tools import DANGEROUS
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
            title="导出报错日志", initialdir=str(data_root()), initialfile="log.txt",
            defaultextension=".txt", filetypes=[("文本文件", "*.txt")])
        if not path:
            return
        try:
            rows = [self.tree.item(item, "values") for item in self.tree.get_children()]
            messages = self.log_text.get("1.0", "end-1c")
            earlier = [entry for entry in self.diagnostic_history if entry not in messages]
            if earlier:
                messages = "\n".join(["早期异常堆栈（保留最近 256 条诊断）", *earlier, "", "近期日志", messages])
            save_log(path, APP_VERSION, rows, messages)
        except OSError as exc:
            messagebox.showerror("日志导出失败", str(exc))
            return
        self.append_log("已导出脱敏报错日志。")

    def clear_log(self):
        self.diagnostic_history.clear()
        self.log_text.delete("1.0", END)

    @staticmethod
    def parse_account_ids(raw, log=None):
        values = re.split(r"[\s,，;；]+", raw.strip())
        valid = [value for value in values if re.fullmatch(r"\d+", value)]
        unique = list(dict.fromkeys(valid))
        if log and len(unique) != len(valid):
            log(f"已忽略 {len(valid) - len(unique)} 条重复账户 ID，本轮仅处理 {len(unique)} 个不同账户。")
        return unique
