"""巨量引擎素材起量。内层确定只添加素材，外层确定才提交。"""
import re
import time
from contextlib import contextmanager
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError, expect

from boost_dates import apply_range
from boost_form import BoostForm

LIMIT = 100
DEFAULT_BUDGET = "999999"
DEFAULT_HOURS = "24"
TITLE = "新建素材起量调控任务"


class PendingSubmission(RuntimeError):
    """点击后没有可靠结论，禁止进入批量重试。"""


class PageSizeError(RuntimeError):
    """未选材前的分页初始化失败，允许重新打开一次空表单。"""


def validate_values(budget, hours):
    for name, value in (("起量预算", budget), ("调控时长", hours)):
        if not re.fullmatch(r"\d+(?:\.\d+)?", value) or Decimal(value) <= 0:
            raise ValueError(f"{name}须为正数")
    if not Decimal("0.5") <= Decimal(hours) <= 24:
        raise ValueError("调控时长须在 0.5 至 24 小时之间")


def verify_account(url, account):
    loc = urlsplit(url)
    if loc.hostname != "ad.oceanengine.com" or parse_qs(loc.query).get("aadvid") != [str(account)]:
        raise RuntimeError("当前页面与目标账户不一致")


def parse_rows(rows, previous_cost=None):
    result = {}
    for name, amount in rows:
        match = re.search(r"素材ID\s*[:：]\s*(\d+)", name)
        if not match or match[1] in result:
            raise RuntimeError("素材 ID 缺失或重复")
        value = amount.strip().replace(",", "")
        if not re.fullmatch(r"\d+(?:\.\d+)?", value):
            raise RuntimeError(f"无法识别素材消耗：{amount}")
        cost = Decimal(value)
        if previous_cost is not None and cost > previous_cost:
            raise RuntimeError("消耗未按降序排列，请检查排序或实时数据变化")
        result[match[1]] = previous_cost = cost
    if not result:
        raise RuntimeError("没有可读取的视频素材")
    return result


def ids_in(panel):
    labels = panel.get_by_text(re.compile(r"^ID\s*[:：]\s*\d+$")).all_inner_texts()
    ids = {re.search(r"\d+", label)[0] for label in labels}
    if len(ids) != len(labels):
        raise RuntimeError("已添加的素材 ID 重复")
    return ids


def confirm_in(drawer):
    return drawer.locator(".oc-drawer-footer").get_by_role("button", name="确定", exact=True)


