import queue
import threading
import unittest
from unittest.mock import Mock

from playwright.sync_api import sync_playwright

from src.features.boost.boost_form import BoostForm, split_duration
from src.browser.browser_review import wait_for_user_close
from src.core.runner import OceanEngineRPA


class ReviewTests(unittest.TestCase):
    def test_stop_releases_retained_browser(self):
        rpa = OceanEngineRPA(queue.Queue(), threading.Event())
        rpa.active_seq = 1
        rpa.auto_close = False
        ctx = rpa.context = Mock()
        page = Mock()
        ctx.pages = [page]
        def stop(_):
            if rpa.stop_event.is_set():
                self.fail("停止后仍在等待手动关窗")
            rpa.stop_event.set()
            rpa.abort()
        page.wait_for_timeout.side_effect = stop
        rpa.cleanup_browser()
        page.wait_for_timeout.assert_called_once()
        ctx.close.assert_called_once()
        self.assertIsNone(rpa.context)

    def test_split_hours(self):
        self.assertEqual(split_duration("24"), ("1", "0"))
        self.assertEqual(split_duration("3"), ("0", "3"))
        for value in ("2", "3.5", "169"):
            with self.assertRaises(ValueError):
                split_duration(value)

    def test_waits_even_after_failed_task(self):
        rpa = OceanEngineRPA(queue.Queue(), threading.Event())
        rpa.active_seq = 1
        context = rpa.context = Mock()
        first, second = Mock(), Mock()
        context.pages = [first, second]

        def close_one(_):
            context.close.assert_not_called()
            context.pages.pop(0)

        first.wait_for_timeout.side_effect = close_one
        second.wait_for_timeout.side_effect = close_one
        rpa.cleanup_browser()
        first.wait_for_timeout.assert_called_once()
        second.wait_for_timeout.assert_called_once()
        context.close.assert_called_once()


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.ctx = self.browser.new_context()
        self.addCleanup(self.ctx.close)
        self.page = self.ctx.new_page()

    def test_both_forms(self):
        for daily in (False, True):
            budget = "起量日预算" if daily else "起量预算"
            title = "放量探索" if daily else "提高起量力度"
            duration = ('<div class="duration-control"><input placeholder="请选择天数">'
                        '<input placeholder="请选择小时"></div>' if daily else
                        '<div class="oc-row"><label>调控时长</label><input class="ovui-input"></div>')
            self.page.set_content(f"""
              <div class="oc-row"><label>{budget}</label><input class="ovui-input"></div>
              <div class="{'exploration' if daily else 'oc-row'}"><span>{title}</span>
                <button class="ovui-switch" onclick="this.classList.toggle('ovui-switch--checked')">开关</button>
              </div>{duration}""")
            form = BoostForm(self.page.locator("body"), self.page)
            for enabled in (True, True, False):
                form.fill(lambda: None, "999999", "24", enabled)
                values = self.page.locator("input").evaluate_all("els=>els.map(e=>e.value)")
                self.assertEqual(values, ["999999", "1", "0"] if daily else ["999999", "24"])
            form.field(budget).fill("123")
            with self.assertRaisesRegex(RuntimeError, "回读"):
                form.verify("999999", "24", False)

    def test_native_page_close_events(self):
        second = self.ctx.new_page()
        self.page.evaluate("setTimeout(() => window.close(), 100)")
        second.evaluate("setTimeout(() => window.close(), 500)")
        wait_for_user_close(self.ctx, Mock())
        self.assertTrue(self.page.is_closed())
        self.assertTrue(second.is_closed())
