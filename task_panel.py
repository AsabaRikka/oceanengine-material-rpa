from tkinter import BOTH, END, LEFT, RIGHT, TOP, BOTTOM, VERTICAL, HORIZONTAL, X, Y
from tkinter import Canvas, Text, Frame, Label, ttk
from ui_theme import FONT_FAMILY, MONO_FONT, PALETTE

from boost_dates import RANGES
from control_tasks import MODES
from schedule_manager import SCHEDULE_MODE_INTERVAL, SCHEDULE_MODE_DAILY_TIMES


class TaskPanel:
    def build_tasks(self, left_col):
        p = self.px
        self.left_col = left_col
        # ========== 左侧 1：账户列表卡片 ==========
        ids_card, ids_body = self._make_card(left_col, padding=10)
        ids_card.pack(fill=X, pady=(0, p(10)))

        ids_header = ttk.Frame(ids_body, style="Card.TFrame")
        ids_header.pack(fill=X, pady=(0, p(6)))
        ttk.Label(ids_header, text="账户 ID 列表", style="CardTitle.TLabel").pack(side=LEFT)
        Label(
            ids_header,
            textvariable=self.account_count_text,
            bg=PALETTE["primary_light"],
            fg=PALETTE["primary_hover"],
            font=(FONT_FAMILY, 8, "bold"),
            padx=p(6),
            pady=p(2),
        ).pack(side=LEFT, padx=(p(8), p(8)))
        ttk.Button(ids_header, text="清空", width=4, style="Small.TButton", command=self.clear_accounts).pack(side=RIGHT)
        ttk.Button(ids_header, text="导入文件", width=7, style="Small.TButton", command=self.import_accounts_from_file).pack(
            side=RIGHT, padx=(0, p(6))
        )

        ttk.Button(ids_header, text="分批起量", style="Small.TButton", width=7,
                   command=self.open_batches).pack(side=RIGHT,padx=(0,p(5)))
        ids_wrap = Frame(ids_body, bg=PALETTE["border_strong"], bd=0)
        ids_wrap.pack(fill=X)
        ids_inner = Frame(ids_wrap, bg="#ffffff")
        ids_inner.pack(fill=BOTH, expand=True, padx=1, pady=1)
        ids_scroll = ttk.Scrollbar(ids_inner, orient=VERTICAL)
        self.ids_text = Text(
            ids_inner,
            height=3,
            width=42,
            font=(MONO_FONT, 10),
            bg="#ffffff",
            fg=PALETTE["text"],
            relief="flat",
            padx=p(8),
            pady=p(5),
            yscrollcommand=ids_scroll.set,
            insertbackground=PALETTE["primary"],
        )
        ids_scroll.config(command=self.ids_text.yview)
        ids_scroll.pack(side=RIGHT, fill=Y)
        self.ids_text.pack(side=LEFT, fill=BOTH, expand=True)
        self.ids_text.bind("<KeyRelease>", self.on_accounts_modified)
        self.ids_text.bind("<<Paste>>", lambda _e: self.root.after(10, self.on_accounts_modified))

        ttk.Label(
            ids_body,
            text="每行一个账户 ID（支持逗号/空格分隔），首次运行请在弹出的浏览器中完成登录。",
            style="CardMuted.TLabel",
            wraplength=p(410),
            justify=LEFT,
        ).pack(anchor="w", pady=(p(5), 0))

        # ========== 左侧 2：任务配置选项卡卡片 ==========
        cfg_card, cfg_body = self._make_card(left_col, padding=10)
        cfg_card.pack(fill=BOTH, expand=True)

        global_bar = ttk.Frame(cfg_body, style="Card.TFrame")
        global_bar.pack(fill=X, pady=(0, p(8)))
        ttk.Label(global_bar, text="并发数", style="CardText.TLabel").pack(side=LEFT)
        ttk.Spinbox(global_bar, from_=1, to=5, textvariable=self.concurrency, width=4).pack(
            side=LEFT, padx=(p(6), p(12))
        )
        ttk.Checkbutton(
            global_bar,
            text="系统 Chrome",
            variable=self.use_system_chrome,
            style="Card.TCheckbutton",
        ).pack(side=LEFT)
        ttk.Checkbutton(global_bar,text="智能限流",variable=self.adaptive,
                        style="Card.TCheckbutton").pack(side=LEFT,padx=p(4))
        ttk.Button(
            global_bar,
            text="刷新登录态",
            style="Small.TButton",
            command=self.refresh_login,
        ).pack(side=RIGHT)

        self.task_tabs = ttk.Notebook(cfg_body)
        self.task_tabs.pack(fill=BOTH, expand=True)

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

        # ----- Tab 2：问题素材清理 -----
        tab_cleanup = ttk.Frame(self.task_tabs, style="Card.TFrame", padding=(p(10), p(12), p(10), p(8)))
        self.task_tabs.add(tab_cleanup, text="清理素材")

        ttk.Label(
            tab_cleanup,
            text="批量打开各账户首个项目的视频素材（全部分页），自动勾选“重复投放”与“审核不通过”的素材。",
            style="CardText.TLabel",
            wraplength=p(430),
            justify=LEFT,
        ).pack(anchor="w", pady=(0, p(10)))
        ttk.Checkbutton(
            tab_cleanup,
            text="确认删除有问题的素材（不勾选仅选中，不执行删除）",
            variable=self.confirm_delete_materials,
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(0, p(8)))
        ttk.Label(
            tab_cleanup,
            text="安全机制：删除前跨页二次核验目标素材 ID、勾选与弹窗数量，一致后仅点确定一次；不操作投放开关。",
            style="CardMuted.TLabel",
            wraplength=p(430),
            justify=LEFT,
        ).pack(anchor="w", pady=(0, p(14)))
        ttk.Checkbutton(tab_cleanup, text="每户结束后关页（仅预览也关闭，删除时回读结果）",
                        variable=self.close_materials, style="Card.TCheckbutton").pack(anchor="w")
        self.select_materials_button = ttk.Button(
            tab_cleanup,
            text="开始批量清理问题素材",
            style="Primary.TButton",
            command=getattr(self, "start_select_materials", None),
        )
        self.select_materials_button.pack(fill=X)
        if not hasattr(self, "start_select_materials"):
            self.task_tabs.forget(tab_cleanup)

        # ----- Tab 3：ROI / 广告 / 删除项目 -----
        tab_tools = ttk.Frame(self.task_tabs, style="Card.TFrame", padding=(p(10), p(12), p(10), p(8)))
        self.task_tabs.add(tab_tools, text="ROI / 广告 / 项目")

        ttk.Label(tab_tools, text="批量修改 ROI 系数", style="CardTitle.TLabel").pack(anchor="w")
        roi_row = ttk.Frame(tab_tools, style="Card.TFrame")
        roi_row.pack(fill=X, pady=(p(6), p(4)))
        ttk.Label(roi_row, text="目标 ROI 系数", style="CardText.TLabel").pack(side=LEFT)
        ttk.Entry(roi_row, textvariable=self.roi_value, width=10).pack(side=LEFT, padx=(p(8), p(10)))
        self.roi_button = ttk.Button(
            roi_row, text="批量修改 ROI", style="Secondary.TButton", command=self.start_roi
        )
        self.roi_button.pack(side=RIGHT)
        ttk.Checkbutton(tab_tools, text="允许实际修改 ROI（独立确认）",
                        variable=self.roi_submit, style="Card.TCheckbutton").pack(anchor="w")
        ttk.Separator(tab_tools, orient=HORIZONTAL).pack(fill=X, pady=p(6))

        ad_panel = ttk.Frame(tab_tools, style="Card.TFrame")
        if hasattr(self, "start_ad_toggle"):
            ad_panel.pack(fill=X)
        ttk.Label(ad_panel, text="批量暂停 / 开启广告", style="CardTitle.TLabel").pack(anchor="w")
        ad_row = ttk.Frame(ad_panel, style="Card.TFrame")
        ad_row.pack(fill=X, pady=(p(6), p(4)))
        ttk.Label(ad_row, text="目标状态", style="CardText.TLabel").pack(side=LEFT)
        ttk.Combobox(
            ad_row,
            textvariable=self.ad_target_state,
            values=("暂停", "开启"),
            state="readonly",
            width=8,
        ).pack(side=LEFT, padx=(p(8), p(10)))
        self.ad_toggle_button = ttk.Button(
            ad_row, text="批量切换广告", style="Secondary.TButton", command=getattr(self, "start_ad_toggle", None)
        )
        self.ad_toggle_button.pack(side=RIGHT)
        ttk.Checkbutton(
            ad_panel,
            text="允许实际修改广告状态（不勾选仅识别，不点击开关）",
            variable=self.allow_ad_toggle,
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(p(2), p(10)))
        ttk.Separator(tab_tools, orient=HORIZONTAL).pack(fill=X, pady=p(6))

        ttk.Label(tab_tools, text="批量删除项目", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Checkbutton(
            tab_tools,
            text="允许最终确认删除项目（不勾选只停在确认弹窗）",
            variable=self.allow_confirm_delete_project,
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(p(6), p(8)))
        self.delete_project_button = ttk.Button(
            tab_tools,
            text="批量删除项目",
            style="Danger.TButton",
            command=self.start_delete_projects,
        )
        self.delete_project_button.pack(fill=X)

        tab = ttk.Frame(self.task_tabs, style="Card.TFrame", padding=p(12))
        self.task_tabs.add(tab, text="调控任务")
        ttk.Label(tab, text="批量删除调控任务", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(tab, text="各账户首个项目 · 全部分页 · 默认仅预览", style="CardMuted.TLabel").pack(anchor="w", pady=p(8))
        ttk.Combobox(tab, textvariable=self.task_filter, values=MODES, state="readonly").pack(anchor="w")
        ttk.Checkbutton(tab, text="确认删除调控任务", variable=self.confirm_tasks,
                        style="Card.TCheckbutton").pack(anchor="w", pady=p(10))
        self.tasks_button = ttk.Button(tab, text="批量删除调控任务", style="Danger.TButton",
                                       command=self.start_controls)
        self.tasks_button.pack(fill=X)
