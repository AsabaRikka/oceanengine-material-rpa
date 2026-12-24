"""主窗口批次标签。编辑中的批次复用左侧表单，执行前冻结整组。"""
from dataclasses import replace
from tkinter import Menu, StringVar, messagebox, simpledialog, ttk

from src.models.batch import Batch
from src.services import batch_store
from src.ui.controllers.account_batches import BatchRun


class BatchEditor:
    def __init__(self, ui, parent):
        self.ui = ui
        self.ids, self.submit = ui.ids_text, ui.allow_submit
        self.fields = {k:getattr(ui, k) for k in ("budget", "duration", "spend_range", "all_videos",
                                                  "strict_rank", "rank_count", "enable_boost_strength", "verify_history")}
        self.fields.update(name=StringVar(value="批次 1"), start=StringVar())
        self.index, self.timer, self.dirty, self.loading = 0, None, False, True
        self.blocked = False
        self.note = StringVar(value="本机自动保存")
        self.bar = ttk.Frame(parent, style="Card.TFrame")
        self.bar.pack(fill="x", pady=(0, ui.px(6)))
        self.tabs = ttk.Frame(self.bar, style="Card.TFrame")
        self.tabs.pack(side="left", fill="x", expand=True)
        for text, cmd in (("管理 ▾", self.menu), ("＋ 新增", self.add)):
            ttk.Button(self.bar, text=text, style="Link.TButton", command=cmd).pack(side="right")
        self.groups = [self.read()]
        self.buttons = []

    def initialize(self):
        try:
            self.groups = batch_store.load(self.ui.local / "batches.json") or self.groups
        except (OSError, ValueError) as exc:
            self.blocked = True
            self.note.set("读取异常 · 已保护原文件")
            self.ui.append_log(f"批次草稿读取失败，未覆盖原文件 {exc}")
        self.load(0)
        for variable in self.fields.values():
            variable.trace_add("write", self.changed)
        self.ids.bind("<<Modified>>", self.modified)
        self.ids.edit_modified(False)
        self.submit.trace_add("write", self.caption)
        self.ui.task_tabs.bind("<<NotebookTabChanged>>", self.caption)
        for variable in (self.ui.interval_minutes,self.ui.schedule_times_text,self.ui.auto_retry_count):
            variable.trace_add("write",self.caption)
        self.caption()

    def modified(self, event):
        if self.ids.edit_modified():
            self.ids.edit_modified(False)
            self.ui.on_accounts_modified()
            self.changed()

    def caption(self, *_):
        u = self.ui
        if u.is_running or u.is_loop_waiting:
            return
        u.sync_schedule_controls()
        n = len(self.groups)
        if n > 1:
            label = "启动循环" if u.repeat_boost.get() else "开始起量"
            u.start_button.config(text=f"{label}  ·  全部 {n} 批")
        self.ui.scope.set("真实提交" if self.submit.get() else "仅预览 · 不提交")
        u.mode_badge.config(foreground="#c43241" if self.submit.get() else "#42608a")
        self.ui.batch_hint.set("只处理当前标签中的账户" if u.task_tabs.index("current") else
                               "点击 ＋ 新增批次，按标签顺序一起执行" if n == 1 else
                               f"共 {n} 批，按从左到右的顺序执行")

    def read(self):
        return Batch(raw=self.ids.get("1.0","end-1c").strip(), **{
            k:v.get().strip() if isinstance(v, StringVar) else v.get() for k,v in self.fields.items()})

    def capture(self):
        if not self.loading:
            current = self.read()
            if self.groups[self.index] != current:
                self.dirty = True
            self.groups[self.index] = current

    def changed(self, *_):
        if self.loading or self.ui.is_running or self.ui.is_loop_waiting:
            return
        self.capture()
        self.dirty = True
        self.paint()
        if not self.blocked:
            self.note.set("保存中")
            if self.timer:
                self.ui.root.after_cancel(self.timer)
            self.timer = self.ui.root.after(650, self.flush)

    def flush(self):
        if self.timer:
            self.ui.root.after_cancel(self.timer)
            self.timer = None
        if not self.dirty or self.blocked:
            return
        try:
            batch_store.save(self.ui.local / "batches.json", self.groups)
        except OSError as exc:
            self.note.set("保存失败 · 请检查日志")
            self.ui.append_log(f"批次保存失败 {exc}")
        else:
            self.dirty = False
            self.note.set("已保存到本机")

    def load(self, index):
        self.loading, self.index = True, index
        g = self.groups[index]
        for k,v in self.fields.items():
            v.set(getattr(g,k))
        self.ids.delete("1.0","end")
        self.ids.insert("1.0",g.raw)
        self.ids.edit_modified(False)
        self.ui.on_accounts_modified()
        self.ui.update_video_mode()
        self.loading = False
        self.paint()
        self.caption()

    def paint(self):
        n = len(self.groups)
        first = max(0, min(self.index-1, n-3))
        while len(self.buttons) < min(3,n):
            b = ttk.Button(self.tabs, width=10)
            b.pack(side="left", padx=(0,self.ui.px(3)))
            self.buttons.append(b)
        while len(self.buttons) > n:
            self.buttons.pop().destroy()
        for i,b in enumerate(self.buttons,first):
            g = self.groups[i]
            title = g.name if len(g.name)<=5 else g.name[:4]+"…"
            b.config(text=f"{title} · {len(g.accounts())}", command=lambda j=i:self.switch(j),
                     style="Active.TButton" if i==self.index else "Tab.TButton")
        if hasattr(self.ui,"preview_batches"):
            self.ui.preview_batches(self.groups)

    def switch(self, index):
        if self.ui.is_running or self.ui.is_loop_waiting:
            return
        self.capture()
        self.submit.set(False)
        self.load(index)

    def add(self, copy=False):
        self.capture()
        n = len(self.groups)+1
        while any(g.name==f"批次 {n}" for g in self.groups):
            n += 1
        g = self.groups[self.index]
        self.submit.set(False)
        self.groups.append(replace(g,name=f"批次 {n}",raw=g.raw if copy else "",start=""))
        self.load(len(self.groups)-1)
        self.changed()
        self.ui.task_tabs.select(0)
        self.ids.focus_set()
        if copy:
            self.ids.tag_add("sel","1.0","end-1c")
            self.ui.batch_hint.set("已复制，请替换账户 ID。跨批重复会阻止启动")

    def move(self, offset):
        self.capture()
        j = self.index + offset
        if 0 <= j < len(self.groups):
            self.groups.insert(j,self.groups.pop(self.index))
            self.load(j)
            self.changed()

    def rename(self):
        value = simpledialog.askstring("重命名批次","批次名称（最多 30 个字）",
                                       initialvalue=self.fields["name"].get(),parent=self.ui.root)
        if value is not None:
            if not 1 <= len(value.strip()) <= 30:
                return messagebox.showwarning("名称无效","请输入 1 至 30 个字")
            self.fields["name"].set(value.strip())

    def remove(self):
        if len(self.groups)>1 and messagebox.askyesno("移除批次",
                f"从本机草稿移除「{self.fields['name'].get()}」和该批账户？不影响平台任务。",default="no"):
            self.submit.set(False)
            self.groups.pop(self.index)
            self.load(min(self.index,len(self.groups)-1))
            self.changed()

    def begin_temporary(self):
        # 续跑和重试只借用当前表单，不替换自动保存的批次。
        self.capture()
        self.flush()
        self.loading = self.temporary = True

    def restore_if_idle(self):
        if getattr(self, "temporary", False) and not (self.ui.is_running or self.ui.is_loop_waiting):
            self.temporary = False
            self.load(self.index)

    def menu(self):
        if hasattr(self, "actions_menu"):
            self.actions_menu.destroy()
        self.actions_menu = m = Menu(self.bar,tearoff=False)
        for title,cmd,enabled in [("重命名",self.rename,True),("复制批次",lambda:self.add(True),True),
                ("向左移",lambda:self.move(-1),self.index>0),
                ("向右移",lambda:self.move(1),self.index<len(self.groups)-1),
                ("移除批次",self.remove,len(self.groups)>1)]:
            m.add_command(label=title,command=cmd,state="normal" if enabled else "disabled")
        m.add_separator()
        for i,g in enumerate(self.groups):
            m.add_command(label=f"{i+1}   {g.name}    {len(g.accounts())} 户",command=lambda j=i:self.switch(j))
        try:
            m.tk_popup(self.bar.winfo_pointerx(),self.bar.winfo_pointery())
        finally:
            m.grab_release()

    def close(self):
        self.capture()
        self.flush()
        self.submit.set(False)

    def start(self, retry=None):
        u = self.ui
        if u.is_running or u.is_loop_waiting or (u.worker and u.worker.is_alive()):
            return
        self.capture()
        self.flush()
        groups = retry or self.groups
        try:
            plan = None if retry else u.build_schedule_config()
            run = BatchRun(u,groups,self.submit.get(),plan)
        except ValueError as exc:
            return messagebox.showwarning("请检查批次",str(exc))
        if run.submit or retry:
            details="\n".join(g.describe() for g in groups[:10])
            if len(groups)>10:
                details += f"\n另有 {len(groups)-10} 批"
            schedule = plan.describe() if plan else "仅重试一次，不循环"
            if plan and plan.repeat_enabled:
                schedule += "，每轮都会重新创建任务" if run.submit else "，每轮均为预览"
            if not messagebox.askyesno("确认真实提交" if run.submit else "重试预览",
                    f"{len(groups)} 批，共 {len(run.labels)} 户 · {schedule}\n{details}\n"
                    "全部项目分别选材，每 100 条视频拆一个任务，每任务独立使用预算。是否继续？",default="no"):
                return
        run.begin()
