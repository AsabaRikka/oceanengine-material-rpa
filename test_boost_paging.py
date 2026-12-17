import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from boost_flow import BoostFlow
from oceanengine_rpa_desktop import App, Tk


class AccountQueueTests(unittest.TestCase):
    def test_distinct_accounts_keep_first_order(self):
        self.assertEqual(App.parse_account_ids("222，111 222;333\n111"), ["222", "111", "333"])
        self.assertEqual(App.parse_account_ids(" ,；"), [])

    def test_duplicate_input_dispatches_once(self):
        root = Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = App(root)
        ui.ids_text.insert("1.0", "123\n123")
        with patch("oceanengine_rpa_desktop.threading.Thread") as thread:
            ui.start_material()
        self.assertEqual(ui.account_ids, ["123"])
        self.assertEqual(len(ui.tree.get_children()), 1)
        self.assertIn(["123"], thread.call_args.kwargs["args"])
        self.assertIn("重复", ui.log_text.get("1.0", "end"))
        thread.return_value.start.assert_called_once()


class PagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(headless=True, channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.flow = BoostFlow(self.page, lambda: None, lambda _: None)

    def render(self, number, delay, count):
        self.page.set_content(f"""
        <div class="ovui-drawer">
          <div class="ovui-drawer__header">添加素材</div>
          <div class="table-container-main"><table>
            <thead><tr><th>素材</th><th>消耗(元)<i style="display:block;height:2px"
              class="ovui-th__sorter-down--active"></i></th></tr></thead>
            <tbody>{''.join(f'<tr><td>素材ID: {i+101}</td><td>0.00</td></tr>' for i in range(count))}</tbody>
          </table></div>
          <div class="ovui-pagination"><span id="marker">{number}</span></div>
        </div>
        <script>setTimeout(()=>document.querySelector('#marker').className =
          'ovui-page-turner__item--active', {delay})</script>""")

    def test_slow_first_page_indicator(self):
        self.render(1, 5500, 100)
        self.assertEqual(len(self.flow.read_page(1, 101, set(), None)), 100)

    def test_alternative_current_page_marker(self):
        self.render(2, 60000, 1)
        self.page.locator("#marker").evaluate("e=>e.setAttribute('aria-current','page')")
        self.assertEqual(list(self.flow.read_page(2, 101, {"1"}, 0)), ["101"])

    def test_wrong_page_never_selected(self):
        self.render(1, 0, 1)
        with patch("boost_flow.time") as clock:
            clock.monotonic.side_effect = [0, 21]
            with self.assertRaisesRegex(RuntimeError, "第 2 页超时"):
                self.flow.read_page(2, 101, set(), None)
