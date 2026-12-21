"""素材起量提交后只读核对。未确认结果的任务不能进入批量重试。"""
import re
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from playwright.sync_api import Error as PlaywrightError

from boost_flow import PendingSubmission, verify_account


@dataclass(frozen=True)
class TaskKey:
    account: str
    project: str
    name: str
    count: int
    started: float


def capture_task(flow, account, selected):
    verify_account(flow.page.url, account)
    name = flow.form.locator(".oc-row").filter(
        has=flow.page.get_by_text("任务名称", exact=True)).locator("textarea:visible").input_value().strip()
    match = re.search(r"项目ID\s*[:：]\s*(\d+)", flow.form.inner_text())
    if not match or not name:
        raise RuntimeError("未能确定项目 ID 或任务名称，未提交")
    return TaskKey(str(account), match[1], name, len(selected), time.time())


def match_task(key, rows, amounts):
    found = []
    for row in rows:
        title = row.get("任务名称", "")
        if title.split("\n")[0].strip() != key.name:
            continue
        task_id = re.search(r"ID\s*[:：]\s*(\d+)", title)
        count = re.search(r"共\s*(\d+)\s*个素材", row.get("调控素材", ""))
        price = row.get("调控预算", "").replace(",", "").strip(" 元")
        try:
            created = datetime.strptime(row.get("创建时间", ""), "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            created = 0
        if (not task_id or not count or int(count[1]) != key.count
                or not re.fullmatch(r"\d+(?:\.\d+)?", price)
                or Decimal(price) not in {Decimal(a) for a in amounts}
                or not key.started - 10 <= created <= time.time() + 10
                or "失败" in row.get("任务状态", "")):
            raise PendingSubmission("后台有同名记录，参数或时间不符，请人工核对")
        found.append(task_id[1])
    if len(found) > 1:
        raise PendingSubmission("后台有多个同名任务，请人工核对")
    return found[0] if found else None


def read_history(page, key):
    verify_account(page.url, key.account)
    drawer = page.locator(".ovui-drawer:visible").filter(
        has_text=re.compile(rf"项目ID\s*[:：]\s*{key.project}(?!\d)"))
    drawer.locator("thead th").filter(has_text="任务名称").first.wait_for(timeout=12000)
    rows = drawer.locator("tbody tr:visible")
    rows.first.wait_for(timeout=12000)
    headers = drawer.locator("thead tr:visible").first.locator("th").all_inner_texts()
    headers = [s.strip() for s in headers]
    if not {"任务名称", "调控素材", "调控预算", "任务状态", "创建时间"} <= set(headers):
        raise PendingSubmission("调控任务列发生变化，请人工核对")
    data = rows.evaluate_all("rows=>rows.map(r=>Array.from(r.cells,c=>c.innerText.trim()))")
    records = [dict(zip(headers, cells)) for cells in data if len(cells) == len(headers)]
    total = re.search(r"共\s*(\d+)\s*项", drawer.inner_text())
    complete = bool(total and int(total[1]) == len(records) and records
                    and all(re.search(r"ID\s*[:：]\s*\d+", row["任务名称"]) for row in records))
    return records, complete


def lookup(page, key, amounts):
    """保留原表单，在独立只读标签打开同账户同项目的「查看数据」。"""
    tab = page.context.new_page()
    try:
        tab.set_default_timeout(10000)
        tab.goto(f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={key.account}",
                 wait_until="domcontentloaded", timeout=30000)
        project = tab.locator("tr").filter(has=tab.locator(f'a[href*="/update/{key.project}?"]'))
        project.get_by_role("button", name="素材起量", exact=True).hover(timeout=15000)
        verify_account(tab.url, key.account)
        tab.get_by_text("查看数据", exact=True).click()
        rows, complete = read_history(tab, key)
        return match_task(key, rows, amounts), complete
    finally:
        if not tab.is_closed():
            tab.close()


class SubmissionReview:
    """等待手动关窗期间，在原表单消失后只读核对，绝不点击提交。"""

    def __init__(self, runner, flow, key):
        self.runner = runner
        self.page = flow.page
        self.key = key
        self.seq = runner.active_seq
        self.guard = flow.controls.budget_guard
        self.original = self.guard.amount
        self.attempts = 0
        self.next_check = 0

    def poll(self):
        if self.page.is_closed() or self.runner.stop_event.is_set():
            return None
        if not self.attempts:
            changed = self.guard.poll()
            if changed is not None:
                return changed
        if time.monotonic() < self.next_check:
            return False
        self.attempts += 1
        try:
            task_id, _ = lookup(self.page, self.key, [self.original, self.guard.amount])
        except (PlaywrightError, RuntimeError) as exc:
            task_id = None
            reason = str(exc).split("\n", 1)[0][:100]
            self.runner.log(f"{self.key.account}：回查未确认，{reason}")
        if task_id:
            self.runner.emit("status", {
                "account_id": self.key.account, "seq": self.seq, "total": self.runner.total_accounts,
                "status": "已完成", "step": "回查确认已创建", "note": f"后台任务 {task_id}",
            })
            self.runner.log(f"{self.key.account}：回查确认任务 {task_id} 已创建，请勿重复提交。")
            self.runner.close_completed(self.key.account, self.page)
            return None
        if self.attempts >= 2:
            self.runner.log(f"{self.key.account}：未查到匹配记录，保留原状态，未重新提交。")
            return None
        self.next_check = time.monotonic() + 4
        return False


class ClickedOnly(PendingSubmission):
    """已点击确定，但用户未要求后台核验。"""


def confirm_submission(runner, flow, key, selected, hours, boost, *, verify_history=True):
    """只有本次点击明确收到预算拒绝，且后台完整列表无同名记录，才可补交一次。"""
    guard = flow.controls.budget_guard
    amounts = [guard.amount]
    try:
        for attempt in range(2):
            outcome = runner.wait_for_submit_result(guard, reconcile=True)
            if outcome == "success":
                return "页面确认创建成功"
            lowered = outcome == "lowered"
            if not verify_history and (attempt or not lowered):
                if outcome == "rejected" or lowered:
                    raise PendingSubmission("平台提示创建失败，未核对后台，请查看页面")
                if outcome == "lookup" and not flow.form.is_visible():
                    return "已点击确定，流程完成"
                raise ClickedOnly("已点击确定，表单未关闭，请检查页面")
            if lowered:
                amounts.append(guard.amount)
            runner.log("正在核对同一项目的素材起量任务记录。")
            task_id, complete = lookup(flow.page, key, amounts)
            if task_id:
                return f"后台已核实任务 {task_id}"
            if attempt or not lowered or not complete:
                break
            runner.check_stop()
            current = capture_task(flow, key.account, selected)
            if (current.name, current.project) != (key.name, key.project):
                raise PendingSubmission("表单或项目已切换，未补交")
            if Decimal(guard.amount) >= Decimal(amounts[0]):
                raise PendingSubmission("预算未下调，未补交")
            runner.log(f"{key.account}：后台无同名任务，准备按 {guard.amount} 元补交一次。")
            flow.finish(key.account, selected, guard.amount, hours, boost, True)
            runner.log(f"{key.account}：已再次点击确定，预算 {guard.amount} 元，等待平台结果。")
    except PendingSubmission:
        raise
    except (PlaywrightError, RuntimeError, ArithmeticError, AssertionError) as exc:
        reason = str(exc).partition("\n")[0][:110] or "未确认提交结果"
        raise PendingSubmission(f"请核对后台记录：{reason}") from exc
    raise PendingSubmission("提交结果待核实，未加入自动重试，请查看调控记录")
