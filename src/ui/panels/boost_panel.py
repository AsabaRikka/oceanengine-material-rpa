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
        scroll.pack(side=RIGHT, fill=Y)
        canvas.pack(fill=BOTH, expand=True)
        tab_material = ttk.Frame(canvas, style="Card.TFrame")
        window = canvas.create_window(0, 0, anchor="nw", window=tab_material)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        tab_material.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        def wheel(event):
            if str(event.widget).startswith(str(canvas)) and tab_material.winfo_height() > canvas.winfo_height():
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        self.root.bind("<MouseWheel>", wheel, add="+")
        mat_grid = ttk.Frame(tab_material, style="Card.TFrame")
        mat_grid.pack(fill=X, pady=(0, p(8)))
        ttk.Label(mat_grid, text="起量预算", style="CardText.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(mat_grid, textvariable=self.budget, width=12).grid(
            row=0, column=1, sticky="w", padx=(p(6), p(18))
        )
        ttk.Label(mat_grid, text="调控时长(小时)", style="CardText.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Entry(mat_grid, textvariable=self.duration, width=8).grid(row=0, column=3, sticky="w", padx=(p(6), 0))

        options = ttk.Frame(tab_material, style="Card.TFrame")
        options.pack(fill=X, pady=(0, p(6)))
        for n, (text, var) in enumerate([
            ("允许点击确定提交任务", self.allow_submit),
            ("提交后核对后台记录", self.verify_history),
            ("提高起量力度 / 放量探索", self.enable_boost_strength),
            ("每户结束自动关页", self.auto_close),
            ("项目全素材起量", self.all_videos),
        ]):
            button = ttk.Checkbutton(options, text=text, variable=var, style="Card.TCheckbutton")
            button.grid(row=n//2, column=n%2, columnspan=2 if n==4 else 1, sticky="w", padx=(0,p(8)), pady=p(2))
            if n == 4:
                button.config(command=self.update_video_mode)
        ttk.Label(options, text="消耗范围", style="CardText.TLabel").grid(row=3,column=0,sticky="w")
        self.range_box = ttk.Combobox(options, textvariable=self.spend_range, values=RANGES,
                                     state="readonly", width=19)
        self.range_box.grid(row=3,column=1,sticky="w",pady=p(3))

        # 循环起量与自动重试高亮面板
        loop_border = Frame(tab_material, bg=PALETTE["primary_border"], bd=0)
        loop_border.pack(fill=X, pady=(0, p(8)))
        loop_box = ttk.Frame(loop_border, style="LoopBox.TFrame", padding=p(10))
        loop_box.pack(fill=BOTH, expand=True, padx=1, pady=1)

        ttk.Checkbutton(
            loop_box,
            text="是否重复起量（勾选后全天定时自动循环）",
            variable=self.repeat_boost,
            style="LoopBold.TCheckbutton",
            command=self.sync_schedule_controls,
        ).pack(anchor="w")

        interval_row = ttk.Frame(loop_box, style="LoopBox.TFrame")
        interval_row.pack(fill=X, pady=(p(6), p(3)))
        self.rb_interval = ttk.Radiobutton(
            interval_row,
            text="按间隔：每隔",
            value=SCHEDULE_MODE_INTERVAL,
            variable=self.schedule_mode,
            style="Loop.TRadiobutton",
            command=self.on_schedule_mode_changed,
        )
        self.rb_interval.pack(side=LEFT)
        self.interval_spin = ttk.Spinbox(interval_row, from_=1, to=1440, textvariable=self.interval_minutes, width=6)
        self.interval_spin.pack(side=LEFT, padx=p(6))
        ttk.Label(interval_row, text="分钟执行一轮（1~1440）", style="LoopText.TLabel").pack(side=LEFT)

        times_row = ttk.Frame(loop_box, style="LoopBox.TFrame")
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
            loop_box,
            text="示例：09:00, 12:00, 15:00, 18:00, 21:00（24小时制，跨天循环）",
            style="LoopMuted.TLabel",
            wraplength=p(430),
            justify=LEFT,
        ).pack(anchor="w", padx=(p(22), 0), pady=(0, p(5)))

        self.run_immediately_chk = ttk.Checkbutton(
            loop_box,
            text="启动时先立即起量 1 轮（不勾选则等到设定时间再开始）",
            variable=self.run_immediately,
            style="Loop.TCheckbutton",
            command=self.sync_schedule_controls,
        )
        self.run_immediately_chk.pack(anchor="w", pady=(0, p(5)))

        retry_row = ttk.Frame(loop_box, style="LoopBox.TFrame")
        retry_row.pack(fill=X, pady=(p(2), p(4)))
        ttk.Label(retry_row, text="失败/跳过自动重试", style="LoopText.TLabel").pack(side=LEFT)
        self.auto_retry_spin = ttk.Spinbox(retry_row, from_=0, to=10, textvariable=self.auto_retry_count, width=4)
        self.auto_retry_spin.pack(side=LEFT, padx=p(6))
        ttk.Label(retry_row, text="次（0=不重试，间隔5~30秒）", style="LoopMuted.TLabel").pack(side=LEFT)

        ttk.Checkbutton(
            loop_box,
            text="关闭窗口(×)时最小化到 Windows 托盘后台运行",
            variable=self.minimize_to_tray_on_close,
            style="Loop.TCheckbutton",
        ).pack(anchor="w", pady=(p(2), 0))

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
            text="■ 停止",
            style="Danger.TButton",
            command=self.stop,
            state="disabled",
        )
        self.stop_button.pack(side=LEFT, padx=(p(8), 0))

        tools = ttk.Frame(actions,style="Card.TFrame")
        tools.pack(fill=X,pady=(p(5),0))
        self.extra_buttons = []
        for title,cmd in (("仅扫描预估",self.scan),("保护与模板",self.open_settings),("历史与续跑",self.open_history)):
            button = ttk.Button(tools,text=title,style="Small.TButton",command=cmd)
            button.pack(side=LEFT,fill=X,expand=True,padx=p(1))
            self.extra_buttons.append(button)
        self.run_now_button = ttk.Button(
            actions,
            text="⏩ 跳过等待，立即执行下一轮",
            style="AccentOutline.TButton",
            command=self.trigger_next_round_now,
            state="disabled",
        )
        self.run_now_button.pack(fill=X, pady=(p(8), 0))
