"""桌面入口。完成更新检查后才初始化窗口。"""
from src.config import APP_DIR, APP_VERSION, FROZEN


def main():
    if FROZEN:
        from src.services import lan_update
        if not lan_update.child_mode() and lan_update.check(APP_DIR, APP_VERSION[1:]):
            return
    from tkinter import Tk
    from src.ui.themes.ui_theme import enable_windows_dpi_awareness
    from src.ui.app import App
    enable_windows_dpi_awareness()
    root = Tk()
    App(root)
    if FROZEN and lan_update.child_mode():
        root.after_idle(lan_update.ready, APP_DIR, APP_VERSION[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
