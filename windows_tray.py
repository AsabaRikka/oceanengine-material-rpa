import ctypes
from ctypes import wintypes
import math
import sys
import threading


IS_WINDOWS = sys.platform == "win32"

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_INFO = 0x00000001

MF_STRING = 0x00000000
MF_GRAYED = 0x00000001
MF_DISABLED = 0x00000002
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002

DIB_RGB_COLORS = 0
BI_RGB = 0

MENU_ID_SHOW = 1001
MENU_ID_STATUS = 1002
MENU_ID_RUN_NOW = 1003
MENU_ID_STOP = 1004
MENU_ID_EXIT = 1005


if IS_WINDOWS:
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    gdi32 = ctypes.windll.gdi32

    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    class ICONINFO(ctypes.Structure):
        _fields_ = [
            ("fIcon", wintypes.BOOL),
            ("xHotspot", wintypes.DWORD),
            ("yHotspot", wintypes.DWORD),
            ("hbmMask", wintypes.HBITMAP),
            ("hbmColor", wintypes.HBITMAP),
        ]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user32.SetMenuDefaultItem.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
    user32.CreateIconIndirect.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int

    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    gdi32.CreateBitmap.restype = wintypes.HBITMAP
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL


ICON_PALETTES = {
    "idle": ((37, 99, 235), (29, 78, 216)),        # 巨量蓝
    "running": ((5, 150, 105), (4, 120, 87)),      # 运行绿
    "waiting": ((217, 119, 6), (180, 83, 9)),      # 定时等待橙
}


def _create_status_hicon(state="idle", size=32):
    """用纯 Win32 GDI 绘制 32x32 带抗锯齿圆角徽章与闪电图标的 HICON，无第三方依赖。"""
    if not IS_WINDOWS:
        return None
    top_rgb, bottom_rgb = ICON_PALETTES.get(state, ICON_PALETTES["idle"])
    pixels = bytearray(size * size * 4)

    # 简单闪电多边形点位（归一化到 [0, 1]）
    bolt_upper = [(0.56, 0.16), (0.31, 0.54), (0.50, 0.54), (0.56, 0.16)]
    bolt_lower = [(0.44, 0.84), (0.69, 0.46), (0.50, 0.46), (0.44, 0.84)]

    def point_in_tri(px, py, tri):
        (x1, y1), (x2, y2), (x3, y3) = tri[0], tri[1], tri[2]
        d1 = (px - x2) * (y1 - y2) - (x1 - x2) * (py - y2)
        d2 = (px - x3) * (y2 - y3) - (x2 - x3) * (py - y3)
        d3 = (px - x1) * (y3 - y1) - (x3 - x1) * (py - y1)
        has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
        has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
        return not (has_neg and has_pos)

    radius = size * 0.24
    half = size / 2.0
    box_half = half - 1.5 - radius

    for y in range(size):
        t = y / max(1, size - 1)
        bg_r = int(top_rgb[0] * (1 - t) + bottom_rgb[0] * t)
        bg_g = int(top_rgb[1] * (1 - t) + bottom_rgb[1] * t)
        bg_b = int(top_rgb[2] * (1 - t) + bottom_rgb[2] * t)
        for x in range(size):
            dx = max(abs(x + 0.5 - half) - box_half, 0.0)
            dy = max(abs(y + 0.5 - half) - box_half, 0.0)
            dist = math.hypot(dx, dy) - radius
            alpha = max(0.0, min(1.0, 0.5 - dist))
            if alpha <= 0.0:
                continue

            nx = (x + 0.5) / size
            ny = (y + 0.5) / size
            in_bolt = point_in_tri(nx, ny, bolt_upper) or point_in_tri(nx, ny, bolt_lower)

            if in_bolt:
                r, g, b = 255, 255, 255
            else:
                r, g, b = bg_r, bg_g, bg_b

            a = int(alpha * 255)
            idx = (y * size + x) * 4
            # BGRA (top-down DIB when biHeight < 0)
            pixels[idx] = b
            pixels[idx + 1] = g
            pixels[idx + 2] = r
            pixels[idx + 3] = a

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits_ptr = ctypes.c_void_p()
    hdc = user32.GetDC(None)
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
    user32.ReleaseDC(None, hdc)
    if not hbm_color or not bits_ptr.value:
        if hbm_color:
            gdi32.DeleteObject(hbm_color)
        return None

    ctypes.memmove(bits_ptr.value, bytes(pixels), len(pixels))
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)

    icon_info = ICONINFO()
    icon_info.fIcon = True
    icon_info.xHotspot = 0
    icon_info.yHotspot = 0
    icon_info.hbmMask = hbm_mask
    icon_info.hbmColor = hbm_color
    hicon = user32.CreateIconIndirect(ctypes.byref(icon_info))

    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return hicon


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
