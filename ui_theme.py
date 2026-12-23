import ctypes
import math
import sys
from tkinter import PhotoImage, ttk


PALETTE = {
    "bg": "#f1f5f9",
    "surface": "#ffffff",
    "surface_alt": "#f8fafc",
    "border": "#e2e8f0",
    "border_strong": "#cbd5e1",
    "text": "#0f172a",
    "text_muted": "#475569",
    "text_subtle": "#64748b",
    "primary": "#2563eb",
    "primary_hover": "#1d4ed8",
    "primary_light": "#eff6ff",
    "primary_border": "#bfdbfe",
    "success": "#059669",
    "success_bg": "#ecfdf5",
    "warning": "#d97706",
    "warning_bg": "#fffbeb",
    "warning_border": "#fde68a",
    "danger": "#dc2626",
    "danger_hover": "#b91c1c",
    "danger_bg": "#fef2f2",
    "log_bg": "#0f172a",
    "log_fg": "#e2e8f0",
}

FONT_FAMILY = "Microsoft YaHei UI"
MONO_FONT = "Consolas"


def enable_windows_dpi_awareness():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_dpi_scale(root):
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except Exception:
        return 1.0


def px(value, scale=1.0):
    return max(1, int(round(value * scale)))


def _hex_to_rgb(hex_color):
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _blend_hex(fg_hex, bg_hex, alpha):
    a = max(0.0, min(1.0, alpha))
    fr, fg, fb = _hex_to_rgb(fg_hex)
    br, bg, bb = _hex_to_rgb(bg_hex)
    r = int(round(fr * a + br * (1.0 - a)))
    g = int(round(fg * a + bg * (1.0 - a)))
    b = int(round(fb * a + bb * (1.0 - a)))
    return f"#{r:02x}{g:02x}{b:02x}"


