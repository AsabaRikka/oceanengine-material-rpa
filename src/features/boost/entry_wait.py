"""在目标项目的操作栏内等待起量入口。"""
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeout


class EntryWaitError(AssertionError):
    pass


def wait_for_entry(extra, entry, check_stop, timeout_ms):
    deadline = time.monotonic() + timeout_ms / 1000
    inactive_since = None
    while True:
        check_stop()
        active = extra.evaluate_all(
            "rows => rows.length === 1 && rows[0].classList.contains('custom-active-extra-row')"
        )
        now = time.monotonic()
        remaining = deadline - now
        if not active:
            inactive_since = inactive_since or now
            if now - inactive_since >= 0.35 or remaining <= 0:
                raise EntryWaitError("项目操作栏已收起或项目行已变更")
            extra.page.wait_for_timeout(100)
            continue
        inactive_since = None
        if remaining <= 0:
            buttons = extra.get_by_role("button", name="素材起量", exact=True, include_hidden=True)
            count = buttons.count()
            if not count:
                raise EntryWaitError("操作栏仍展开，未找到素材起量按钮")
            if count == 1 and not buttons.is_visible():
                raise EntryWaitError("操作栏仍展开，素材起量按钮隐藏")
            raise EntryWaitError(f"操作栏内有 {count} 个同名按钮，未能定位唯一可见入口")
        try:
            entry.wait_for(state="visible", timeout=max(1, min(250, remaining * 1000)))
            return
        except PlaywrightTimeout:
            # 每段等待后重新检查停止信号与操作栏，避免反复悬停打断加载。
            continue
