import threading
from src.features.control.control_tasks import run_controls
from src.core.work_pool import parallel
from src.models.task import BoostOptions
from src.models.batch import rank_limit, scope_label
from src.core.runner import OceanEngineRPA


class DispatchActions:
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
            rpa.rank_limit = rank_limit(rpa.all_videos, setting("strict_rank"), setting("rank_count"))
            rpa.auto_close = setting('auto_close')
            scope = scope_label(rpa.rank_limit)
            if not rpa.all_videos:
                scope = f"{rpa.spend_range}消耗{scope}"
            self.append_log(f"起量设置：{scope}，每任务独立预算，自动关页={rpa.auto_close}，"
                            f"提交={submit}，核验={setting('verify_history')}")
        self.current_rpas = []
        self.parallel_summaries = []
        target = rpa.run
        options = BoostOptions(setting('budget').strip(), setting('duration').strip(), submit,
                               setting('enable_boost_strength'), setting('verify_history'))
        args = options.launch_args(account_ids, setting('use_system_chrome'))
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
        try:
            summary = parallel(
                task_type, account_ids, self.parallel_task_args(task_type, args),
                concurrency, use_system_chrome, OceanEngineRPA,
                stop=self.stop_event, events=self.ui_queue,
                template=getattr(self, "current_rpa", None), workers=self.current_rpas,
            )
            self.append_parallel_log(summary)
        finally:
            self.current_rpas.clear()
            self.ui_queue.put(("finished", None))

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
