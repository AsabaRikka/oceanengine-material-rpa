"""在创建浏览器的 Playwright 线程中等待用户关窗。"""
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError


@contextmanager
def account_tabs(page, account, log):
    """只回收本户执行期间产生的弹窗及同户新开的投放管理页。"""
    context = page.context
    existing = set(context.pages)
    popups = set()

    def remember(tab):
        popups.add(tab)

    page.on("popup", remember)
    try:
        yield
    finally:
        page.remove_listener("popup", remember)
        closed = 0
        for tab in context.pages:
            if tab in existing or tab.is_closed():
                continue
            try:
                url = urlsplit(tab.url)
                same_account = (url.hostname == "ad.oceanengine.com"
                                and url.path.rstrip("/") == "/ad/web/std/manage"
                                and parse_qs(url.query).get("aadvid") == [str(account)])
                if tab in popups or same_account:
                    tab.close()
                    closed += 1
            except (PlaywrightError, ValueError) as exc:
                log(f"{account}：关闭关联页失败，{str(exc).splitlines()[0]}")
        if closed:
            log(f"{account}：已关闭 {closed} 个关联页")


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
