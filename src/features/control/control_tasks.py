"""仅处理账户首个项目的素材起量调控任务。"""
import re
import time
from collections import Counter

from playwright.sync_api import expect

from src.models.task import PendingSubmission, verify_account


MODES = ("仅已完成", "仅调控中", "全部可删除")
STATUS = {"仅已完成": "已完成", "仅调控中": "调控中"}
IDENT = re.compile(r"ID\s*[:：]\s*(\d+)")
TOTAL = re.compile(r"共\s*([\d,]+)\s*条记录")
SELECTED = re.compile(r"已选\s*([\d,]+)\s*个")


def number(pattern, text, default=None):
    match = pattern.search(text)
    return int(match[1].replace(",", "")) if match else default


def targets(records, mode):
    if mode not in MODES:
        raise ValueError("请选择调控任务状态")
    return {key for key, (state, disabled, _) in records.items()
            if not disabled and (mode == "全部可删除" or state == STATUS[mode])}


class ControlTasks:
    def __init__(self, page, account, check_stop, log):
        self.page, self.account = page, account
        self.check_stop, self.log = check_stop, log

    def open_first(self):
        self.check_stop()
        verify_account(self.page.url, self.account)
        row = self.page.locator("table.ovui-table:visible").filter(
            has=self.page.locator(".oc-promotion-product-adinfo-name")
        ).first.locator("tbody tr.ovui-tr:visible:not(.ovui-t-summary)").first
        row.wait_for(timeout=12000)
        cell = row.locator("td").nth(2)
        ids = IDENT.findall(cell.inner_text())
        if len(ids) != 1:
            raise RuntimeError("无法确认首个项目 ID")
        self.project = ids[0]
        cell.locator(".oc-promotion-product-adinfo-name").click(timeout=6000)
        self.drawer = self.page.locator(".ovui-drawer:visible").filter(
            has_text=re.compile(rf"项目ID\s*[:：]\s*{self.project}(?!\d)"))
        self.drawer.get_by_text("调控", exact=True).click()
        self.drawer.locator("thead th").filter(has_text="任务名称").first.wait_for(timeout=12000)
        self.log(f"{self.account}：已打开首个项目 {self.project} 的调控列表")

    def guard(self):
        self.check_stop()
        verify_account(self.page.url, self.account)
        if self.drawer.count() != 1:
            raise RuntimeError("项目调控面板发生变化")

    def read(self):
        self.guard()
        headers = [x.strip() for x in self.drawer.locator("thead tr:visible").first.locator("th").all_inner_texts()]
        if headers[1:4] != ["任务名称", "操作", "任务状态"] or "调控预算" not in headers:
            raise RuntimeError("调控任务表头不匹配")
        rows = self.drawer.locator("tbody tr:visible").evaluate_all("""rs=>rs.map(r=>{
            const box=r.cells[0]?.querySelector('input[type=checkbox]');
            return [r.cells[1]?.innerText||'',r.cells[3]?.innerText||'',
                    box ? box.disabled : null,box?.checked||false];
        })""")
        result = {}
        for title, state, disabled, checked in rows:
            ids = IDENT.findall(title)
            if not ids and disabled is None:
                continue
            if len(ids) != 1 or ids[0] in result or disabled is None or not state.strip():
                raise RuntimeError("任务 ID、状态或选择框异常，停止删除")
            result[ids[0]] = (state.strip().splitlines()[0].strip(), disabled, checked)
        return result

    def wait_rows(self, previous=()):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            self.guard()
            text = self.drawer.inner_text()
            total = number(TOTAL, text)
            if total is not None:
                rows = self.read()
                if rows and not set(previous).intersection(rows):
                    return total, rows
                if total == 0 and not rows and not previous:
                    return 0, {}
            elif not previous and re.search("暂无数据|暂无任务|暂无调控|暂无记录", text):
                if not self.read():
                    return 0, {}
            self.page.wait_for_timeout(200)
        raise RuntimeError("调控任务列表未加载或翻页未成功")

    def pages(self):
        self.guard()
        active = self.drawer.locator(".ovui-pagination .ovui-page-turner__item--active:visible")
        if active.count() and active.inner_text().strip() != "1":
            previous = self.read()
            self.drawer.locator("li.ovui-page-turner__item").filter(has_text=re.compile("^1$")).click()
            total, rows = self.wait_rows(previous)
        else:
            total, rows = self.wait_rows()
        seen = set()
        while rows:
            if seen.intersection(rows) or len(seen) + len(rows) > total:
                raise RuntimeError("调控任务分页重复或总数变化")
            seen.update(rows)
            yield rows
            if len(seen) == total:
                break
            self.guard()
            nxt = self.drawer.locator("li.ovui-page-turner__item").filter(
                has=self.page.locator(".ovui-page-turner__next-icon"))
            if nxt.count() != 1 or "disabled" in (nxt.get_attribute("class") or ""):
                raise RuntimeError("列表尚未读完，找不到下一页")
            nxt.click()
            count, rows = self.wait_rows(rows)
            if count != total:
                raise RuntimeError("翻页期间任务数量有变化")

    def scan(self):
        result = {}
        for rows in self.pages():
            result.update(rows)
        return result

    def select_batch(self, mode, before, pending):
        for rows in self.pages():
            batch = pending.intersection(rows)
            if not batch:
                continue
            if (number(SELECTED, self.drawer.inner_text(), 0) or any(v[2] for v in rows.values())
                    or not batch <= targets(rows, mode)
                    or any(rows[k][:2] != before[k][:2] for k in batch)):
                raise RuntimeError("存在预选或任务状态发生变化，停止删除")
            for key in sorted(batch):
                self.guard()
                row = self.drawer.locator("tbody tr:visible").filter(
                    has_text=re.compile(rf"ID\s*[:：]\s*{key}(?!\d)"))
                box = row.locator("td:first-child input[type=checkbox]")
                if box.is_checked() or box.is_disabled():
                    raise RuntimeError("任务勾选状态已变化")
                row.locator("td:first-child label.ovui-checkbox").click(timeout=4000)
                expect(box).to_be_checked()
            self.validate(before, batch)
            return batch
        raise RuntimeError("未找到预定任务，停止删除")

    def validate(self, before, batch):
        rows = self.read()
        checked = {k for k, v in rows.items() if v[2]}
        if checked != batch or any(rows[k][:2] != before[k][:2] for k in batch):
            raise RuntimeError("任务状态或勾选名单有变化，未删除")
        if number(SELECTED, self.drawer.inner_text(), 0) != len(batch):
            raise RuntimeError("已选数量不匹配，未删除")

    def delete_batch(self, before, batch):
        self.guard()
        self.drawer.get_by_role("button", name="删除", exact=True).click(timeout=4000)
        modal = self.page.locator(".ovui-modal:visible").filter(has_text="确定要删除吗")
        modal.wait_for(timeout=6000)
        count = number(re.compile(r"所选的\s*(\d+)\s*个素材起量任务"), modal.inner_text())
        if count != len(batch):
            raise RuntimeError("确认框类型或数量不匹配，未点击确定")
        self.validate(before, batch)
        self.guard()
        try:
            modal.get_by_role("button", name="确定", exact=True).click(timeout=4000)
            modal.wait_for(state="hidden", timeout=8000)
            remaining = set(before) - batch
            until = time.monotonic() + 12
            while time.monotonic() < until:
                self.guard()
                text = self.drawer.inner_text()
                if number(TOTAL, text) == len(remaining) or (
                        not remaining and re.search("暂无数据|暂无任务|暂无调控|暂无记录", text)):
                    after = self.scan()
                    if set(after) == remaining:
                        return after
                    break
                self.page.wait_for_timeout(300)
        except Exception as exc:
            raise PendingSubmission(f"删除结果待核实，勿重复操作。{exc}") from exc
        raise PendingSubmission("删除后列表未核实，勿重复操作")

    def execute(self, mode, confirmed=False):
        self.guard()
        before = self.scan()
        expected = targets(before, mode)
        counts = Counter(before[key][0] for key in expected)
        self.log(f"{self.account}：扫描 {len(before)} 条，匹配 {len(expected)} 条，状态 {dict(counts)}")
        if not confirmed or not expected:
            return len(expected)
        if any(v[2] for v in before.values()):
            raise RuntimeError("检测到已有选择，未操作")
        pending = expected.copy()
        original = before
        while pending:
            try:
                batch = self.select_batch(mode, original, pending)
                before = self.delete_batch(before, batch)
                pending.difference_update(batch)
                self.log(f"{self.account}：已核实删除 {len(expected)-len(pending)}/{len(expected)} 条")
            except PendingSubmission:
                raise
            except Exception as exc:
                if pending != expected:
                    raise PendingSubmission(f"已删除 {len(expected)-len(pending)} 条，后续中断：{exc}") from exc
                raise
        return len(expected)


