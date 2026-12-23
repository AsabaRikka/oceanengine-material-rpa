"""按账户实际展示的预算口径选择输入框，并回读所有参数。"""
import re
from decimal import Decimal

from playwright.sync_api import expect
from src.features.boost.budget_limit import BudgetGuard


def split_duration(hours):
    value = Decimal(hours)
    if not 3 <= value <= 168 or value != value.to_integral_value():
        raise ValueError("日预算表单仅支持 3 至 168 个整小时，请调整调控时长")
    days, rest = divmod(int(value), 24)
    return str(days), str(rest)


class BoostForm:
    def __init__(self, form, page):
        self.form = form
        self.page = page
        daily = self.field("起量日预算")
        standard = self.field("起量预算")
        if daily.count() + standard.count() != 1:
            raise RuntimeError("未找到唯一的起量预算或起量日预算输入框，请检查当前任务表单")
        self.daily = daily.count() == 1
        self.label = "起量日预算" if self.daily else "起量预算"
        self.strength = "放量探索" if self.daily else "提高起量力度"
        scope = ".exploration" if self.daily else ".oc-row"
        self.switch = form.locator(scope).filter(
            has=page.get_by_text(self.strength, exact=True)).locator(".ovui-switch:visible")

    def field(self, name):
        return self.form.locator(".oc-row").filter(
            has=self.page.get_by_text(name, exact=True)).locator("input.ovui-input:visible")

    def fields(self, budget, hours):
        fields = [(self.label, self.field(self.label), budget)]
        if self.daily:
            days, remainder = split_duration(hours)
            scope = self.form.locator(".duration-control")
            fields.extend([
                ("天数", scope.get_by_placeholder("请选择天数", exact=True), days),
                ("小时", scope.get_by_placeholder("请选择小时", exact=True), remainder),
            ])
        else:
            fields.append(("调控时长", self.field("调控时长"), hours))
        return fields

    def fill(self, check_stop, budget, hours, boost, log=None):
        for _, field, value in self.fields(budget, hours):
            check_stop()
            field.fill(value)
            field.blur()
        check_stop()
        if ("ovui-switch--checked" in self.switch.get_attribute("class").split()) != boost:
            self.switch.click()
        self.budget_guard = BudgetGuard(self.field(self.label), self.label, budget, log or print)
        self.budget_guard.poll(wait_ms=900)
        self.verify(self.budget_guard.amount, hours, boost)

    def verify(self, budget, hours, boost):
        for label, field, value in self.fields(budget, hours):
            actual = field.input_value().strip().replace(",", "")
            if not re.fullmatch(r"\d+(?:\.\d+)?", actual) or Decimal(actual) != Decimal(value):
                raise RuntimeError(f"{label}回读与输入不一致")
        checked = re.compile(r"\bovui-switch--checked\b")
        if boost:
            expect(self.switch).to_have_class(checked)
        else:
            expect(self.switch).not_to_have_class(checked)
        expect(self.form.locator(".ovui-form-item__error:visible")).to_have_count(0)
