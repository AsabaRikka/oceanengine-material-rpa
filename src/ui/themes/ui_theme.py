from tkinter import ttk
from src.ui.themes.dpi import enable_windows_dpi_awareness, get_dpi_scale, px
from src.ui.themes.icons import _register_hidpi_indicators, build_window_icon
from src.ui.themes.palette import FONT_FAMILY, MONO_FONT, PALETTE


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
