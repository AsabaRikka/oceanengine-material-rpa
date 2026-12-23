from tkinter import BOTH, END, LEFT, RIGHT, TOP, BOTTOM, VERTICAL, HORIZONTAL, X, Y
from src.ui.dialogs.batch_editor import BatchEditor
from tkinter import StringVar, Canvas, Text, Frame, Label, ttk
from src.ui.themes.ui_theme import FONT_FAMILY, MONO_FONT, PALETTE

from src.models.task import RANGES
from src.features.control.control_tasks import MODES
from src.core.schedule_manager import SCHEDULE_MODE_INTERVAL, SCHEDULE_MODE_DAILY_TIMES
from src.ui.panels.boost_panel import BoostPanel

class TaskPanel(BoostPanel):
    def build_tasks(self, left_col):
        p = self.px
        self.left_col = left_col
        # ========== 左侧 1：账户列表卡片 ==========
        ids_card, ids_body = self._make_card(left_col, padding=10)
        ids_card.pack(fill=X, pady=(0, p(10)))

        ids_header = ttk.Frame(ids_body, style="Card.TFrame")
        ids_header.pack(fill=X, pady=(0, p(6)))
        ttk.Label(ids_header, text="账户批次", style="CardTitle.TLabel").pack(side=LEFT)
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

        self.scope = StringVar(value="仅预览")
        self.batch_hint = StringVar()
        bar = ttk.Frame(ids_body,style="Card.TFrame")
        bar.pack(fill=X)
        ids_wrap = Frame(ids_body, bg=PALETTE["border_strong"], bd=0)
        ids_wrap.pack(fill=X)
        ids_inner = Frame(ids_wrap, bg="#ffffff")
        ids_inner.pack(fill=BOTH, expand=True, padx=1, pady=1)
        ids_scroll = ttk.Scrollbar(ids_inner, orient=VERTICAL)
        self.ids_text = Text(
            ids_inner,
            height=3,
            width=32,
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

        self.editor = BatchEditor(self,bar)
        hint = ttk.Frame(ids_body,style="Card.TFrame")
        hint.pack(fill=X,pady=(p(5),0))
        ttk.Label(hint,textvariable=self.batch_hint,style="CardMuted.TLabel").pack(side=LEFT)
        ttk.Label(hint,textvariable=self.editor.note,style="CardMuted.TLabel").pack(side=RIGHT)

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
            text="刷新登录",
            style="Small.TButton",
            command=self.refresh_login,
        ).pack(side=RIGHT)

        self.task_tabs = ttk.Notebook(cfg_body)
        self.task_tabs.pack(fill=BOTH, expand=True)
        self.build_boost_panel()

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
        self.task_tabs.add(tab_tools, text="ROI 与广告")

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
