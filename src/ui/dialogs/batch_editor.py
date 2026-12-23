"""分批起量编辑器。队列草稿仅在当前程序中保留。"""
from dataclasses import replace
from tkinter import Toplevel, StringVar, BooleanVar, ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from src.models.batch import Batch
from src.ui.controllers.account_batches import BatchRun
from src.ui.dialogs.account_import import load_accounts
from src.models.task import RANGES


class BatchEditor:
    def __init__(self, ui, groups=None):
        self.ui = ui
        self.retry = groups is not None
        self.groups = list(groups or ui.batch_draft or [
            Batch("批次 1", ui.ids_text.get("1.0","end-1c"), ui.budget.get(), ui.duration.get(),
                  "", ui.spend_range.get(), ui.all_videos.get(), ui.enable_boost_strength.get(),
                  ui.verify_history.get())])
        w = self.window = Toplevel(ui.root)
        w.title("分批起量 · 按列表顺序执行一次")
        w.transient(ui.root)
        w.protocol("WM_DELETE_WINDOW",self.close)
        p = ui.px
        body = ttk.Frame(w,style="Card.TFrame",padding=p(14))
        body.pack(fill="both",expand=True)
        foot = ttk.Frame(body,style="Card.TFrame")
        foot.pack(side="bottom",fill="x",pady=(p(14),0))
        left = ttk.Frame(body,style="Card.TFrame")
        left.pack(side="left",fill="both",expand=True,padx=(0,p(16)))
        right = ttk.Frame(body,style="Card.TFrame")
        right.pack(side="right",fill="both",expand=True)
        right.columnconfigure(1,weight=1)
        right.rowconfigure(2,weight=1)
        self.summary = StringVar()
        ttk.Label(left,textvariable=self.summary,style="CardTitle.TLabel").pack(anchor="w",pady=(0,p(9)))
        bar = ttk.Frame(left,style="Card.TFrame")
        bar.pack(side="bottom",fill="x",pady=(p(8),0))
        for text,action in [("+ 新增",self.add),("上移",lambda:self.move(-1)),
                            ("下移",lambda:self.move(1)),("移除",self.remove)]:
            ttk.Button(bar,text=text,command=action,width=5,style="Small.TButton").pack(side="left",padx=(0,p(4)))
        cols = ("name","count","budget","hours","start")
        table = self.table = ttk.Treeview(left,columns=cols,show="headings",selectmode="browse",height=9,style="Modern.Treeview")
        for key,title,width in zip(cols,("批次","账户","预算/元","小时","开始"),(100,48,76,46,102)):
            table.heading(key,text=title)
            table.column(key,width=p(width),minwidth=p(36),anchor="center")
        scroll = ttk.Scrollbar(left,command=table.yview)
        scroll.pack(side="right",fill="y")
        table.config(yscrollcommand=scroll.set)
        table.pack(fill="both",expand=True)
        table.bind("<<TreeviewSelect>>",self.select)
        self.fields = {}
        for row,(key,label) in enumerate([("name","批次名称"),("budget","每任务预算（元）"),
                                        ("duration","调控时长（小时）"),("start","最早开始时间")]):
            r = row+2 if row else 0
            ttk.Label(right,text=label,style="CardText.TLabel").grid(row=r,column=0,sticky="w",pady=p(4))
            var = self.fields[key] = StringVar()
            ttk.Entry(right,textvariable=var,width=23).grid(row=r,column=1,sticky="ew",padx=(p(8),0))
        ttk.Label(right,text="账户 ID",style="CardText.TLabel").grid(row=1,column=0,sticky="w")
        files=ttk.Frame(right,style="Card.TFrame")
        files.grid(row=1,column=1,sticky="e",pady=p(5))
        ttk.Button(files,text="取主界面",command=self.from_main,style="Small.TButton").pack(side="left")
        ttk.Button(files,text="导入文件",command=self.load,style="Small.TButton").pack(side="left")
        self.ids=ScrolledText(right,height=5,width=33,relief="solid",borderwidth=1)
        self.ids.grid(row=2,columnspan=2,sticky="nsew",pady=(0,p(6)))
        ttk.Label(right,text="留空顺延，或填 HH:MM、YYYY-MM-DD HH:MM",
                  style="CardMuted.TLabel").grid(row=6,columnspan=2,sticky="w")
        ttk.Label(right,text="消耗范围",style="CardText.TLabel").grid(row=7,column=0,sticky="w")
        self.fields["spend_range"]=StringVar()
        self.range=ttk.Combobox(right,textvariable=self.fields["spend_range"],state="readonly",values=RANGES,width=20)
        self.range.grid(row=7,column=1,pady=p(6),sticky="ew",padx=(p(8),0))
        for r,(key,text) in enumerate([("all_videos","项目全素材起量（每任务最多 100 条）"),
                ("enable_boost_strength","提高起量力度 / 放量探索"),("verify_history","提交后核对后台记录")],8):
            var=self.fields[key]=BooleanVar()
            ttk.Checkbutton(right,text=text,variable=var,style="Card.TCheckbutton").grid(
                row=r,columnspan=2,sticky="w",pady=p(2))
        ttk.Label(foot,text="按顺序各跑一次，前批未结束则顺延。共用并发、关页和保护设置，每批单独计算每轮限额。",
                  style="CardMuted.TLabel").pack(anchor="w",pady=(0,p(8)))
        self.submit=BooleanVar(value=False)
        ttk.Checkbutton(foot,text="允许本次队列真实提交",variable=self.submit,style="Card.TCheckbutton").pack(side="left")
        ttk.Button(foot,text="开始分批起量",style="Primary.TButton",command=self.start).pack(side="right")
        ttk.Button(foot,text="关闭" if self.retry else "保留草稿并关闭",style="Small.TButton",
                   command=self.close).pack(side="right",padx=p(8))
        self.loading=False
        for var in self.fields.values():
            var.trace_add("write",self.change)
        self.ids.bind("<<Modified>>",self.change)
        self.show(0)
        w.update_idletasks()
        x=max(0,ui.root.winfo_rootx()+(ui.root.winfo_width()-w.winfo_reqwidth())//2)
        y=max(0,ui.root.winfo_rooty()+(ui.root.winfo_height()-w.winfo_reqheight())//2)
        w.geometry(f"+{x}+{y}")
        w.grab_set()

    def capture(self):
        self.groups[self.index]=Batch(raw=self.ids.get("1.0","end-1c"),**{
            k:v.get().strip() if isinstance(v,StringVar) else v.get() for k,v in self.fields.items()})

    def change(self,*args):
        if self.loading or not hasattr(self,"index"):
            return
        if self.ids.edit_modified():
            self.ids.edit_modified(False)
        self.capture()
        self.draw(self.index)
        self.range.config(state="disabled" if self.groups[self.index].all_videos else "readonly")

    def draw(self,i):
        g=self.groups[i]
        values=(g.name,len(g.accounts()),g.budget,g.duration,g.start or "顺序执行")
        if self.table.exists(str(i)):
            self.table.item(str(i),values=values)
        else:
            self.table.insert("","end",iid=str(i),values=values)
        self.summary.set(f"执行顺序   {len(self.groups)} 批 · {sum(len(b.accounts()) for b in self.groups)} 户")

    def show(self,i):
        self.loading=True
        self.index=i
        g=self.groups[i]
        for k,v in self.fields.items():
            v.set(getattr(g,k))
        self.ids.delete("1.0","end")
        self.ids.insert("1.0",g.raw)
        self.ids.edit_modified(False)
        self.range.config(state="disabled" if g.all_videos else "readonly")
        for j in range(len(self.groups)):
            self.draw(j)
        self.table.selection_set(str(i))
        self.table.see(str(i))
        self.loading=False

    def select(self,event):
        selected=self.table.selection()
        if selected and int(selected[0])!=self.index:
            self.capture()
            self.show(int(selected[0]))

    def add(self):
        self.capture()
        self.groups.append(replace(self.groups[self.index],name=f"批次 {len(self.groups)+1}",raw="",start=""))
        self.show(len(self.groups)-1)
        self.ids.focus_set()

    def move(self,step):
        self.capture()
        dest=self.index+step
        if 0<=dest<len(self.groups):
            self.groups.insert(dest,self.groups.pop(self.index))
            self.show(dest)

    def remove(self):
        if len(self.groups)>1 and messagebox.askyesno("移除批次","从队列移除当前批次？",parent=self.window,default="no"):
            self.groups.pop(self.index)
            self.table.delete(str(len(self.groups)))
            self.show(min(self.index,len(self.groups)-1))

    def from_main(self):
        if self.ids.get("1.0","end-1c").strip() and not messagebox.askyesno(
                "替换账户","用主界面账户替换本批列表？",parent=self.window,default="no"):
            return
        self.ids.delete("1.0","end")
        self.ids.insert("1.0",self.ui.ids_text.get("1.0","end-1c"))

    def load(self):
        path=filedialog.askopenfilename(parent=self.window,filetypes=[("账户列表","*.txt *.csv *.xlsx")])
        if path:
            try:
                ids=load_accounts(path)
                if ids:
                    self.ids.delete("1.0","end")
                    self.ids.insert("1.0","\n".join(ids))
            except Exception as exc:
                messagebox.showerror("导入失败",str(exc),parent=self.window)

    def close(self):
        self.capture()
        if not self.retry:
            self.ui.batch_draft=list(self.groups)
        self.window.destroy()

    def start(self):
        self.capture()
        try:
            run=BatchRun(self.ui,self.groups,self.submit.get())
        except ValueError as exc:
            return messagebox.showwarning("请检查批次",str(exc),parent=self.window)
        if run.submit:
            details="\n".join(g.describe() for g in self.groups[:10])
            if len(self.groups)>10:
                details+=f"\n另有 {len(self.groups)-10} 批，请核对左侧列表。"
            if not messagebox.askyesno("确认真实提交",f"将真实执行 {len(self.groups)} 批，共 {len(run.labels)} 户。\n"
                 f"{details}\n全量模式每个任务独立计预算，日预算按天计算。确定执行全部批次？",
                 parent=self.window,default="no"):
                return
        self.close()
        run.begin()
