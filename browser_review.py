"""在创建浏览器的 Playwright 线程中等待用户关窗。"""
from playwright.sync_api import Error as PlaywrightError


def wait_for_user_close(context, log, guards=()):
    if not context.pages:
        return
    log("任务窗口已保留，请自行关闭浏览器。全部任务窗口关闭后可启动下一轮。")
    pending = list(guards)
    while context.pages:
        for guard in pending.copy():
            try:
                if guard.poll() is None:
                    pending.remove(guard)
            except (PlaywrightError, RuntimeError, ArithmeticError) as exc:
                pending.remove(guard)
                if context.pages:
                    reason = "原表单已不可访问" if isinstance(exc, PlaywrightError) else str(exc)
                    log(f"预算检查已停止：{reason}")
        if not context.pages:
            break
        page = context.pages[0]
        try:
            # 让同步 Playwright 处理页面关闭、新建标签和连接断开事件。
            page.wait_for_timeout(350)
        except PlaywrightError:
            if not page.is_closed() and page in context.pages:
                raise
    log("任务浏览器已由用户关闭。")