def run_controls(runner, accounts, chrome, mode, confirmed, worker=False):
    """调控任务使用独立确认，不读取删除项目或素材的开关。"""
    summary = dict(success=0, fail=0, skip=0, stopped=0, pending=0,
                   failed_accounts=[], skipped_accounts=[])
    runner.auto_close = runner.close_boost_pages = True
    runner.total_accounts = runner.total_accounts or len(accounts)
    try:
        runner.open_browser(chrome)
        for index, account in enumerate(accounts, 1):
            runner.active_seq = getattr(runner, "sequence_offset", 0) + index
            try:
                runner.check_stop()
                with runner.timed_step(account, "打开首个项目的调控列表"):
                    page = runner.page
                    page.goto(f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={account}",
                              wait_until="domcontentloaded", timeout=60000)
                    runner.open_and_wait_for_interactive_manage_page(account)
                    tasks = ControlTasks(page, account, runner.check_stop, runner.log)
                    tasks.open_first()
                runner.status(account, "执行中", f"{'删除' if confirmed else '预览'}调控任务 · {mode}")
                count = tasks.execute(mode, confirmed)
                if not count:
                    summary["skip"] += 1
                    summary["skipped_accounts"].append(account)
                    runner.status(account, "已跳过", "无匹配的可删除调控任务", note=mode)
                else:
                    note = f"首个项目 {tasks.project}，{mode}，{count} 条"
                    step = "调控任务已删除并核实" if confirmed else "仅预览，未删除"
                    runner.status(account, "已完成" if confirmed else "测试完成", step, note=note)
                    runner.log(f"{account}：{step}，{note}")
                    summary["success"] += 1
            except PendingSubmission as exc:
                summary["pending"] += 1
                runner.status(account, "待核实", "请检查调控列表", note=str(exc))
                runner.log(f"{account}：{exc}")
            except Exception as exc:
                if runner.stop_event.is_set():
                    summary["stopped"] += 1
                    runner.status(account, "已停止", "停止执行")
                    break
                summary["fail"] += 1
                summary["failed_accounts"].append(account)
                runner.status(account, "失败", "处理调控任务失败", note=str(exc))
                runner.log(f"{account}：处理调控任务失败，{exc}")
            finally:
                runner.close_completed(account, runner.page, index < len(accounts) and not runner.stop_event.is_set())
    except Exception as exc:
        if worker:
            raise
        runner.log(f"启动调控任务处理失败，{exc}")
        for account in accounts:
            runner.status(account, "失败", "启动失败", note=str(exc))
        summary.update(fail=len(accounts), failed_accounts=accounts)
    finally:
        if not worker:
            runner.cleanup_browser()
            runner.emit("summary", summary)
            runner.emit("finished", None)
    return summary
