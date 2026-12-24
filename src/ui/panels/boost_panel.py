from tkinter import BOTH, LEFT, RIGHT, BOTTOM, VERTICAL, X, Y
from tkinter import Canvas, Frame, ttk
from src.ui.themes.ui_theme import PALETTE
from src.models.task import RANGES
from src.core.schedule_manager import SCHEDULE_MODE_INTERVAL, SCHEDULE_MODE_DAILY_TIMES


class BoostPanel:
    def build_boost_panel(self):
        p = self.px
        # ----- Tab 1：素材起量（含循环定时 & 自动重试）-----
        tab_material = ttk.Frame(self.task_tabs, style="Card.TFrame", padding=(p(8), p(10), p(8), p(6)))
        self.task_tabs.add(tab_material, text="素材起量")

        actions = ttk.Frame(tab_material, style="Card.TFrame")
        actions.pack(side=BOTTOM, fill=X)
        scroll = ttk.Scrollbar(tab_material, orient=VERTICAL)
        canvas = Canvas(tab_material, bg=PALETTE["surface"], highlightthickness=0,
                        width=p(415), height=p(350), yscrollcommand=scroll.set)
        scroll.config(command=canvas.yview)
        def resize(*_):
            if tab_material.winfo_reqheight() > canvas.winfo_height()+2:
                if not scroll.winfo_manager():
                    scroll.pack(side=RIGHT,fill=Y,before=canvas)
            else:
                scroll.pack_forget()
                canvas.yview_moveto(0)
        canvas.pack(fill=BOTH, expand=True)
        tab_material = ttk.Frame(canvas, style="Card.TFrame")
        window = canvas.create_window(0, 0, anchor="nw", window=tab_material)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        tab_material.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        canvas.bind("<Configure>",resize,add="+")
        tab_material.bind("<Configure>",resize,add="+")
        def wheel(event):
            if str(event.widget).startswith(str(canvas)) and tab_material.winfo_height() > canvas.winfo_height():
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        self.root.bind("<MouseWheel>", wheel, add="+")
        mat_grid = ttk.Frame(tab_material, style="Card.TFrame")
        mat_grid.pack(fill=X, pady=(0, p(8)))
        for i,(title,var) in enumerate([("每任务预算（元）",self.budget),("调控时长（小时）",self.duration)]):
            mat_grid.columnconfigure(i,weight=1,uniform="inputs")
            pad = (0,p(6)) if i == 0 else (p(6),0)
            ttk.Label(mat_grid,text=title,style="CardMuted.TLabel").grid(row=0,column=i,sticky="w",padx=pad)
            ttk.Entry(mat_grid,textvariable=var,width=10).grid(row=1,column=i,sticky="ew",padx=pad,pady=(p(4),0))
        options = ttk.Frame(tab_material,style="Card.TFrame")
        options.pack(fill=X,pady=(0,p(8)))
        options.columnconfigure(0,weight=1,uniform="option")
        options.columnconfigure(1,weight=1,uniform="option")
        modes = ttk.Frame(options,style="Card.TFrame")
        modes.grid(row=0,columnspan=2,sticky="ew",pady=(0,p(5)))
        modes.columnconfigure(0,weight=1,uniform="mode")
        modes.columnconfigure(1,weight=1,uniform="mode")
        self.mode_buttons = {}
        for row,(key,title) in enumerate((("all","项目全素材起量"),("auto","消耗前 100（自动补位）"),
                                          ("strict","指定前 N（不补位）"))):
            button = ttk.Radiobutton(modes,text=title,value=key,variable=self.video_mode,
                                     style="Card.TRadiobutton",command=self.choose_video_mode)
            button.grid(row=row,column=0,sticky="w",pady=p(2))
            self.mode_buttons[key] = button
        ttk.Label(modes,text="各项目单独选取 · 仅视频",style="CardMuted.TLabel").grid(row=0,column=1,sticky="w")
        rank = ttk.Frame(modes,style="Card.TFrame")
        rank.grid(row=2,column=1,sticky="ew",pady=(p(3),0))
        ttk.Label(rank,text="前",style="CardMuted.TLabel").pack(side=LEFT,padx=(0,p(6)))
        self.rank_entry = ttk.Entry(rank,textvariable=self.rank_count,width=7)
        self.rank_entry.pack(side=LEFT)
        ttk.Label(rank,text="名",style="CardMuted.TLabel").pack(side=LEFT,padx=p(6))
        for n,(text,var) in enumerate([("提高起量力度 / 放量探索",self.enable_boost_strength),
                                       ("提交后核对后台记录",self.verify_history)]):
            button=ttk.Checkbutton(options,text=text,variable=var,style="Card.TCheckbutton")
            button.grid(row=1,column=n,sticky="w",pady=p(4))
        period = ttk.Frame(modes,style="Card.TFrame")
        period.grid(row=1,column=1,sticky="ew")
        ttk.Label(period,text="消耗",style="CardMuted.TLabel").pack(side=LEFT,padx=(0,p(5)))
        self.range_box=ttk.Combobox(period,textvariable=self.spend_range,values=RANGES,state="readonly",width=10)
        self.range_box.pack(fill=X,expand=True)
        ttk.Label(options,text="首轮最早开始（选填）",style="CardText.TLabel").grid(row=2,column=0,sticky="w")
        ttk.Entry(options,textvariable=self.editor.fields["start"],width=15).grid(row=2,column=1,sticky="ew")
        ttk.Label(options,text="留空顺序执行，或填 18:30、2026-12-31 18:30",style="CardMuted.TLabel").grid(
            row=3,column=0,columnspan=2,sticky="w",pady=(p(5),0))
        # 循环起量与自动重试高亮面板
        loop_border = Frame(tab_material, bg=PALETTE["primary_border"], bd=0)
        loop_border.pack(fill=X, pady=(0, p(8)))
        loop_box = ttk.Frame(loop_border, style="LoopBox.TFrame", padding=p(10))
        loop_box.pack(fill=BOTH, expand=True, padx=1, pady=1)

        self.repeat_button = ttk.Checkbutton(loop_box,text="重复起量  ·  全部批次共用",
            variable=self.repeat_boost,style="LoopBold.TCheckbutton",command=self.sync_schedule_controls)
        self.repeat_button.pack(anchor="w")
        self.timing = ttk.Frame(loop_box,style="LoopBox.TFrame")
        interval_row = ttk.Frame(self.timing, style="LoopBox.TFrame")
        interval_row.pack(fill=X, pady=(p(6), p(3)))
        self.rb_interval = ttk.Radiobutton(
            interval_row,
            text="整轮完成后，等待",
            value=SCHEDULE_MODE_INTERVAL,
            variable=self.schedule_mode,
            style="Loop.TRadiobutton",
            command=self.on_schedule_mode_changed,
        )
        self.rb_interval.pack(side=LEFT)
        self.interval_spin = ttk.Spinbox(interval_row, from_=1, to=1440, textvariable=self.interval_minutes, width=6)
        self.interval_spin.pack(side=LEFT, padx=p(6))
        ttk.Label(interval_row, text="分钟再执行", style="LoopText.TLabel").pack(side=LEFT)

        times_row = ttk.Frame(self.timing, style="LoopBox.TFrame")
        times_row.pack(fill=X, pady=(p(3), p(2)))
        self.rb_daily = ttk.Radiobutton(
            times_row,
            text="每日定点：",
            value=SCHEDULE_MODE_DAILY_TIMES,
            variable=self.schedule_mode,
            style="Loop.TRadiobutton",
            command=self.on_schedule_mode_changed,
        )
        self.rb_daily.pack(side=LEFT)
        self.schedule_times_entry = ttk.Entry(times_row, textvariable=self.schedule_times_text, width=26)
        self.schedule_times_entry.pack(side=LEFT, fill=X, expand=True, padx=(p(4), 0))

        ttk.Label(
            self.timing,
            text="例如 09:00, 15:00, 21:00，运行中跳过重叠时间点",
            style="LoopMuted.TLabel",
            wraplength=p(430),
            justify=LEFT,
        ).pack(anchor="w", padx=(p(22), 0), pady=(0, p(5)))

        self.run_immediately_chk = ttk.Checkbutton(
            self.timing,
            text="启动时先执行第一轮",
            variable=self.run_immediately,
            style="Loop.TCheckbutton",
            command=self.sync_schedule_controls,
        )
        self.run_immediately_chk.pack(anchor="w", pady=(0, p(5)))

        retry_row = ttk.Frame(loop_box, style="LoopBox.TFrame")
        retry_row.pack(fill=X, pady=(p(2), p(4)))
        ttk.Label(retry_row, text="失败或跳过后重试", style="LoopText.TLabel").pack(side=LEFT)
        self.auto_retry_spin = ttk.Spinbox(retry_row, from_=0, to=10, textvariable=self.auto_retry_count, width=4)
        self.auto_retry_spin.pack(side=LEFT, padx=p(6))
        ttk.Label(retry_row, text="次，0 为不重试", style="LoopMuted.TLabel").pack(side=LEFT)

        shared = ttk.Frame(loop_box,style="LoopBox.TFrame")
        shared.pack(fill=X)
        for text,var in (("每户结束自动关页",self.auto_close),("关闭窗口时最小化到托盘",self.minimize_to_tray_on_close)):
            ttk.Checkbutton(shared,text=text,variable=var,style="Loop.TCheckbutton").pack(side=LEFT,padx=(0,p(9)))
        auth = ttk.Frame(actions,style="Card.TFrame")
        auth.pack(fill=X,pady=(p(3),0))
        ttk.Checkbutton(auth,text="允许本次真实提交",variable=self.allow_submit,
                        style="Card.TCheckbutton").pack(side=LEFT)
        self.mode_badge=ttk.Label(auth,textvariable=self.scope,style="CardText.TLabel")
        self.mode_badge.pack(side=RIGHT)
        mat_actions = ttk.Frame(actions, style="Card.TFrame")
        mat_actions.pack(fill=X, pady=(p(4), 0))
        self.start_button = ttk.Button(
            mat_actions,
            text="▶ 开始素材起量",
            style="Primary.TButton",
            command=self.start_material,
        )
        self.start_button.pack(side=LEFT, fill=X, expand=True)
        self.stop_button = ttk.Button(
            mat_actions,
            text="停止",
            style="Danger.TButton",
            command=self.stop,
            state="disabled",
        )
        self.stop_button.pack(side=LEFT, padx=(p(8), 0))

        tools = ttk.Frame(actions,style="Card.TFrame")
        tools.pack(fill=X,pady=(p(5),0))
        self.extra_buttons = []
        for title,cmd in (("扫描当前批",self.scan),("保护与模板",self.open_settings),("历史与续跑",self.open_history)):
            button = ttk.Button(tools,text=title,style="Small.TButton",command=cmd)
            button.pack(side=LEFT,fill=X,expand=True,padx=p(1))
            self.extra_buttons.append(button)
        self.run_now_button = ttk.Button(
            actions,
            text="跳过等待，立即执行下一轮",
            style="AccentOutline.TButton",
            command=self.trigger_next_round_now,
            state="disabled",
        )