class BoostFlow:
    def __init__(self, page, check_stop, log, spend_range="今天"):
        self.spend_range = spend_range
        self.page, self.check_stop, self.log = page, check_stop, log
        self.form = self.drawer(TITLE)
        self.picker = self.drawer("添加素材")
        self.right = self.picker.locator(".table-cascader-right")
        self.table = self.picker.locator(".table-container-main")
        self.cost = self.table.locator("th").filter(has=page.get_by_text("消耗(元)", exact=True))
        self.rows = self.table.locator("tbody tr:visible")

    @contextmanager
    def handle_guides(self):
        # 指引可能在页面加载后或选材途中出现。仅处理这个产品介绍层。
        guide = self.page.locator(
            '.copilot-layout aside.advisor-launch-guide[aria-label="Advisor 上线指引"]:visible'
        ).first

        def dismiss():
            self.check_stop()
            close = guide.get_by_role("button", name=re.compile(
                r"^(关闭|关闭指引|跳过|我知道了|知道了|Close)$"))
            if close.count() == 1 and close.is_visible() and close.is_enabled():
                close.click(timeout=1500)
                self.log("已关闭 Advisor 上线指引。")
            else:
                # 没有明确关闭按钮时，只在本页隐藏这块介绍，不触发体验或提交按钮。
                guide.evaluate("el => el.style.setProperty('display', 'none', 'important')")
                self.log("已临时隐藏本页 Advisor 上线指引。")
            self.check_stop()

        self.page.add_locator_handler(guide, dismiss)
        try:
            yield
        finally:
            if not self.page.is_closed():
                self.page.remove_locator_handler(guide)

    def drawer(self, title):
        return self.page.locator(".ovui-drawer:visible").filter(
            has=self.page.locator(".ovui-drawer__header").get_by_text(title, exact=True))

    def prepare(self, *, ranked=True):
        self.check_stop()
        expect(self.form.get_by_text("已添加：0/100", exact=True)).to_be_visible()
        self.form.get_by_role("button", name="添加项目已选素材").click()
        pick = self.picker
        expect(pick.locator(".ovui-tabs__tab--active").get_by_text("视频", exact=True)).to_be_visible()
        expect(self.right.get_by_text("已选(0/100)", exact=True)).to_be_visible()
        total = pick.get_by_text(re.compile(r"^共\s*[\d,]+\s*条记录$"))
        expect(total).to_be_visible(timeout=15000)
        if ranked:
            apply_range(self.page, pick, self.spend_range, self.log)
        expect(total).to_be_visible(timeout=15000)
        count = int(re.search(r"[\d,]+", total.inner_text())[0].replace(",", ""))
        if not count:
            if not ranked:
                return 0
            raise RuntimeError("没有视频素材")
        self.prepare_page_size(count)
        if not ranked:
            return count
        if self.cost.locator(".ovui-th__sorter-up--active").count():
            raise RuntimeError("页面已有消耗升序，请重置排序后再试")
        if not self.cost.locator(".ovui-th__sorter-down--active").count():
            self.cost.get_by_text("消耗(元)", exact=True).click()
        expect(self.cost.locator(".ovui-th__sorter-down--active")).to_be_visible(timeout=15000)
        return count

    def prepare_page_size(self, count):
        # 切换页容量时分页器会短暂卸载。不要把跳页输入框当作容量选择器。
        size = self.picker.locator(".ovui-pagination:visible input:visible").first
        target = min(count, LIMIT)
        try:
            if count > LIMIT or self.rows.count() != target:
                expect(size).to_have_value(re.compile(r"^\d+\s*条/页$"), timeout=10000)
                if size.input_value().strip() != "100条/页":
                    self.check_stop()
                    size.click()
                    self.page.get_by_text("100条/页", exact=True).filter(visible=True).click()
            until = time.monotonic() + 18
            while time.monotonic() < until:
                self.check_stop()
                if self.rows.count() == target:
                    if count <= LIMIT or size.evaluate_all("xs=>xs[0]?.value") == "100条/页":
                        return
                self.page.wait_for_timeout(200)
        except (AssertionError, PlaywrightError) as exc:
            raise PageSizeError("切换视频分页失败，尚未选材") from exc
        raise PageSizeError(f"视频分页未就绪，预期 {target} 行，实际 {self.rows.count()} 行")

    def read_page(self, number, count, seen, previous):
        target = min(LIMIT, count - LIMIT * (number - 1))
        marker = self.picker.locator(
            '.ovui-page-turner__item--active:visible, .ovui-pagination [aria-current="page"]:visible'
        )

        def page_matches():
            return {text.strip() for text in marker.all_inner_texts()} == {str(number)}

        if count > LIMIT:
            deadline = time.monotonic() + 20
            while True:
                self.check_stop()
                if page_matches():
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"等待素材第 {number} 页超时，未确认当前页码，已停止选材")
                self.page.wait_for_timeout(250)
        expect(self.rows).to_have_count(target, timeout=15000)
        deadline = time.monotonic() + 15
        last = None
        while time.monotonic() < deadline:
            self.check_stop()
            self.page.wait_for_timeout(350)
            if count > LIMIT and not page_matches():
                last = None
                continue
            headers = [h.strip() for h in self.table.locator("thead th").all_inner_texts()]
            if "素材" not in headers or "消耗(元)" not in headers:
                last = None
                continue
            columns = [headers.index("素材"), headers.index("消耗(元)")]
            raw = self.rows.evaluate_all(
                "(rows, cols) => rows.map(r => cols.map(c => r.cells[c]?.innerText || ''))", columns)
            if len(raw) == target and raw == last:
                values = parse_rows(raw, previous)
                if not seen.intersection(values):
                    expect(self.cost.locator(".ovui-th__sorter-down--active")).to_be_visible()
                    return values
            last = raw
        raise RuntimeError("视频列表未刷新或翻页后出现重复素材")

    def selected(self, expected=None):
        label = self.right.locator(".oc-selected-panel-title-left")
        if expected is None:
            self.page.wait_for_timeout(450)
        else:
            # 数量和右侧 ID 列表可能分两次渲染，等两者同时匹配再继续。
            for _ in range(30):
                self.check_stop()
                if label.inner_text().strip() == f"已选({len(expected)}/100)":
                    actual = ids_in(self.right)
                    if actual == expected:
                        return actual
                self.page.wait_for_timeout(80)
            raise RuntimeError("等待已选数量与本批素材 ID 同步超时，未提交")
        match = re.fullmatch(r"已选\((\d+)/100\)", label.inner_text().strip())
        if not match:
            raise RuntimeError("无法识别已选数量或平台选材上限已变化")
        count = int(match[1])
        ids = ids_in(self.right)
        if count != len(ids) or count > LIMIT:
            raise RuntimeError("右侧已选数量与素材 ID 不一致")
        return ids

    def select_page(self, values, selected):
        # 剩余名额小于本页行数且消耗不同时，逐行按排名补齐，避免表头截断顺序不确定。
        if len(selected) + len(values) <= LIMIT or len(set(values.values())) == 1:
            self.table.locator("thead th").first.filter(
                has=self.page.locator('input[type="checkbox"]')).click()
            return self.selected()
        for index, material_id in enumerate(values):
            self.check_stop()
            row = self.rows.nth(index)
            expect(row).to_contain_text(material_id)
            if row.get_by_role("checkbox").is_disabled():
                continue
            row.locator("td").first.click()
            current = self.selected()
            if current not in (selected, selected | {material_id}):
                raise RuntimeError("按消耗补选时素材名单异常")
            selected = current
            if len(selected) == LIMIT:
                break
        return selected

    def add_top_videos(self):
        total = self.prepare()
        selected, seen, previous = set(), set(), None
        for number in range(1, (total + LIMIT - 1) // LIMIT + 1):
            self.check_stop()
            if number > 1:
                self.picker.locator(".ovui-page-turner__next-icon").click()
            values = self.read_page(number, total, seen, previous)
            previous = values[next(reversed(values))]
            seen.update(values)
            self.check_stop()
            before = selected
            selected = self.select_page(values, before)
            if not before <= selected or not (selected - before) <= values.keys():
                raise RuntimeError("跨页已选素材丢失或出现非本页素材")
            self.log(f"{self.spend_range}消耗降序，第 {number} 页新增 {len(selected-before)} 条，已选 {len(selected)}/100")
            if len(selected) == LIMIT:
                break
        if not selected:
            raise RuntimeError("没有可加入起量任务的视频素材")
        self.check_stop()
        if self.selected() != selected:
            raise RuntimeError("选材名单发生变化")
        confirm_in(self.picker).click()
        expect(self.picker).to_have_count(0)
        self.verify_added(selected)
        return selected

    def verify_added(self, selected):
        expect(self.form.get_by_text(f"已添加：{len(selected)}/100", exact=True)).to_be_visible()
        if not selected or ids_in(self.form.locator(".create-product-add-group-list")) != selected:
            raise RuntimeError("任务表单与选材清单不一致")

    def fill(self, budget, hours, boost):
        validate_values(budget, hours)
        self.controls = BoostForm(self.form, self.page)
        self.log(f"当前表单：{self.controls.label} {budget} 元，调控 {hours} 小时，"
                 f"{self.controls.strength}：{'开启' if boost else '关闭'}")
        self.controls.fill(self.check_stop, budget, hours, boost, self.log)

    def verify_fields(self, budget, hours, boost):
        guard = self.controls.budget_guard
        if guard.poll() is None:
            raise RuntimeError("起量表单已切换，请重新核对预算")
        self.controls.verify(guard.amount, hours, boost)

    def verify_task(self, account, selected):
        from boost_result import capture_task
        current = capture_task(self, account, selected)
        key = self.expected_task
        if (current.project, current.name, current.count) != (key.project, key.name, key.count):
            raise RuntimeError("项目或任务名称已变更，未点击确定")

    def finish(self, account, selected, budget, hours, boost, allow_submit):
        self.check_stop()
        verify_account(self.page.url, account)
        expect(self.picker).to_have_count(0)
        self.verify_added(selected)
        self.verify_fields(budget, hours, boost)
        button = confirm_in(self.form)
        expect(button).to_be_visible()
        expect(button).to_be_enabled()
        self.check_stop()
        if allow_submit is not True:
            self.log("已核对任务底部确定按钮，测试模式未提交。")
            return False
        if getattr(self,"before_submit",None):
            self.verify_task(account, selected)
            amount = self.controls.budget_guard.amount
            self.before_submit(amount)
            self.check_stop()
            self.verify_added(selected)
            self.controls.verify(amount, hours, boost)
            self.verify_task(account, selected)
            self.check_stop()
        try:
            button.click(timeout=5000)
        except PlaywrightError as exc:
            raise PendingSubmission("未确认确定按钮的点击结果，请核对调控记录") from exc
        return True
