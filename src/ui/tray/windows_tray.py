from src.ui.tray.win32 import (
    IS_WINDOWS, MENU_ID_EXIT, MENU_ID_RUN_NOW, MENU_ID_SHOW, MENU_ID_STATUS,
    MENU_ID_STOP, MF_DISABLED, MF_GRAYED, MF_SEPARATOR, MF_STRING,
    NIF_ICON, NIF_INFO, NIF_MESSAGE, NIF_TIP, NIIF_INFO,
    NIM_ADD, NIM_DELETE, NIM_MODIFY, NOTIFYICONDATAW, TPM_BOTTOMALIGN,
    TPM_LEFTALIGN, TPM_RIGHTBUTTON, WM_CLOSE, WM_COMMAND, WM_CONTEXTMENU,
    WM_DESTROY, WM_LBUTTONDBLCLK, WM_LBUTTONUP, WM_RBUTTONUP, WM_TRAYICON,
    WNDCLASSEXW, WNDPROC, kernel32, shell32, user32
)
import ctypes
from ctypes import wintypes
import threading
from src.ui.tray.icons import _create_status_hicon, ICON_PALETTES


class WindowsTrayManager:
    """原生 Windows 系统托盘管理器（无外部依赖，独立消息线程运行）。"""

    _class_seq = 0

    def __init__(
        self,
        title="巨量引擎素材起量 RPA",
        on_show=None,
        on_run_now=None,
        on_stop=None,
        on_exit=None,
        get_state=None,
    ):
        self.title = title
        self.on_show = on_show
        self.on_run_now = on_run_now
        self.on_stop = on_stop
        self.on_exit = on_exit
        self.get_state = get_state or (lambda: {"status_text": "待机中", "can_run_now": False, "can_stop": False})

        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._thread = None
        self._hwnd = None
        self._class_name = None
        self._hinstance = None
        self._wndproc_ref = None
        self._icons = {}
        self._current_state = "idle"
        self._tooltip = title[:127]
        self._icon_added = False
        self._taskbar_created_msg = 0
        self._stopped = False

    @property
    def is_active(self):
        with self._lock:
            return bool(self._hwnd and self._icon_added and not self._stopped)

    def ensure_icon(self):
        if self.is_active:
            return True
        if not IS_WINDOWS or self._stopped:
            return False
        if not (self._thread and self._thread.is_alive()):
            return self.start()
        return self._add_tray_icon()

    def start(self):
        if not IS_WINDOWS:
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stopped = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="WindowsTrayThread", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return bool(self._hwnd and self._icon_added)

    def stop(self):
        if not IS_WINDOWS:
            return
        self._stopped = True
        with self._lock:
            hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)

    def update(self, tooltip=None, state=None):
        if not IS_WINDOWS or self._stopped:
            return
        with self._lock:
            if tooltip is not None:
                self._tooltip = str(tooltip)[:127]
            if state in ICON_PALETTES:
                self._current_state = state
            if not self._hwnd or not self._icon_added:
                return
            nid = self._make_nid(NIF_TIP | NIF_ICON)
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def notify(self, title, message):
        if not IS_WINDOWS or self._stopped:
            return
        with self._lock:
            if not self._hwnd or not self._icon_added:
                return
            nid = self._make_nid(NIF_INFO)
            nid.szInfoTitle = str(title)[:63]
            nid.szInfo = str(message)[:255]
            nid.dwInfoFlags = NIIF_INFO
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _make_nid(self, flags):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._icons.get(self._current_state) or next(iter(self._icons.values()), None)
        nid.szTip = self._tooltip[:127]
        return nid

    def _add_tray_icon(self):
        with self._lock:
            if not self._hwnd:
                return False
            nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
            self._icon_added = ok
            return ok

    def _remove_tray_icon(self):
        with self._lock:
            if self._hwnd and self._icon_added:
                nid = NOTIFYICONDATAW()
                nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                nid.hWnd = self._hwnd
                nid.uID = 1
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
                self._icon_added = False

    def _show_context_menu(self):
        state = {}
        try:
            state = self.get_state() or {}
        except Exception:
            state = {}
        status_text = state.get("status_text") or "待机中"
        can_run_now = bool(state.get("can_run_now"))
        can_stop = bool(state.get("can_stop"))

        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            user32.AppendMenuW(hmenu, MF_STRING, MENU_ID_SHOW, "显示主窗口")
            user32.SetMenuDefaultItem(hmenu, MENU_ID_SHOW, 0)
            user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED | MF_DISABLED, MENU_ID_STATUS, f"状态：{status_text[:48]}")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            run_flags = MF_STRING if can_run_now else (MF_STRING | MF_GRAYED | MF_DISABLED)
            user32.AppendMenuW(hmenu, run_flags, MENU_ID_RUN_NOW, "立即执行下一轮起量")
            stop_flags = MF_STRING if can_stop else (MF_STRING | MF_GRAYED | MF_DISABLED)
            user32.AppendMenuW(hmenu, stop_flags, MENU_ID_STOP, "停止当前任务/循环")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, MENU_ID_EXIT, "彻底退出程序")

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self._hwnd)
            user32.TrackPopupMenu(hmenu, TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON, pt.x, pt.y, 0, self._hwnd, None)
            user32.PostMessageW(self._hwnd, 0, 0, 0)
        finally:
            user32.DestroyMenu(hmenu)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == self._taskbar_created_msg and self._taskbar_created_msg:
            self._add_tray_icon()
            return 0
        if msg == WM_TRAYICON:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                if self.on_show:
                    self.on_show()
                return 0
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_context_menu()
                return 0
        elif msg == WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == MENU_ID_SHOW and self.on_show:
                self.on_show()
            elif cmd == MENU_ID_RUN_NOW and self.on_run_now:
                self.on_run_now()
            elif cmd == MENU_ID_STOP and self.on_stop:
                self.on_stop()
            elif cmd == MENU_ID_EXIT and self.on_exit:
                self.on_exit()
            return 0
        elif msg == WM_CLOSE:
            self._remove_tray_icon()
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            self._remove_tray_icon()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run_loop(self):
        WindowsTrayManager._class_seq += 1
        self._class_name = f"OceanEngineRPATray_{WindowsTrayManager._class_seq}"
        self._hinstance = kernel32.GetModuleHandleW(None)
        self._taskbar_created_msg = user32.RegisterWindowMessageW("TaskbarCreated")
        self._wndproc_ref = WNDPROC(self._wndproc)

        for key in ICON_PALETTES:
            hicon = _create_status_hicon(key, size=32)
            if hicon:
                self._icons[key] = hicon

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = self._hinstance
        wc.lpszClassName = self._class_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        hwnd = user32.CreateWindowExW(
            0, self._class_name, self.title, 0,
            0, 0, 0, 0, None, None, self._hinstance, None,
        )
        with self._lock:
            self._hwnd = hwnd
        if not hwnd:
            user32.UnregisterClassW(self._class_name, self._hinstance)
            self._ready.set()
            return

        self._add_tray_icon()
        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._remove_tray_icon()
        with self._lock:
            self._hwnd = None
            icons = list(self._icons.values())
            self._icons.clear()
        for hicon in icons:
            user32.DestroyIcon(hicon)
        user32.UnregisterClassW(self._class_name, self._hinstance)
