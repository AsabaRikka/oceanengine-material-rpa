from tkinter import BOTH, END, LEFT, RIGHT, TOP, BOTTOM, VERTICAL, HORIZONTAL, X, Y
from tkinter import Canvas, Text, Frame, Label, ttk
from src.ui.themes.ui_theme import FONT_FAMILY, MONO_FONT, PALETTE

from datetime import datetime
from pathlib import Path
from tkinter import BooleanVar, StringVar, filedialog, messagebox
from src.ui.themes.ui_theme import get_dpi_scale, px, configure_styles, build_window_icon
from src.ui.tray.windows_tray import WindowsTrayManager
from src.core.schedule_manager import format_countdown, SCHEDULE_MODE_INTERVAL
from src.ui.panels.task_panel import TaskPanel
from src.ui.dashboard import Dashboard


from src.ui.console_tools import ConsoleTools
from src.ui.dialogs.account_import import load_accounts


class DesktopView(TaskPanel, Dashboard, ConsoleTools):
    def setup_view(self, version):
        self.version = version
        self.dpi_scale = get_dpi_scale(self.root)
        self.px = lambda value: px(value, self.dpi_scale)
        self.root.title(f"巨量引擎素材起量 RPA {self.version}")
        configure_styles(self.root, scale=self.dpi_scale)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        win_w = min(self.px(1380), int(sw * 0.90))
        win_h = min(self.px(900), int(sh * 0.90))
        pos_x = max(0, (sw - win_w) // 2)
        pos_y = max(0, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.minsize(min(self.px(1100), int(sw * 0.82)), min(self.px(700), int(sh * 0.78)))

        try:
            self._window_icon = build_window_icon(min(64, self.px(32)))
            self.root.iconphoto(True, self._window_icon)
        except Exception:
            self._window_icon = None

        # 循环起量与自动重试参数
        self.repeat_boost = BooleanVar(value=False)
        self.schedule_mode = StringVar(value=SCHEDULE_MODE_INTERVAL)
        self.interval_minutes = StringVar(value="60")
        self.schedule_times_text = StringVar(value="09:00, 12:00, 15:00, 18:00, 21:00")
        self.run_immediately = BooleanVar(value=True)
        self.auto_retry_count = StringVar(value="0")
        self.minimize_to_tray_on_close = BooleanVar(value=True)

        # 运行态与界面展示变量
        self.last_task_type = "material"
        self.is_running = False
        self.is_loop_waiting = False
        self.loop_round = 0
        self.next_run_at = None
        self.loop_config_desc = ""
        self.last_round_note = ""
        self.hidden_to_tray = False
        self._tray_tip_shown = False

        self.account_count_text = StringVar(value="已识别 0 个账户")
        self.progress_text = StringVar(value="账户 0/0 · 已完成 0/0 · 成功 0 · 跳过 0 · 失败 0")
        self.kpi_total_var = StringVar(value="0")
        self.kpi_success_var = StringVar(value="0")
        self.kpi_skip_var = StringVar(value="0")
        self.kpi_fail_var = StringVar(value="0")
        self.header_status_var = StringVar(value="● 待机中")
        self.loop_banner_title_var = StringVar(value="单次起量模式")
        self.loop_banner_detail_var = StringVar(
            value="勾选左侧“是否重复起量”即可全天自动定时起量，并支持最小化到 Windows 托盘后台挂机。"
        )

        self.build_ui()
        self.editor.initialize()
        self.exiting = False
        self.exit_prompt = False
        self.tray = None
        self.plan = None
        self.timer = None
        self.locked = []
        self.root.protocol("WM_DELETE_WINDOW", self.on_window_close)

    def _make_card(self, parent, padding=12):
        border = Frame(parent, bg=PALETTE["border"], bd=0, highlightthickness=0)
        body = ttk.Frame(border, style="Card.TFrame", padding=self.px(padding))
        body.pack(fill=BOTH, expand=True, padx=1, pady=1)
        return border, body

    def build_ui(self):
        p = self.px

        # ==================== 顶部导航栏（自然高度，绝不裁剪） ====================
        header = Frame(self.root, bg=PALETTE["surface"])
        header.pack(fill=X, side=TOP)
        Frame(self.root, bg=PALETTE["border"], height=1).pack(fill=X, side=TOP)

        header_left = Frame(header, bg=PALETTE["surface"])
        header_left.pack(side=LEFT, padx=(p(16), p(12)), pady=p(10))
        if self._window_icon:
            Label(header_left,image=self._window_icon,bg="white").pack(side=LEFT,padx=(0,p(9)))
        Label(
            header_left,
            text="巨量引擎  /  素材起量",
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 13, "bold"),
        ).pack(side=LEFT)
        Label(
            header_left,
            text=f" {self.version} ",
            bg=PALETTE["primary_light"],
            fg=PALETTE["primary_hover"],
            font=(FONT_FAMILY, 8, "bold"),
            padx=p(6),
            pady=p(2),
        ).pack(side=LEFT, padx=(p(8), p(10)))
        self.header_status_badge = Label(
            header_left,
            textvariable=self.header_status_var,
            bg="#f1f5f9",
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=p(10),
            pady=p(3),
        )
        self.header_status_badge.pack(side=LEFT)

        header_right = Frame(header, bg=PALETTE["surface"])
        header_right.pack(side=RIGHT, padx=(p(12), p(16)), pady=p(10))
        self.pause_button = ttk.Button(header_right,text="暂停",style="Small.TButton",
                                       command=self.toggle_pause,state="disabled")
        self.pause_button.pack(side=LEFT)
        self.emergency = ttk.Button(header_right,text="紧急停止",style="Danger.TButton",
                                    command=self.emergency_stop,state="disabled")
        self.emergency.pack(side=LEFT,padx=p(3))
        self.global_stop = ttk.Button(header_right, text="停止", style="Danger.TButton",
                                      command=self.stop, state="disabled")
        self.global_stop.pack(side=LEFT, padx=p(6))
        self.tray_button = ttk.Button(
            header_right,
            text="后台运行",
            style="AccentOutline.TButton",
            command=lambda: self.minimize_to_tray(show_tip=True),
        )
        self.tray_button.pack(side=LEFT, padx=(0, p(8)))
        ttk.Button(
            header_right,
            text="退出",
            style="Secondary.TButton",
            command=self.exit_app,
        ).pack(side=LEFT)

        # ==================== 主体左右可拖拽双栏 ====================
        main_body = ttk.Frame(self.root, style="App.TFrame", padding=p(12))
        main_body.pack(fill=BOTH, expand=True)

        h_paned = ttk.PanedWindow(main_body, orient=HORIZONTAL)
        h_paned.pack(fill=BOTH, expand=True)

        left_col = ttk.Frame(h_paned, style="App.TFrame", padding=(0, 0, p(8), 0))
        right_col = ttk.Frame(h_paned, style="App.TFrame", padding=(p(4), 0, 0, 0))
        h_paned.add(left_col, weight=0)
        h_paned.add(right_col, weight=1)


        self.build_tasks(left_col)
        self.build_dashboard(right_col)

    def init_tray(self):
        self.tray = WindowsTrayManager(
            title=f"巨量引擎素材起量 RPA {self.version}",
            on_show=lambda: self.ui_queue.put(("tray", self.restore_from_tray)),
            on_run_now=lambda: self.ui_queue.put(("tray", self.trigger_next_round_now)),
            on_stop=lambda: self.ui_queue.put(("tray", self.stop)),
            on_exit=lambda: self.ui_queue.put(("tray", self.exit_app)),
            get_state=self.get_tray_menu_state,
        )
        self.root.bind("<Destroy>", lambda e: self.tray.stop() if e.widget is self.root else None, add="+")

    def get_tray_menu_state(self):
        if self.is_loop_waiting and self.next_run_at is not None:
            rem = format_countdown((self.next_run_at - datetime.now()).total_seconds())
            status_text = f"循环待命 · 第{self.loop_round + 1}轮 剩余{rem}"
        elif self.is_running:
            prefix = f"第{self.loop_round}轮 " if self.loop_round > 0 else ""
            status_text = f"{prefix}正在执行中"
        else:
            status_text = "待机中"
        return {
            "status_text": status_text,
            "can_run_now": self.is_loop_waiting and not self.retry_wait,
            "can_stop": bool(self.is_running or self.is_loop_waiting),
        }

    def update_tray_state(self):
        if not self.tray:
            return
        if self.is_loop_waiting and self.next_run_at is not None:
            rem = format_countdown((self.next_run_at - datetime.now()).total_seconds())
            tip = f"巨量素材起量 RPA - 下轮 {self.next_run_at.strftime('%H:%M:%S')}（剩余 {rem}）"
            self.tray.update(tooltip=tip, state="waiting")
        elif self.is_running:
            round_part = f"第{self.loop_round}轮 " if self.loop_round > 0 else ""
            tip = f"巨量素材起量 RPA - {round_part}正在执行..."
            self.tray.update(tooltip=tip, state="running")
        else:
            self.tray.update(tooltip=f"巨量引擎素材起量 RPA {self.version} - 待机中", state="idle")

    def minimize_to_tray(self, show_tip=True):
        if self.tray is None:
            self.init_tray()
        if self.tray.ensure_icon():
            self.hidden_to_tray = True
            self.root.withdraw()
            self.update_tray_state()
            if show_tip and not self._tray_tip_shown:
                self._tray_tip_shown = True
                self.tray.notify(
                    "巨量引擎素材起量 RPA",
                    "程序已最小化到系统托盘继续后台运行。左键点击托盘图标可恢复窗口。",
                )
            elif show_tip:
                self.tray.notify("已转入后台托盘", self.get_tray_menu_state()["status_text"])
        else:
            self.root.iconify()
            self.append_log("当前系统环境无法创建托盘图标，已最小化到任务栏。")

    def restore_from_tray(self):
        self.hidden_to_tray = False
        self.root.deiconify()
        try:
            self.root.state("normal")
        except Exception:
            pass
        self.root.lift()
        self.root.focus_force()

    def on_window_close(self):
        if self.minimize_to_tray_on_close.get():
            self.minimize_to_tray(show_tip=True)
            return
        self.exit_app()

    def finish_exit(self):
        if self.worker and self.worker.is_alive():
            self.root.after(200, self.finish_exit)
            return
        self.is_running = self.is_loop_waiting = False
        self.exit_app()

    def exit_app(self):
        if self.is_running or self.is_loop_waiting or (self.worker and self.worker.is_alive()):
            self.restore_from_tray()
            self.exit_prompt = True
            ok = messagebox.askyesno(
                "确认退出",
                "当前有任务或定时循环正在运行，彻底退出将会停止任务并关闭浏览器。确定要退出吗？",
            )
            self.exit_prompt = False
            if not ok:
                return
            self.emergency_stop()
            if self.worker and self.worker.is_alive():
                self.exit_prompt = True
                self.root.after(200, self.finish_exit)
                return
            for rpa in list(self.current_rpas or ([self.current_rpa] if self.current_rpa else [])):
                rpa.abort()
        if self.tray:
            self.tray.stop()
        if not self.is_running and not self.is_loop_waiting:
            self.editor.capture()
        self.editor.flush()
        self.exiting = True
        self.root.destroy()

    # ==================== 交互辅助 ====================
    def on_accounts_modified(self, _event=None):
        count = len(self.parse_account_ids(self.ids_text.get("1.0", END)))
        self.account_count_text.set(f"{count} 个账户")

    def import_accounts_from_file(self):
        path = filedialog.askopenfilename(
            title="选择账户 ID 文本文件",
            filetypes=[("文本文件", "*.txt;*.csv;*.xlsx"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            ids = load_accounts(path)
        except Exception as exc:
            messagebox.showerror("读取失败",str(exc))
            return
        if not ids:
            return
        self.ids_text.delete("1.0", END)
        self.ids_text.insert("1.0", "\n".join(ids))
        self.on_accounts_modified()
        self.append_log(f"已从文件导入 {len(ids)} 个账户 ID")

    def clear_accounts(self):
        if self.is_running or self.is_loop_waiting:
            messagebox.showinfo("正在执行", "任务运行或循环待命期间暂不支持清空列表。")
            return
        self.ids_text.delete("1.0", END)
        self.on_accounts_modified()
