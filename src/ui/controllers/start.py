import re
from tkinter import END
from tkinter import messagebox
from src.features.control.control_tasks import MODES
from src.features.boost.boost_flow import validate_values
from src.models.batch import rank_limit, scope_label
from src.services.run_history import read


class StartActions:
    def open_batches(self, groups=None):
        if self.is_running or self.is_loop_waiting or (self.worker and self.worker.is_alive()):
            return
        if groups is not None:
            return self.editor.start(retry=groups)
        self.editor.capture()
        return self.editor

    def start_material(self):
        self.editor.capture()
        if len(self.editor.groups)>1 or self.editor.groups[0].start:
            return self.editor.start()
        self.editor.flush()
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
                limit = rank_limit(self.all_videos.get(), self.strict_rank.get(), self.rank_count.get())
                legacy = self.resume_path and limit == 0 and "strict_rank" not in read(self.resume_path)["settings"]
                if self.scan_only:
                    self.allow_submit.set(False)
                if manual_retry:
                    plan.run_immediately = True
                    plan.repeat_enabled = False
                    plan.auto_retry_count = 0
            except (OSError, ValueError, KeyError) as exc:
                messagebox.showwarning("起量参数错误", str(exc))
                return
            scope = (f"将处理 {len(account_ids)} 个账户下全部项目的所有可选视频，每 100 条拆一个任务。\n"
                     "每个任务单独使用下方预算，不均分。任务越多，总预算越高。\n"
                     if self.all_videos.get() else
                     f"{len(account_ids)} 个账户，全部项目分别按{self.spend_range.get()}消耗降序选取，"
                     f"{scope_label(limit)}。每 100 条拆一个任务，每个任务单独使用下方预算。\n")
            if legacy:
                scope = f"旧版续跑，仅处理每户首个项目，按{self.spend_range.get()}消耗前 100 自动补位。\n"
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
