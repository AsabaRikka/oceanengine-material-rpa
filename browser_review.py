"""在创建浏览器的 Playwright 线程中等待用户关窗。"""
from playwright.sync_api import Error as PlaywrightError


def wait_for_user_close(context, log, guards=(), stop_event=None):
    if not context.pages:
        return
    log("任务窗口已保留。可点「停止」关闭任务浏览器，或手动关窗后开始下一轮。")
    pending = list(guards)
    while context.pages:
        if stop_event is not None and stop_event.is_set():
            log("已停止等待，正在关闭本批任务浏览器。")
            return
        for guard in pending.copy():
            if stop_event is not None and stop_event.is_set():
                return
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
            page.wait_for_timeout(200)
        except PlaywrightError:
            if not page.is_closed() and page in context.pages:
                raise
    log("任务浏览器已由用户关闭。")