def _dist_to_segment(px_val, py_val, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-9:
        return math.hypot(px_val - x1, py_val - y1)
    t = max(0.0, min(1.0, ((px_val - x1) * dx + (py_val - y1) * dy) / length_sq))
    return math.hypot(px_val - (x1 + t * dx), py_val - (y1 + t * dy))


def _render_checkbox_photo(size, fill_hex, border_hex, bg_hex, checked=False, check_hex="#ffffff"):
    """绘制清晰抗锯齿圆角复选框图标（自动随 DPI 缩放，含纯白勾选对号）。"""
    img = PhotoImage(width=size, height=size)
    half = size / 2.0
    radius = max(2.5, size * 0.22)
    border_w = max(1.5, size * 0.10)
    inset = max(1.0, size * 0.06)
    box_half = half - inset - radius

    # 对号折线段（归一化坐标）
    p1 = (size * 0.25, size * 0.52)
    p2 = (size * 0.43, size * 0.70)
    p3 = (size * 0.76, size * 0.32)
    stroke_r = max(1.2, size * 0.085)

    rows = []
    for y in range(size):
        row_colors = []
        for x in range(size):
            dx = max(abs(x + 0.5 - half) - box_half, 0.0)
            dy = max(abs(y + 0.5 - half) - box_half, 0.0)
            dist = math.hypot(dx, dy) - radius

            if dist > 0.75:
                row_colors.append(bg_hex)
                continue

            outer_alpha = max(0.0, min(1.0, 0.5 - dist))
            if dist >= -border_w:
                base = _blend_hex(border_hex, bg_hex, outer_alpha)
            else:
                inner_blend = max(0.0, min(1.0, (-dist - border_w)))
                base = _blend_hex(fill_hex, border_hex, inner_blend)
                if outer_alpha < 1.0:
                    base = _blend_hex(base, bg_hex, outer_alpha)

            if checked and dist < -border_w * 0.5:
                d1 = _dist_to_segment(x + 0.5, y + 0.5, p1[0], p1[1], p2[0], p2[1])
                d2 = _dist_to_segment(x + 0.5, y + 0.5, p2[0], p2[1], p3[0], p3[1])
                d_check = min(d1, d2) - stroke_r
                if d_check < 0.75:
                    check_alpha = max(0.0, min(1.0, 0.5 - d_check))
                    base = _blend_hex(check_hex, base, check_alpha)

            row_colors.append(base)
        rows.append("{" + " ".join(row_colors) + "}")
    img.put(" ".join(rows))
    return img


def _render_radio_photo(size, fill_hex, border_hex, bg_hex, selected=False, dot_hex="#2563eb"):
    """绘制清晰抗锯齿单选框图标（自动随 DPI 缩放）。"""
    img = PhotoImage(width=size, height=size)
    cx = cy = size / 2.0
    outer_r = size * 0.44
    ring_w = max(1.6, size * 0.11)
    dot_r = size * 0.21

    rows = []
    for y in range(size):
        row_colors = []
        for x in range(size):
            r = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
            dist = r - outer_r
            if dist > 0.75:
                row_colors.append(bg_hex)
                continue

            outer_alpha = max(0.0, min(1.0, 0.5 - dist))
            if dist >= -ring_w:
                base = _blend_hex(border_hex, bg_hex, outer_alpha)
            else:
                inner_blend = max(0.0, min(1.0, (-dist - ring_w)))
                base = _blend_hex(fill_hex, border_hex, inner_blend)

            if selected:
                d_dot = r - dot_r
                if d_dot < 0.75:
                    dot_alpha = max(0.0, min(1.0, 0.5 - d_dot))
                    base = _blend_hex(dot_hex, base, dot_alpha)

            row_colors.append(base)
        rows.append("{" + " ".join(row_colors) + "}")
    img.put(" ".join(rows))
    return img


def build_window_icon(size=32):
    """生成与系统托盘一致的蓝色圆角闪电 Tk PhotoImage 图标，无第三方依赖。"""
    img = PhotoImage(width=size, height=size)
    top_rgb = (37, 99, 235)
    bottom_rgb = (29, 78, 216)
    bolt_upper = [(0.56, 0.16), (0.31, 0.54), (0.50, 0.54)]
    bolt_lower = [(0.44, 0.84), (0.69, 0.46), (0.50, 0.46)]

    def in_tri(px_val, py_val, tri):
        (x1, y1), (x2, y2), (x3, y3) = tri
        d1 = (px_val - x2) * (y1 - y2) - (x1 - x2) * (py_val - y2)
        d2 = (px_val - x3) * (y2 - y3) - (x2 - x3) * (py_val - y3)
        d3 = (px_val - x1) * (y3 - y1) - (x3 - x1) * (py_val - y1)
        return not (((d1 < 0) or (d2 < 0) or (d3 < 0)) and ((d1 > 0) or (d2 > 0) or (d3 > 0)))

    radius = size * 0.24
    half = size / 2.0
    box_half = half - 1.5 - radius
    for y in range(size):
        t = y / max(1, size - 1)
        bg_r = int(top_rgb[0] * (1 - t) + bottom_rgb[0] * t)
        bg_g = int(top_rgb[1] * (1 - t) + bottom_rgb[1] * t)
        bg_b = int(top_rgb[2] * (1 - t) + bottom_rgb[2] * t)
        bg_hex = f"#{bg_r:02x}{bg_g:02x}{bg_b:02x}"
        for x in range(size):
            dx = max(abs(x + 0.5 - half) - box_half, 0.0)
            dy = max(abs(y + 0.5 - half) - box_half, 0.0)
            if math.hypot(dx, dy) - radius > 0.25:
                continue
            nx = (x + 0.5) / size
            ny = (y + 0.5) / size
            color = "#ffffff" if (in_tri(nx, ny, bolt_upper) or in_tri(nx, ny, bolt_lower)) else bg_hex
            img.put(color, (x, y))
    return img


def _register_hidpi_indicators(root, style, scale):
    """注册随 DPI 缩放的复选框与单选框图片元素，解决 clam 在 4K/HiDPI 下图标过小的问题。"""
    ind_size = max(16, px(18, scale))
    gap = px(7, scale)
    images = {}

    for prefix, bg_hex in [("Card", PALETTE["surface"]), ("Loop", PALETTE["primary_light"])]:
        cb_off = _render_checkbox_photo(ind_size, "#ffffff", "#94a3b8", bg_hex, checked=False)
        cb_off_hover = _render_checkbox_photo(ind_size, "#f8fafc", PALETTE["primary"], bg_hex, checked=False)
        cb_on = _render_checkbox_photo(ind_size, PALETTE["primary"], PALETTE["primary"], bg_hex, checked=True)
        cb_on_hover = _render_checkbox_photo(ind_size, PALETTE["primary_hover"], PALETTE["primary_hover"], bg_hex, checked=True)
        cb_dis_off = _render_checkbox_photo(ind_size, "#f1f5f9", "#cbd5e1", bg_hex, checked=False)
        cb_dis_on = _render_checkbox_photo(ind_size, "#93c5fd", "#93c5fd", bg_hex, checked=True)

        rb_off = _render_radio_photo(ind_size, "#ffffff", "#94a3b8", bg_hex, selected=False)
        rb_off_hover = _render_radio_photo(ind_size, "#f8fafc", PALETTE["primary"], bg_hex, selected=False)
        rb_on = _render_radio_photo(ind_size, "#ffffff", PALETTE["primary"], bg_hex, selected=True, dot_hex=PALETTE["primary"])
        rb_dis_off = _render_radio_photo(ind_size, "#f1f5f9", "#cbd5e1", bg_hex, selected=False)
        rb_dis_on = _render_radio_photo(ind_size, "#f8fafc", "#93c5fd", bg_hex, selected=True, dot_hex="#93c5fd")

        images[prefix] = (
            cb_off, cb_off_hover, cb_on, cb_on_hover, cb_dis_off, cb_dis_on,
            rb_off, rb_off_hover, rb_on, rb_dis_off, rb_dis_on,
        )

        cb_elem = f"{prefix}.HiDpiCheck.indicator"
        rb_elem = f"{prefix}.HiDpiRadio.indicator"

        if cb_elem not in style.element_names():
            style.element_create(
                cb_elem,
                "image",
                cb_off,
                ("disabled", "selected", cb_dis_on),
                ("disabled", cb_dis_off),
                ("selected", "active", cb_on_hover),
                ("selected", cb_on),
                ("active", cb_off_hover),
                sticky="w",
                padding=(0, 0, gap, 0),
            )
        if rb_elem not in style.element_names():
            style.element_create(
                rb_elem,
                "image",
                rb_off,
                ("disabled", "selected", rb_dis_on),
                ("disabled", rb_dis_off),
                ("selected", rb_on),
                ("active", rb_off_hover),
                sticky="w",
                padding=(0, 0, gap, 0),
            )

    root._hidpi_theme_images = images

    def _cb_layout(elem_name):
        return [
            (
                "Checkbutton.padding",
                {
                    "sticky": "nswe",
                    "children": [
                        (elem_name, {"side": "left", "sticky": ""}),
                        (
                            "Checkbutton.focus",
                            {
                                "side": "left",
                                "sticky": "w",
                                "children": [("Checkbutton.label", {"sticky": "nswe"})],
                            },
                        ),
                    ],
                },
            )
        ]

    def _rb_layout(elem_name):
        return [
            (
                "Radiobutton.padding",
                {
                    "sticky": "nswe",
                    "children": [
                        (elem_name, {"side": "left", "sticky": ""}),
                        (
                            "Radiobutton.focus",
                            {
                                "side": "left",
                                "sticky": "w",
                                "children": [("Radiobutton.label", {"sticky": "nswe"})],
                            },
                        ),
                    ],
                },
            )
        ]

    style.layout("Card.TCheckbutton", _cb_layout("Card.HiDpiCheck.indicator"))
    style.layout("Loop.TCheckbutton", _cb_layout("Loop.HiDpiCheck.indicator"))
    style.layout("LoopBold.TCheckbutton", _cb_layout("Loop.HiDpiCheck.indicator"))
    style.layout("Loop.TRadiobutton", _rb_layout("Loop.HiDpiRadio.indicator"))


def configure_styles(root, scale=None):
    s = scale if scale is not None else get_dpi_scale(root)
    root.configure(bg=PALETTE["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure(".", font=(FONT_FAMILY, 9), background=PALETTE["bg"], foreground=PALETTE["text"])
    style.configure("App.TFrame", background=PALETTE["bg"])
    style.configure("Card.TFrame", background=PALETTE["surface"])
    style.configure("Subtle.TFrame", background=PALETTE["surface_alt"])
    style.configure("LoopBox.TFrame", background=PALETTE["primary_light"])
    style.configure("TPanedwindow", background=PALETTE["bg"])

    style.configure("CardTitle.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=(FONT_FAMILY, 10, "bold"))
    style.configure("CardText.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=(FONT_FAMILY, 9))
    style.configure("CardMuted.TLabel", background=PALETTE["surface"], foreground=PALETTE["text_muted"], font=(FONT_FAMILY, 8))
    style.configure("LoopTitle.TLabel", background=PALETTE["primary_light"], foreground=PALETTE["primary_hover"], font=(FONT_FAMILY, 9, "bold"))
    style.configure("LoopText.TLabel", background=PALETTE["primary_light"], foreground=PALETTE["text"], font=(FONT_FAMILY, 9))
    style.configure("LoopMuted.TLabel", background=PALETTE["primary_light"], foreground=PALETTE["text_muted"], font=(FONT_FAMILY, 8))

    _register_hidpi_indicators(root, style, s)

    style.configure("Card.TCheckbutton", background=PALETTE["surface"], foreground=PALETTE["text"], font=(FONT_FAMILY, 9), padding=(0, px(2, s)))
    style.map("Card.TCheckbutton", background=[("active", PALETTE["surface"])], foreground=[("disabled", "#94a3b8")])
    style.configure("Loop.TCheckbutton", background=PALETTE["primary_light"], foreground=PALETTE["text"], font=(FONT_FAMILY, 9), padding=(0, px(2, s)))
    style.map("Loop.TCheckbutton", background=[("active", PALETTE["primary_light"])], foreground=[("disabled", "#94a3b8")])
    style.configure("LoopBold.TCheckbutton", background=PALETTE["primary_light"], foreground=PALETTE["primary_hover"], font=(FONT_FAMILY, 9, "bold"), padding=(0, px(2, s)))
    style.map("LoopBold.TCheckbutton", background=[("active", PALETTE["primary_light"])])
    style.configure("Loop.TRadiobutton", background=PALETTE["primary_light"], foreground=PALETTE["text"], font=(FONT_FAMILY, 9), padding=(0, px(2, s)))
    style.map("Loop.TRadiobutton", background=[("active", PALETTE["primary_light"])], foreground=[("disabled", "#94a3b8")])

    style.configure(
        "Primary.TButton",
        background=PALETTE["primary"],
        foreground="#ffffff",
        borderwidth=0,
        focusthickness=0,
        padding=(px(14, s), px(7, s)),
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", "#94a3b8"), ("pressed", "#1e40af"), ("active", PALETTE["primary_hover"])],
        foreground=[("disabled", "#f8fafc")],
    )

    style.configure(
        "Danger.TButton",
        background=PALETTE["danger"],
        foreground="#ffffff",
        borderwidth=0,
        focusthickness=0,
        padding=(px(14, s), px(7, s)),
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map(
        "Danger.TButton",
        background=[("disabled", "#cbd5e1"), ("pressed", "#991b1b"), ("active", PALETTE["danger_hover"])],
        foreground=[("disabled", "#64748b")],
    )

    style.configure(
        "Secondary.TButton",
        background=PALETTE["surface"],
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border_strong"],
        lightcolor=PALETTE["surface"],
        darkcolor=PALETTE["surface"],
        borderwidth=1,
        focusthickness=0,
        padding=(px(12, s), px(6, s)),
        font=(FONT_FAMILY, 9),
    )
    style.map(
        "Secondary.TButton",
        background=[("disabled", "#f1f5f9"), ("active", "#e2e8f0")],
        foreground=[("disabled", "#94a3b8")],
    )

    style.configure(
        "Small.TButton",
        background=PALETTE["surface_alt"],
        foreground=PALETTE["text_muted"],
        bordercolor=PALETTE["border"],
        borderwidth=1,
        focusthickness=0,
        padding=(px(9, s), px(4, s)),
        font=(FONT_FAMILY, 8),
    )
    style.map(
        "Small.TButton",
        background=[("disabled", "#f1f5f9"), ("active", "#e2e8f0")],
        foreground=[("disabled", "#94a3b8"), ("active", PALETTE["text"])],
    )

    style.configure(
        "AccentOutline.TButton",
        background=PALETTE["primary_light"],
        foreground=PALETTE["primary_hover"],
        bordercolor=PALETTE["primary_border"],
        borderwidth=1,
        focusthickness=0,
        padding=(px(12, s), px(6, s)),
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map(
        "AccentOutline.TButton",
        background=[("disabled", "#f1f5f9"), ("active", "#dbeafe")],
        foreground=[("disabled", "#94a3b8")],
    )

    style.configure("TNotebook", background=PALETTE["surface"], borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure(
        "TNotebook.Tab",
        background=PALETTE["surface_alt"],
        foreground=PALETTE["text_muted"],
        padding=(px(12, s), px(6, s)),
        borderwidth=0,
        font=(FONT_FAMILY, 9),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PALETTE["primary"]), ("active", "#e2e8f0")],
        foreground=[("selected", "#ffffff"), ("active", PALETTE["text"])],
    )

    style.configure(
        "Modern.Treeview",
        background=PALETTE["surface"],
        foreground=PALETTE["text"],
        fieldbackground=PALETTE["surface"],
        rowheight=px(30, s),
        borderwidth=0,
        font=(FONT_FAMILY, 9),
    )
    style.configure(
        "Modern.Treeview.Heading",
        background=PALETTE["surface_alt"],
        foreground=PALETTE["text_muted"],
        borderwidth=0,
        padding=(px(8, s), px(6, s)),
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map("Modern.Treeview.Heading", background=[("active", "#e2e8f0")])
    style.map(
        "Modern.Treeview",
        background=[("selected", "#dbeafe")],
        foreground=[("selected", "#1e3a8a")],
    )

    style.configure(
        "Modern.Horizontal.TProgressbar",
        troughcolor="#e2e8f0",
        background=PALETTE["primary"],
        borderwidth=0,
        thickness=px(8, s),
    )

    style.configure(
        "TEntry",
        fieldbackground="#ffffff",
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border_strong"],
        padding=(px(6, s), px(4, s)),
    )
    style.configure(
        "TSpinbox",
        fieldbackground="#ffffff",
        background=PALETTE["surface_alt"],
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border_strong"],
        arrowcolor=PALETTE["text_muted"],
        arrowsize=px(16, s),
        padding=(px(6, s), px(4, s)),
    )
    style.map(
        "TSpinbox",
        background=[("active", "#e2e8f0"), ("disabled", "#f1f5f9")],
        arrowcolor=[("disabled", "#cbd5e1"), ("active", PALETTE["primary"])],
    )
    style.configure(
        "TCombobox",
        fieldbackground="#ffffff",
        background=PALETTE["surface_alt"],
        foreground=PALETTE["text"],
        bordercolor=PALETTE["border_strong"],
        arrowcolor=PALETTE["text_muted"],
        arrowsize=px(16, s),
        padding=(px(6, s), px(4, s)),
    )
    style.configure(
        "Vertical.TScrollbar",
        background=PALETTE["border_strong"],
        troughcolor=PALETTE["surface_alt"],
        bordercolor=PALETTE["surface_alt"],
        arrowcolor=PALETTE["text_muted"],
        arrowsize=px(14, s),
        width=px(14, s),
    )
    return style
