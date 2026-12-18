"""添加素材弹窗的消耗统计区间。"""
from datetime import date, timedelta
from urllib.parse import urlsplit

from playwright.sync_api import expect


PAST_DAYS = {"过去7天（不含今天）": 7, "最近30天（不含今天）": 30}
RANGES = ("今天", *PAST_DAYS, "本月")


def bounds(label, today):
    if label == RANGES[0]:
        return today, today
    if label in PAST_DAYS:
        return today - timedelta(days=PAST_DAYS[label]), today - timedelta(days=1)
    if label == "本月":
        return today.replace(day=1), today
    raise ValueError(f"未知消耗范围 {label}")


def apply_range(page, picker, label, log):
    today = date.today()
    first, last = bounds(label, today)
    start = picker.get_by_placeholder("请选择开始日期")
    end = picker.get_by_placeholder("请选择结束日期")
    for field in (start, end):
        expect(field).to_have_value(today.isoformat(), timeout=15000)
    if (first, last) != (today, today):
        start.click()
        menu = page.locator(".ovui-range-picker__shortcuts:visible")
        shortcut_name = f"过去{PAST_DAYS[label]}天" if label in PAST_DAYS else label
        shortcut = menu.get_by_text(shortcut_name, exact=True)
        with page.expect_response(
            lambda res: urlsplit(res.url).path.rstrip("/").endswith("/promotion/materials/list"),
            timeout=15000,
        ) as reload:
            shortcut.click()
        response = reload.value
        if not response.ok:
            raise RuntimeError(f"{label}素材加载失败，HTTP {response.status}")
        if response.json().get("code") not in (0, "0"):
            raise RuntimeError(f"{label}素材列表未返回成功状态，停止选材")
        expect(start).to_have_value(first.isoformat())
        expect(end).to_have_value(last.isoformat())
    log(f"消耗范围 {label}，{first} 至 {last}")
