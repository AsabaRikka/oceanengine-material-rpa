from tkinter import Canvas, Frame, Label, ttk

from src.ui.themes.palette import FONT_FAMILY, PALETTE


class Overview:
    def build_metrics(self, parent):
        p = self.px
        row = Frame(parent, bg="white")
        row.pack(fill="x",pady=(0,p(8)))
        for i,(title,var,color,tint) in enumerate([
            ("账户总数",self.kpi_total_var,"#205dd6","#eaf1ff"),
            ("已完成",self.kpi_success_var,"#09866b","#e1f8ef"),
            ("已跳过",self.kpi_skip_var,"#ae681a","#fff3dc"),
            ("执行失败",self.kpi_fail_var,"#c84851","#ffebef")]):
            row.columnconfigure(i,weight=1,uniform="stats")
            box = Frame(row,bg="white")
            box.grid(row=0,column=i,sticky="ew",padx=p(14),pady=p(12))
            icon = Canvas(box,width=p(32),height=p(32),bg="white",highlightthickness=0)
            icon.pack(side="left",padx=(0,p(10)))
            icon.create_oval(p(1),p(1),p(31),p(31),fill=tint,outline="")
            if i==0:
                icon.create_oval(p(13),p(8),p(19),p(14),outline=color,width=p(2))
                icon.create_arc(p(9),p(17),p(23),p(27),start=0,extent=180,style="arc",outline=color,width=p(2))
            else:
                strokes = [[(10,16,14,20,22,12)],[(11,11,17,16,11,21),(21,11,21,21)],
                           [(11,11,21,21),(11,21,21,11)]][i-1]
                for line in strokes:
                    icon.create_line(*map(p,line),fill=color,width=p(2),capstyle="round",joinstyle="round")
            Label(box,text=title,font=(FONT_FAMILY,9),fg="#596982",bg="white").pack(anchor="w")
            Label(box,textvariable=var,font=("Segoe UI",17,"bold"),fg="#15243d",bg="white").pack(anchor="w")

    def build_preview(self, parent):
        p = self.px
        self.empty_hint = Frame(parent,bg="white")
        self.empty_hint.place(x=0,y=0,relwidth=1,relheight=1)
        self.empty = Frame(self.empty_hint,bg="white")
        mark = Canvas(self.empty,width=p(86),height=p(62),bg="white",highlightthickness=0)
        mark.pack()
        mark.create_oval(p(8),p(2),p(79),p(61),fill="#eff5ff",outline="")
        for i in range(3):
            y=10+i*15
            mark.create_rectangle(p(18),p(y),p(69),p(y+12),fill="white",outline="#c8dcff",width=p(1))
            mark.create_oval(p(23),p(y+4),p(27),p(y+8),fill="#2466e0",outline="")
            mark.create_line(p(32),p(y+6),p(62-i*5),p(y+6),fill="#9abaf2",width=p(2))
        Label(self.empty,text="从第一批账户开始",bg="white",fg=PALETTE["text"],
              font=(FONT_FAMILY,11,"bold")).pack(pady=(p(8),p(3)))
        Label(self.empty,text="在左侧粘贴账户 ID 或导入文件，即可预览执行顺序",
              bg="white",fg=PALETTE["text_subtle"],font=(FONT_FAMILY,9)).pack()
        self.preview = ttk.Treeview(self.empty_hint,columns=("name","count","budget","hours","scope","time"),
                                    show="headings",style="Modern.Treeview",height=3)
        for col,title,width in zip(self.preview["columns"],
                ("批次名称","账户数","每任务预算","时长","素材范围","首轮开始"),(124,60,95,60,118,120)):
            self.preview.heading(col,text=title,anchor="w")
            self.preview.column(col,width=p(width),minwidth=p(55),anchor="w")
        self.preview.bind("<Double-1>",self.pick_batch)
        self.preview.bind("<MouseWheel>",self.scroll_preview)

    def scroll_preview(self, event):
        self.preview.yview_scroll(-3 if event.delta > 0 else 3,"units")
        return "break"

    def pick_batch(self,event):
        row=self.preview.identify_row(event.y)
        if row:
            self.editor.switch(int(row))

    def preview_batches(self,groups):
        if self.is_running or self.is_loop_waiting or not hasattr(self,"empty_hint"):
            return
        total = sum(len(g.accounts()) for g in groups)
        if not self.account_ids:
            self.kpi_total_var.set(str(total))
            self.progress_text.set(f"{len(groups)} 批   /   {total} 户")
            self.metrics_var.set("双击下方任一批次可编辑参数" if total else "等待添加账户")
        elif self.editor.dirty:
            self.monitor.select(0)
        if total==0 and len(groups)==1:
            self.preview.pack_forget()
            self.empty.place(relx=.5,rely=.5,anchor="center")
            return
        self.empty.place_forget()
        self.preview.pack(fill="both",expand=True)
        self.preview.delete(*self.preview.get_children())
        for i,g in enumerate(groups):
            self.preview.insert("","end",iid=str(i),values=(g.name,len(g.accounts()),g.budget+" 元",
                g.duration+" 小时","全项目视频" if g.all_videos else g.spend_range,g.start or "顺序执行"))
        self.preview.selection_set(str(self.editor.index))
        self.preview.see(str(self.editor.index))
