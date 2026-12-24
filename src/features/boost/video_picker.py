import re
import time
from collections import defaultdict
from playwright.sync_api import expect
from src.features.boost.boost_flow import LIMIT, confirm_in


TOTAL = re.compile(r"共\s*([\d,]+)\s*条记录")
ACTIVE = '.ovui-page-turner__item--active:visible, [aria-current="page"]:visible'
ROW_IDS = r"rows=>rows.map(r=>r.cells[1]?.innerText.match(/素材ID\s*[:：]\s*(\d+)/)?.[1])"


class VideoPageError(RuntimeError):
    """分页未稳定，尚未进入任务提交阶段。"""


def batches(pages):
    seen = set()
    group = defaultdict(set)
    count = 0
    for number, items in enumerate(pages, 1):
        for key, enabled in items.items():
            if key in seen:
                raise RuntimeError("视频分页重复，未提交该项目")
            seen.add(key)
            if enabled:
                group[number].add(key)
                count += 1
                if count == LIMIT:
                    yield dict(group)
                    group.clear()
                    count = 0
    if count:
        yield dict(group)


def turn(pager, number):
    active = pager.locator(ACTIVE)
    if [s.strip() for s in active.all_inner_texts()] == [str(number)]:
        return
    button = pager.locator("li.ovui-page-turner__item").filter(has_text=re.compile(rf"^{number}$"))
    if button.count() == 1:
        button.click()
    else:
        jump = pager.locator("input:visible").last
        jump.fill(str(number))
        jump.press("Enter")
    expect(active).to_have_text(str(number), timeout=15000)


class VideoPicker:
    ranked = False

    def __init__(self, flow):
        self.flow = flow
        self.pager = flow.picker.locator(".ovui-pagination:visible")
        self.total = flow.prepare(ranked=self.ranked)

    def read(self, number, seen=()):
        flow = self.flow
        flow.check_stop()
        previous = []
        if self.total > LIMIT:
            active = self.pager.locator(ACTIVE)
            marker = [s.strip() for s in active.all_inner_texts()]
            if marker and marker != [str(number)]:
                previous = flow.rows.evaluate_all(ROW_IDS)
            try:
                turn(self.pager, number)
            except AssertionError as exc:
                raise VideoPageError(f"视频第 {number} 页页码未就绪") from exc
        target = min(LIMIT, self.total - (number - 1) * LIMIT)
        try:
            expect(flow.rows).to_have_count(target, timeout=15000)
        except AssertionError as exc:
            raise VideoPageError(f"视频第 {number} 页预期 {target} 行，实际 {flow.rows.count()} 行") from exc
        until = time.monotonic() + 15
        last = None
        while time.monotonic() < until:
            flow.check_stop()
            flow.page.wait_for_timeout(120)
            if self.total > LIMIT and [s.strip() for s in active.all_inner_texts()] != [str(number)]:
                last = None
                continue
            raw = flow.rows.evaluate_all(r"""rows=>rows.map(r=>{
                const box=r.cells[0]?.querySelector('input[type=checkbox]');
                const id=r.cells[1]?.innerText.match(/素材ID\s*[:：]\s*(\d+)/)?.[1];
                return [id, !!box && !box.disabled && !box.closest('.ovui-checkbox--disabled,[aria-disabled=true]')];
            })""")
            items = dict(raw)
            if (raw == last and len(raw) == len(items) == target and None not in items
                    and items.keys() != set(previous)
                    and not set(seen).intersection(items)):
                return items
            last = raw
        if last is None:
            raise VideoPageError(f"视频第 {number} 页读取超时")
        raise VideoPageError(
            f"视频第 {number} 页未稳定，预期 {target} 行，实际 {len(last)} 行，"
            f"缺失 ID {sum(k is None for k, _ in last)}，页内重复 {len(last)-len(items)}，"
            f"跨页重复 {len(set(seen).intersection(items))}，仍为上页 {items.keys()==set(previous)}")

    def snapshot(self):
        pages, seen = [], set()
        size = (self.total + LIMIT - 1) // LIMIT
        for n in range(1, size + 1):
            rows = self.read(n, seen)
            pages.append(rows)
            seen.update(rows)
            self.flow.log(f"扫描视频第 {n}/{size} 页，已读取 {len(seen)} 条")
        return pages

    def locate(self, group, pages):
        wanted = set().union(*group.values())
        if any(not keys.issubset(pages[n-1]) for n, keys in group.items()):
            raise RuntimeError("重定位目标不在原批次分页内，未提交")
        self.flow.log("视频列表发生变化，按本批原始素材 ID 重新定位")
        current = self.snapshot()
        moved = {}
        for n, rows in enumerate(current, 1):
            keys = {k for k in wanted.intersection(rows) if rows[k]}
            if keys:
                moved[n] = keys
        missing = len(wanted) - sum(map(len, moved.values()))
        if missing:
            raise RuntimeError(f"本批有 {missing} 条视频已消失或禁选，未提交")
        return moved, current

    def add(self, group, pages):
        count = len(set().union(*group.values()))
        if count != sum(map(len, group.values())) or not 0 < count <= LIMIT:
            raise RuntimeError("本批视频 ID 重复或数量异常")
        if not self.ranked and self.total != sum(map(len, pages)):
            group, pages = self.locate(group, pages)
        flow = self.flow
        selected = set()
        pending = dict(group)
        relocated = False
        # 正常只走一遍。若分页改变，只重新定位尚未选中的 ID。
        while pending:
            n = next(iter(pending))
            wanted = pending[n]
            items = self.read(n)
            changed = list(items) != list(pages[n-1]) if self.ranked else items.keys() != pages[n-1].keys()
            if changed or not all(items.get(k) for k in wanted):
                if relocated:
                    raise RuntimeError("视频分页再次变化，未提交本批")
                pending, pages = self.locate(pending, pages)
                relocated = True
                continue
            del pending[n]
            ready = {key for key, enabled in items.items() if enabled}
            if not wanted <= ready or selected.intersection(wanted):
                raise RuntimeError("本批素材已禁选或重复，停止当前项目")
            # 表头按页面顺序补到上限。只有截断后恰好是原定 ID 才能使用。
            prefix = [key for key, enabled in items.items() if enabled][:LIMIT - len(selected)]
            bulk = set(prefix) == wanted
            invert = not self.ranked and not bulk and not selected and len(ready - wanted) < len(wanted)
            if bulk or invert:
                flow.table.locator("thead th").first.filter(
                    has=flow.page.locator('input[type="checkbox"]')).click()
                if invert and flow.selected(ready) != ready:
                    raise RuntimeError("本页全选结果发生变化，未提交")
                toggle = ready - wanted if invert else set()
                flow.log(f"视频第 {n} 页使用表头全选，预计新增 {len(wanted)} 条，取消 {len(toggle)} 条")
            else:
                toggle = wanted
            for index, key in enumerate(items):
                if key in toggle:
                    flow.check_stop()
                    row = flow.rows.nth(index)
                    expect(row).to_contain_text(key)
                    row.locator("td").first.click()
            selected.update(wanted)
            if flow.selected(selected) != selected:
                raise RuntimeError("全量起量勾选名单与本批 ID 不符，未提交")
            flow.log(f"视频第 {n} 页勾选完成，本批已选 {len(selected)} 条")
        flow.check_stop()
        confirm_in(flow.picker).click()
        expect(flow.picker).to_have_count(0)
        flow.verify_added(selected)
        return selected
