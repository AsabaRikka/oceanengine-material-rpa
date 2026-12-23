from collections import deque
from tkinter import BOTH, END, LEFT, RIGHT, TOP, BOTTOM, VERTICAL, HORIZONTAL, X, Y
from src.ui.panels.overview import Overview
from tkinter import Canvas, Text, Frame, Label, ttk
from src.ui.themes.ui_theme import FONT_FAMILY, MONO_FONT, PALETTE

import time


class Dashboard(Overview):
    def build_dashboard(self, right_col):
        self.diagnostic_history = deque(maxlen=256)
        p = self.px

        self.build_metrics(right_col)
        self.banner_border = Frame(right_col, bg=PALETTE["border"], bd=0)
        self.banner_border.pack(fill=X, pady=(0, p(10)))
        self.banner_body = Frame(self.banner_border, bg=PALETTE["surface"], padx=p(14), pady=p(10))
        self.banner_body.pack(fill=BOTH, expand=True, padx=1, pady=1)

        banner_top = Frame(self.banner_body, bg=PALETTE["surface"])
        banner_top.pack(fill=X)
        self.banner_title_label = Label(
            banner_top,
            textvariable=self.loop_banner_title_var,
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 10, "bold"),
        )
        self.banner_title_label.pack(side=LEFT)
        self.banner_progress_label = Label(
            banner_top,
            textvariable=self.progress_text,
            bg=PALETTE["surface"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
        )
        self.banner_progress_label.pack(side=RIGHT)

        self.banner_detail_label = Label(
            self.banner_body,
            textvariable=self.loop_banner_detail_var,
            bg=PALETTE["surface"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
        )
        self.banner_detail_label.pack(anchor="w", pady=(p(3), p(6)))

        ttk.Label(self.banner_body,textvariable=self.metrics_var,style="CardText.TLabel").pack(anchor="w",pady=(0,p(4)))
        self.progressbar = ttk.Progressbar(
            self.banner_body,
            style="Modern.Horizontal.TProgressbar",
            orient=HORIZONTAL,
            mode="determinate",
            maximum=100,
            value=0,
        )
        self.progressbar.pack(fill=X)

        # ========== 右侧 2：可拖拽上下分栏（进度表 + 日志终端）==========
        v_paned = ttk.PanedWindow(right_col, orient=VERTICAL)
        v_paned.pack(fill=BOTH, expand=True)

        prog_card, prog_body = self._make_card(v_paned, padding=10)
        v_paned.add(prog_card, weight=3)

        prog_toolbar = ttk.Frame(prog_body, style="Card.TFrame")
        prog_toolbar.pack(fill=X, pady=(0, p(8)))
        ttk.Label(prog_toolbar, text="执行明细", style="CardTitle.TLabel").pack(side=LEFT)
        self.export_failed_button = ttk.Button(
            prog_toolbar,
            text="导出异常账户",
            style="Small.TButton",
            command=self.export_failed_or_skipped,
            state="disabled",
        )
        self.export_failed_button.pack(side=RIGHT)
        self.retry_failed_button = ttk.Button(
            prog_toolbar,
            text="重试失败和跳过",
            style="Small.TButton",
            command=self.retry_failed_or_skipped,
            state="disabled",
        )
        self.retry_failed_button.pack(side=RIGHT, padx=(0, p(6)))

        monitor_tabs = ttk.Notebook(prog_body)
        monitor_tabs.pack(fill=BOTH, expand=True)

        self.monitor = monitor_tabs
        plan = ttk.Frame(monitor_tabs, style="Card.TFrame", padding=(0,p(6),0,0))
        monitor_tabs.add(plan,text="批次计划")
        self.build_preview(plan)
        table_tab = ttk.Frame(monitor_tabs, style="Card.TFrame", padding=(0, p(6), 0, 0))
        monitor_tabs.add(table_tab, text="账户进度")
        columns = ("seq", "account", "status", "step", "elapsed", "total_elapsed", "note", "batch")
        horizontal = ttk.Scrollbar(table_tab, orient=HORIZONTAL)
        horizontal.pack(side=BOTTOM,fill=X)
        tree_scroll_y = ttk.Scrollbar(table_tab, orient=VERTICAL)
        self.tree = ttk.Treeview(
            table_tab,
            columns=columns, displaycolumns=("seq","batch","account","status","step","elapsed","total_elapsed","note"),
            show="headings",
            height=8,
            style="Modern.Treeview",
            yscrollcommand=tree_scroll_y.set,
        )
        horizontal.config(command=self.tree.xview)
        self.tree.config(xscrollcommand=horizontal.set)
        tree_scroll_y.config(command=self.tree.yview)
        for key, text, width, anchor in [
            ("seq", "序号", p(40), "center"),
            ("batch","所属批次",p(88),"w"),
            ("account", "账户 ID", p(145), "w"),
            ("status", "状态", p(70), "center"),
            ("step", "当前步骤", p(128), "w"),
            ("elapsed", "本步耗时", p(76), "center"),
            ("total_elapsed", "全步骤耗时", p(88), "center"),
            ("note", "备注 / 详情", p(143), "w"),
        ]:
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, anchor=anchor, minwidth=width if key != "note" else p(135))
        self.tree.tag_configure("running", background="#eff6ff", foreground="#1d4ed8")
        self.tree.tag_configure("success", background="#ecfdf5", foreground="#047857")
        self.tree.tag_configure("skip", background="#f8fafc", foreground="#64748b")
        self.tree.tag_configure("fail", background="#fef2f2", foreground="#dc2626")
        self.tree.tag_configure("retrying", background="#fffbeb", foreground="#b45309")
        self.tree.tag_configure("stopped", background="#f1f5f9", foreground="#475569")
        self.tree.tag_configure("pending", background="#ffffff", foreground="#334155")
        tree_scroll_y.pack(side=RIGHT, fill=Y)
        self.tree.bind("<Double-1>", self.show_details)
        self.tree.pack(side=LEFT, fill=BOTH, expand=True)


        queue_tab = ttk.Frame(monitor_tabs, style="Card.TFrame", padding=(0, p(6), 0, 0))
        monitor_tabs.add(queue_tab, text="队列概览")
        q_scroll = ttk.Scrollbar(queue_tab, orient=VERTICAL)
        self.queue_list = Text(
            queue_tab,
            height=8,
            width=40,
            font=(MONO_FONT, 10),
            bg="#ffffff",
            fg=PALETTE["text"],
            relief="flat",
            wrap="none",
            padx=p(8),
            pady=p(6),
            yscrollcommand=q_scroll.set,
        )
        q_scroll.config(command=self.queue_list.yview)
        q_scroll.pack(side=RIGHT, fill=Y)
        self.queue_list.pack(side=LEFT, fill=BOTH, expand=True)
        self.queue_list.tag_configure("current", background="#2563eb", foreground="#ffffff")
        self.queue_list.tag_configure("success", foreground="#047857")
        self.queue_list.tag_configure("skip", foreground="#64748b")
        self.queue_list.tag_configure("fail", foreground="#dc2626")
        self.queue_list.tag_configure("retrying", foreground="#d97706")
        self.queue_list.tag_configure("pending", foreground="#111827")
        self.queue_list.config(state="disabled")

        log_card, log_body = self._make_card(v_paned, padding=10)
        v_paned.add(log_card, weight=2)
        v_paned.bind("<Map>",lambda _: v_paned.after_idle(lambda: v_paned.sashpos(0,int(v_paned.winfo_height()*.68))))

        log_header = ttk.Frame(log_body, style="Card.TFrame")
        log_header.pack(fill=X, pady=(0, p(6)))
        ttk.Label(log_header, text="运行日志", style="CardTitle.TLabel").pack(side=LEFT)
        ttk.Button(log_header, text="清空日志", style="Small.TButton", command=self.clear_log).pack(side=RIGHT)
        ttk.Button(log_header,text="诊断包",style="Small.TButton",command=self.bundle).pack(side=RIGHT)
        ttk.Button(log_header, text="导出报错日志", style="Small.TButton", command=self.export_log).pack(
            side=RIGHT, padx=(0, p(6))
        )

        log_wrap = Frame(log_body, bg=PALETTE["log_bg"])
        log_wrap.pack(fill=BOTH, expand=True)
        log_scroll = ttk.Scrollbar(log_wrap, orient=VERTICAL)
        self.log_text = Text(
            log_wrap,
            height=4,
            width=56,
            font=(MONO_FONT, 9),
            bg=PALETTE["log_bg"],
            fg=PALETTE["log_fg"],
            relief="flat",
            padx=p(10),
            pady=p(6),
            yscrollcommand=log_scroll.set,
            insertbackground="#93c5fd",
        )
        log_scroll.config(command=self.log_text.yview)
        log_scroll.pack(side=RIGHT, fill=Y)
        self.log_text.pack(side=LEFT, fill=BOTH, expand=True)
        self.log_text.tag_configure("time", foreground="#64748b")
        self.log_text.tag_configure("info", foreground="#e2e8f0")
        self.log_text.tag_configure("success", foreground="#34d399")
        self.log_text.tag_configure("warn", foreground="#fbbf24")
        self.log_text.tag_configure("error", foreground="#f87171")
        self.log_text.tag_configure("accent", foreground="#60a5fa")
        self.log_text.insert(END,"  系统就绪    ","accent")
        self.log_text.insert(END,"默认仅预览，启动后在这里查看执行记录。\n","info")

    def _set_banner_style(self, kind="idle"):
        if kind == "running":
            bg, border, title_fg = PALETTE["success_bg"], "#a7f3d0", "#065f46"
            badge_bg, badge_fg, badge_text = PALETTE["success_bg"], PALETTE["success"], "● 执行中"
        elif kind == "waiting":
            bg, border, title_fg = PALETTE["warning_bg"], PALETTE["warning_border"], "#92400e"
            badge_bg, badge_fg, badge_text = PALETTE["warning_bg"], PALETTE["warning"], "● 循环待命中"
        else:
            bg, border, title_fg = PALETTE["surface"], PALETTE["border"], PALETTE["text"]
            badge_bg, badge_fg, badge_text = "#f1f5f9", PALETTE["text_muted"], "● 待机中"

        bg = "#ffffff"
        self.banner_border.config(bg=border)
        self.banner_body.config(bg=bg)
        for widget in (self.banner_title_label, self.banner_progress_label, self.banner_detail_label):
            widget.config(bg=bg)
        self.banner_title_label.master.config(bg=bg)
        self.banner_title_label.config(fg=title_fg)
        self.header_status_var.set(badge_text)
        self.header_status_badge.config(bg=badge_bg, fg=badge_fg)

    def append_log(self, message):
        text = str(message)
        tag = "info"
        if any(word in text for word in ("失败", "异常", "错误", "阻止")):
            tag = "error"
        elif any(word in text for word in ("跳过", "重试", "停止", "超时")):
            tag = "warn"
        elif any(word in text for word in ("处理完成", "全部账户已成功", "汇总：")):
            tag = "success"
        elif any(word in text for word in ("第 ", "定时循环", "立即执行", "==========")):
            tag = "accent"
        stamp = f"[{time.strftime('%H:%M:%S')}] "
        if "[诊断]" in text:
            self.diagnostic_history.append(stamp + text)
        self.log_text.insert(END, stamp, ("time",))
        self.log_text.insert(END, f"{text}\n", (tag,))
        if int(self.log_text.index("end-1c").split(".")[0]) > 2500:
            self.log_text.delete("1.0","501.0")
        self.log_text.see(END)
        try:
            self.diag.log(text,tag=="error")
        except OSError as exc:
            self.log_text.insert(END,f"日志写入失败 {exc}\n",("error",))

    def show_details(self, event):
        from tkinter import messagebox
        row = self.tree.identify_row(event.y)
        if row:
            values = self.tree.item(row,"values")
            messagebox.showinfo("账户执行详情", "\n".join(str(v) for v in values if v))
