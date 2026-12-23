import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from src.features.boost.boost_flow import BoostFlow
from src.ui.app import App
from tests.ui_case import isolated_app
from tkinter import Tk


class AccountQueueTests(unittest.TestCase):
    def test_burst_yields_and_preserves_all_statuses(self):
        root = Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui = isolated_app(self, root)
        ui.account_ids = [str(i) for i in range(200)]
        for i in range(1000):
            ui.ui_queue.put(("status", dict(account_id=str(i % 200), seq=i % 200 + 1,
                                             status="执行中" if i < 800 else "已完成")))
        ui.ui_queue.put(("finished", None))
        ui.start_button.config(state="disabled")
        ui.drain_queue()
        self.assertFalse(ui.ui_queue.empty())
        self.assertEqual(str(ui.start_button.cget("state")), "disabled")
        for _ in range(20):
            if ui.ui_queue.empty():
                break
            ui.drain_queue()
        self.assertTrue(ui.ui_queue.empty())
        self.assertEqual(str(ui.start_button.cget("state")), "normal")
        self.assertEqual(ui.status_by_account, dict.fromkeys(ui.account_ids, "已完成"))
        self.assertIn("成功 200", ui.progress_text.get())
        self.assertIn("success", ui.queue_list.tag_names("200.0"))
        for cb in root.tk.call("after","info"):
            root.after_cancel(cb)

    def test_distinct_accounts_keep_first_order(self):
        self.assertEqual(App.parse_account_ids("222，111 222;333\n111"), ["222", "111", "333"])
        self.assertEqual(App.parse_account_ids(" ,；"), [])

    def test_duplicate_input_dispatches_once(self):
        root = Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = isolated_app(self, root)
        ui.ids_text.insert("1.0", "123\n123")
        with patch("threading.Thread") as thread:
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
        with patch("src.features.boost.boost_flow.time") as clock:
            clock.monotonic.side_effect = [0, 21]
            with self.assertRaisesRegex(RuntimeError, "第 2 页超时"):
                self.flow.read_page(2, 101, set(), None)
