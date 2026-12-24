"""运行参数与历史管理界面。敏感开关不进入模板。"""
import time
import threading
from tkinter import Toplevel, ttk, StringVar, BooleanVar, messagebox, simpledialog, filedialog
from decimal import Decimal
from src.config import history_dir
from src.services.diagnostics import Diagnostics
from src.services.run_history import LIMITS, Round, read, save, entries

OPTIONS = ("budget","duration","all_videos","strict_rank","rank_count","enable_boost_strength","verify_history","auto_close",
           "spend_range","use_system_chrome","concurrency","roi_value","ad_target_state","task_filter",
           "adaptive","close_materials","interval_minutes","schedule_mode","schedule_times_text","run_immediately")
DANGEROUS = ("allow_submit","roi_submit","allow_confirm_delete_project","confirm_tasks",
             "confirm_delete_materials","allow_ad_toggle")


class ConsoleTools:
    def setup_tools(self, root, version):
        self.local = history_dir(root)
        self.diag = Diagnostics(root, version)
        self.session = self.resume_path = None
        self.pause = threading.Event()
        self.adaptive = BooleanVar(value=False)
        self.limit_vars = {n:StringVar(value="0") for n in LIMITS}
        self.metrics_var = StringVar(value="任务 0    视频 0    平均每户 —    预计剩余 —")
        self.scan_only = False
        self.last_tick = self.started_at = 0
        self.run_lock = None

    def snapshot_settings(self, public=False):
        values = {n:getattr(self,n).get() for n in (OPTIONS if public else OPTIONS+DANGEROUS)}
        values["limits"] = {k:v.get() for k,v in self.limit_vars.items()}
        return values

    def apply_settings(self, values):
        if "all_videos" in values:
            values = {"strict_rank": False, "rank_count": "100", **values}
        for name in OPTIONS+DANGEROUS:
            if name in values or name in DANGEROUS:
                getattr(self,name).set(values.get(name,False))
        for k,v in values.get("limits",{}).items():
            self.limit_vars[k].set(v)
        self.repeat_boost.set(False)
        self.auto_retry_count.set("0")
        self.update_video_mode()

    def limits(self):
        limits = {}
        for key,var in self.limit_vars.items():
            val = var.get().strip() or "0"
            if not val.isascii() or not val.isdigit() or len(val)>12:
                raise ValueError(LIMITS[key]+" 请输入非负整数，0 表示不限")
            limits[key] = int(val)
        return limits

    def toggle_pause(self):
        if self.pause.is_set():
            self.pause.clear()
            self.append_log("继续处理")
        else:
            self.pause.set()
            self.append_log("已请求暂停，等待当前操作到达安全检查点。")
        self.show_pause()

    def show_pause(self):
        self.pause_button.config(text="继续" if self.pause.is_set() else "暂停")
        if self.pause.is_set():
            self.loop_banner_title_var.set("暂停中")
        elif self.is_running:
            self.loop_banner_title_var.set("正在执行")
        elif self.is_loop_waiting:
            self.pause_button.config(state="disabled")

    def open_settings(self):
        if self.is_running or self.is_loop_waiting:
            return
        w = Toplevel(self.root)
        w.title("预算保护与模板")
        w.transient(self.root)
        w.grab_set()
        f = ttk.Frame(w,padding=18)
        f.pack()
        ttk.Label(f,text="起量保护 · 0 表示不限，任务预算逐批累计").grid(columnspan=2,pady=8)
        for i,(key,label) in enumerate(LIMITS.items(),1):
            ttk.Label(f,text=label).grid(row=i,column=0,sticky="w",pady=4)
            ttk.Entry(f,textvariable=self.limit_vars[key],width=15).grid(row=i,column=1)
        path = self.local/"templates.json"
        try:
            store = read(path) if path.exists() else {}
        except (OSError,ValueError) as exc:
            messagebox.showerror("模板读取失败",str(exc),parent=w)
            w.destroy()
            return
        select = ttk.Combobox(f,values=list(store),width=28)
        select.grid(row=7,columnspan=2,pady=10)
        def write():
            name = select.get().strip()
            if not name:
                return messagebox.showinfo("模板","请输入模板名",parent=w)
            try:
                self.limits()
                if name in store and not messagebox.askyesno("模板","覆盖同名模板？",parent=w):
                    return
                store[name] = self.snapshot_settings(True)
                save(path,store)
                select.config(values=list(store))
                self.append_log("已保存参数模板")
            except (ValueError,OSError) as exc:
                messagebox.showerror("保存失败",str(exc),parent=w)
        def load():
            if select.get() in store:
                data = store[select.get()]
                self.apply_settings({k:v for k,v in data.items() if k not in DANGEROUS})
                self.append_log("模板已载入，提交、删除、循环及重试开关已重置。")
                w.destroy()
            else:
                messagebox.showinfo("模板","请先选择已有模板",parent=w)
        ttk.Button(f,text="保存为模板",command=write).grid(row=8,column=0)
        ttk.Button(f,text="加载模板",command=load).grid(row=8,column=1)
        ttk.Label(f,text="设置即时生效。模板不保存授权、账户或自动重试。").grid(row=9,columnspan=2,pady=10)
        ttk.Button(f,text="完成",command=w.destroy).grid(row=10,columnspan=2)

    def scan(self):
        self.repeat_boost.set(False)
        self.auto_retry_count.set("0")
        self.scan_only = True
        try:
            self.start("material",manual_retry=True)
        finally:
            self.scan_only = False

    def open_history(self):
        if self.is_running or self.is_loop_waiting:
            return
        w = Toplevel(self.root)
        w.title("本机执行历史 · 双击查看批次")
        w.transient(self.root)
        w.grab_set()
        view = ttk.Treeview(w,columns=("time","kind","total","done","count","state"),show="headings",height=13)
        for k,label,width in zip(view["columns"],("时间","操作","账户","完成","已记录批次","状态"),(180,135,65,65,105,105)):
            view.heading(k,text=label)
            view.column(k,width=self.px(width))
        view.pack(fill="both",expand=True,padx=12,pady=12)
        paths={}
        names=dict(material="起量",controls="调控",roi="ROI",delete="删除项目",select_materials="清理素材",ad_toggle="广告")
        for path in entries(self.local):
            try:
                d=read(path)
                done=sum(s in ("已完成","测试完成") for s in d["states"].values())
                item=view.insert("","end",values=(d["rounds"][0].replace("T"," "),names[d["kind"]]+" · "+d["mode"],
                    len(d["ids"]),done,len(d["batches"]),"已结束" if d["closed"] else "未完成"))
                paths[item]=path
            except (KeyError,ValueError,OSError) as exc:
                self.append_log(f"历史读取异常 {exc}")
        def use(action):
            if not view.selection():
                return
            path=paths[view.selection()[0]]
            d=read(path)
            if action=="detail":
                from tkinter.scrolledtext import ScrolledText
                top=Toplevel(w)
                top.title("账户与任务明细")
                box=ScrolledText(top,width=88,height=22)
                box.pack()
                for account in d["ids"]:
                    box.insert("end",f"{account}  {d['states'].get(account,'未完成')}\n")
                for key,(count,videos,budget) in d["scans"].items():
                    box.insert("end",f"{key}  计划 {count} 批  {videos} 条  {budget} 元\n")
                for b in d["batches"]:
                    key=b["key"]
                    box.insert("end",f"{key['account']} / {key['project']}  {key['name']}  {len(b['videos'])} 条  {b['amounts'][-1]} 元  {b['result']}\n")
                box.config(state="disabled")
                return
            if d["closed"] or d["mode"]!="提交" or d["kind"]!="material":
                return messagebox.showinfo("执行历史","只能继续或放弃未完成的真实起量轮次。",parent=w)
            if action=="abandon":
                if messagebox.askyesno("放弃续跑","保留历史，不撤销已提交任务。确定放弃？",parent=w,default="no"):
                    d["closed"]=True
                    save(path,d)
                    w.destroy()
                return
            ids=[a for a in d["ids"] if d["states"].get(a) not in ("已完成","已跳过")]
            if not ids:
                return messagebox.showinfo("执行历史","无剩余账户",parent=w)
            w.destroy()
            self.editor.begin_temporary()
            self.apply_settings({k:v for k,v in d["settings"].items() if k not in DANGEROUS})
            self.ids_text.delete("1.0","end")
            self.ids_text.insert("1.0","\n".join(ids))
            self.on_accounts_modified()
            self.resume_path=path
            self.allow_submit.set(True)
            try:
                self.start("material",manual_retry=True)
            finally:
                self.resume_path=None
                self.editor.restore_if_idle()
                self.allow_submit.set(False)
        view.bind("<Double-1>",lambda e:use("detail"))
        for label,action in (("查看明细","detail"),("重扫剩余并续跑","resume"),("放弃续跑","abandon")):
            ttk.Button(w,text=label,command=lambda a=action:use(a)).pack(side="left",padx=10,pady=10)

    def bundle(self):
        path=filedialog.asksaveasfilename(initialfile="诊断记录.zip",defaultextension=".zip")
        if path:
            try:
                self.diag.export(path)
                self.append_log("已导出今日脱敏诊断包")
            except OSError as exc:
                messagebox.showerror("导出失败",str(exc))

    def refresh_metrics(self, force=False):
        now=time.monotonic()
        if not self.session or not self.started_at or (not force and now-self.last_tick<1):
            return
        self.last_tick=now
        if self.session.data["kind"] != "material":
            self.metrics_var.set("当前任务 · " + self.session.mode)
            return
        count,videos,budget=self.session.metrics()
        if self.batch_run:
            a,b,c = self.batch_run.totals
            count,videos,budget = count+a,videos+b,budget+c
        finished=sum(s not in ("等待中","执行中") for s in self.status_by_account.values())
        rate=(now-self.started_at)/finished if finished else 0
        eta=self.format_elapsed(rate*(len(self.account_ids)-finished)) if rate else "—"
        avg=f"{rate:.1f}s" if rate else "—"
        tag = "已处理" if self.session.mode=="提交" else "预计"
        if self.batch_run and self.batch_run.round_started:
            done = sum(self.status_by_account.get(a) not in ("等待中","执行中") for a in self.round_ids)
            elapsed = self.format_elapsed(now-self.batch_run.round_started)
            tag = f"本批 {done}/{len(self.round_ids)}    本轮 {elapsed}    {tag}"
        self.metrics_var.set(f"{tag} {count} 批 · {videos} 条 · {budget} 元    平均每户 {avg}    预计剩余 {eta}")
