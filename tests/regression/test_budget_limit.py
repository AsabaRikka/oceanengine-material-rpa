import unittest
from decimal import Decimal
from unittest.mock import Mock

from playwright.sync_api import sync_playwright

from src.features.boost.boost_flow import BoostFlow
from src.browser.browser_review import wait_for_user_close
from src.features.boost.budget_limit import parse_limit
from src.core.runner import OceanEngineRPA


class LimitParsingTests(unittest.TestCase):
    def test_currency(self):
        self.assertEqual(parse_limit("日预算不能超过 ￥12,345.67 元"), Decimal("12345.67"))
        self.assertIsNone(parse_limit("当前预算 500 元，时长上限为24小时"))

    def test_ambiguous_limits(self):
        for text in ("预算上限为0", "预算上限为2万元", "预算上限待定",
                     "预算上限为200，预算上限为300", "预算上限为1.234"):
            with self.subTest(text=text), self.assertRaises(RuntimeError):
                parse_limit(text)


class BudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.log = Mock()
        self.flow = BoostFlow(self.page, lambda: None, self.log)

    def render(self, daily, delay=0):
        label = "起量日预算" if daily else "起量预算"
        strength = "放量探索" if daily else "提高起量力度"
        duration = ('<div class="duration-control"><input placeholder="请选择天数">'
                    '<input placeholder="请选择小时"></div>' if daily else
                    '<div class="oc-row"><label>调控时长</label><input class="ovui-input"></div>')
        self.page.set_content(f"""
          <div>其他行业的预算上限为100</div>
          <div class="ovui-drawer">
            <div class="ovui-drawer__header">新建素材起量调控任务</div>
            <div class="oc-row"><label>{label}</label><input id="money" class="ovui-input"></div>
            <div class="{'exploration' if daily else 'oc-row'}"><span>{strength}</span>
              <button class="ovui-switch ovui-switch--checked">开关</button></div>
            {duration}
            <div class="oc-drawer-footer"><span id="error"></span>
              <button onclick="window.clicks++;validate()">确定</button></div>
          </div>
          <script>
            window.clicks=0;
            function validate() {{
              document.querySelector('#error').textContent=Number(money.value)>6000
                ? '[塔防游戏]行业的预算上限为6000.00' : '';
            }}
            money.onblur=()=>{{if ({delay}>=0 || window.clicks) setTimeout(validate,{delay})}};
          </script>""")

    def test_inline_minimum_blocks_without_raising_budget(self):
        self.render(True)
        self.page.evaluate("""() => {
            const warning = document.createElement('div');
            warning.className = 'oc-typography-color-danger';
            money.after(warning);
            money.onblur = () => setTimeout(() => warning.innerText =
                Number(money.value)<300 ? '起量日预算不能低于300元，请正确填写' : '', 150);
        }""")
        with self.assertRaisesRegex(RuntimeError, "不能低于300元"):
            self.flow.fill("200", "4", True)
        self.assertEqual(self.page.locator("#money").input_value(), "200")
        self.assertEqual(self.page.evaluate("window.clicks"), 0)

    def test_daily_cap(self):
        self.render(True)
        self.flow.fill("999999", "24", True)
        self.assertEqual(self.page.locator("#money").input_value(), "6000.00")
        self.flow.verify_fields("999999", "24", True)
        self.assertEqual(self.page.evaluate("window.clicks"), 0)

    def test_delayed_cap(self):
        self.render(False, 320)
        self.flow.fill("999999", "24", True)
        self.assertEqual(self.page.locator("#money").input_value(), "6000.00")

    def test_lower_amount_unchanged(self):
        self.render(True)
        self.flow.fill("1234", "24", True)
        self.assertEqual(self.page.locator("#money").input_value(), "1234")

    def test_warning_after_manual_confirmation(self):
        self.render(False, -1)
        self.flow.fill("999999", "24", True)
        self.page.get_by_text("确定", exact=True).click()
        self.flow.controls.budget_guard.poll()
        self.assertEqual(self.page.locator("#money").input_value(), "6000.00")
        self.assertEqual(self.page.evaluate("window.clicks"), 1)

    def test_waiting_for_user_close(self):
        self.render(True, -1)
        self.flow.fill("999999", "24", True)
        self.page.get_by_text("确定", exact=True).click()
        guard = self.flow.controls.budget_guard
        context = Mock(pages=[self.page])
        def simulate_user_close(_):
            self.assertEqual(self.page.locator("#money").input_value(), "6000.00")
            self.assertEqual(self.page.evaluate("window.clicks"), 1)
            context.pages.clear()
        context.pages = [Mock()]
        context.pages[0].wait_for_timeout.side_effect = simulate_user_close
        wait_for_user_close(context, self.log, [guard])

    def test_submission_rejection_does_not_resubmit(self):
        self.render(False, -1)
        self.flow.fill("999999", "24", True)
        self.page.get_by_text("确定", exact=True).click()
        runner = Mock()
        runner.get_visible_submit_message.return_value = "创建失败"
        with self.assertRaisesRegex(RuntimeError, "未再次提交"):
            OceanEngineRPA.wait_for_submit_result(runner, self.flow.controls.budget_guard)
        self.assertEqual(self.page.locator("#money").input_value(), "6000.00")
        self.assertEqual(self.page.evaluate("window.clicks"), 1)

    def test_changed_form_is_ignored(self):
        self.render(False, -1)
        self.flow.fill("999999", "24", True)
        self.page.locator("#money").evaluate("el=>el.replaceWith(el.cloneNode(true))")
        self.page.get_by_text("确定", exact=True).click()
        self.assertIsNone(self.flow.controls.budget_guard.poll())
        self.assertEqual(self.page.locator("#money").input_value(), "999999")
