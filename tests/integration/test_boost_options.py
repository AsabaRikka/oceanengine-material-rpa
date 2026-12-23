import queue
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from src.features.boost.boost_dates import bounds, RANGES
from src.features.boost.boost_result import PendingSubmission
from src.ui.app import App
from tests.ui_case import isolated_app
from src.core.runner import OceanEngineRPA
from src.models.task import SkipAccount
from tkinter import Tk


def runner():
    return OceanEngineRPA(queue.Queue(), threading.Event())


class OptionTests(unittest.TestCase):
    def check_tab_count(self, auto_close, worker=False):
        r = runner()
        r.auto_close = auto_close
        r.all_videos = True
        accounts = list(map(str, range(11)))
        counts = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            ctx = r.context = browser.new_context()
            ctx.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<p>test</p>"))
            kept = ctx.new_page()
            kept.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=0")
            r.page = ctx.new_page()
            r.open_browser = Mock()
            r.open_and_wait_for_interactive_manage_page = Mock()
            def simulate(*args):
                counts.append(len(ctx.pages))
                with ctx.expect_page() as opened:
                    r.page.evaluate("() => {window.open(location.href, '_blank', 'noopener')}")
                opened.value.wait_for_load_state()
                with r.page.expect_popup():
                    r.page.evaluate("() => {window.open('about:blank')}")
                error = [None, RuntimeError("失败"), SkipAccount("跳过"),
                         PendingSubmission("待核实")][len(counts) % 4]
                if error:
                    raise error
                return True
            r.cleanup_browser = Mock()
            with patch("src.features.boost.account.AllVideos") as job:
                job.return_value.run.side_effect = simulate
                if worker:
                    r.run_worker("material", accounts, ("3000","24",True,True,False), True)
                else:
                    r.run(accounts, "3000","24",True,True,True)
            self.assertEqual(counts, [2] * len(accounts))
            self.assertEqual(ctx.pages, [kept] if auto_close else [kept, r.page])
            browser.close()

    def test_clean_related_tabs(self):
        self.check_tab_count(True)

    def test_keep_only_last_account(self):
        self.check_tab_count(False)

    def test_dates(self):
        day = date(2024, 3, 1)
        self.assertEqual(bounds(RANGES[0], day), (day, day))
        self.assertEqual(bounds(RANGES[1], day), (date(2024, 2, 23), date(2024, 2, 29)))
        self.assertEqual(bounds("本月", day), (day, day))
        self.assertEqual(bounds("本月", date(2024, 3, 31)), (day, date(2024, 3, 31)))
        with self.assertRaises(ValueError):
            bounds("", day)

    def test_last_thirty_days(self):
        label = "最近30天（不含今天）"
        self.assertIn(label, RANGES)
        self.assertEqual(bounds(label, date(2026, 1, 5)), (date(2025, 12, 6), date(2026, 1, 4)))
        self.assertEqual(bounds(label, date(2024, 3, 1)), (date(2024, 1, 31), date(2024, 2, 29)))

    def test_ui_and_export(self):
        root = Tk()
        self.addCleanup(root.destroy)
        def cancel_callbacks():
            for callback in root.tk.call("after", "info"):
                root.after_cancel(callback)

        self.addCleanup(cancel_callbacks)
        ui = isolated_app(self, root)
        root.update()
        self.assertTrue(ui.auto_close.get())
        self.assertEqual(ui.spend_range.get(), "今天")
        ui.spend_range.set("本月")
        ui.auto_close.set(False)
        ui.ids_text.insert("1.0", "1234567890123456")
        with patch("threading.Thread"):
            ui.start_material()
        self.assertEqual(ui.current_rpa.spend_range, "本月")
        self.assertFalse(ui.current_rpa.auto_close)
        ui.append_log("加载失败\nAuthorization: Bearer private\nhttps://example.org/?key=test")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "log.txt")
            with patch("tkinter.filedialog.asksaveasfilename", return_value=str(path)) as dialog:
                ui.export_log()
            self.assertEqual(dialog.call_args.kwargs["initialfile"], "log.txt")
            text = path.read_text(encoding="utf-8-sig")
            for part in ("加载失败", "***3456", "本月"):
                self.assertIn(part, text)
            for part in ("1234567890123456", "private", "example.org"):
                self.assertNotIn(part, text)
        with patch("tkinter.filedialog.asksaveasfilename", return_value=""), \
                patch("src.ui.controllers.results.save_log") as write:
            ui.export_log()
            write.assert_not_called()

    def test_close_all_boost_outcomes(self):
        for submit, enabled, error, outcome in [
            (True, True, None, "success"), (False, True, None, "success"),
            (True, False, None, "success"), (True, False, RuntimeError("异常"), "fail"),
            (True, True, PendingSubmission("未知"), "pending"),
            (True, True, SkipAccount("跳过"), "skip"), (True, True, RuntimeError("异常"), "fail")
        ]:
            r = runner()
            r.auto_close = enabled
            page = r.page = Mock()
            page.is_closed.return_value = False
            r.open_browser = Mock()
            r.context = Mock()
            r.process_account = Mock(side_effect=error)
            with patch("src.browser.session.wait_for_user_close") as wait:
                r.run(["123"], "999999", "24", False, submit, True)
            self.assertEqual(page.close.call_count, int(enabled))
            self.assertEqual(wait.call_count, int(not enabled))
            summary = next(v for k, v in r.ui_queue.queue if k == "summary")
            self.assertEqual(summary[outcome], 1)
            self.assertEqual(r.ui_queue.queue[-1][0], "finished")

    def test_stop_and_close_error_do_not_block_cleanup(self):
        r = runner()
        r.open_browser = Mock()
        ctx = r.context = Mock()
        page = r.page = Mock()
        page.is_closed.return_value = False
        page.close.side_effect = RuntimeError("关页失败")

        def stop(*args):
            r.stop_event.set()
            r.check_stop()

        r.process_account = Mock(side_effect=stop)
        with patch("src.browser.session.wait_for_user_close") as wait:
            r.run(["1", "2"], "6000", "24", False, True, True)
        wait.assert_not_called()
        page.close.assert_called_once()
        ctx.new_page.assert_not_called()
        ctx.close.assert_called_once()
        self.assertEqual(r.ui_queue.queue[-1][0], "finished")

    def test_next_account_survives_last_tab_close(self):
        r = runner()
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
            ctx = r.context = pw.chromium.launch_persistent_context(directory, headless=False)
            try:
                first = r.page = ctx.pages[0]
                r.keep_browser_open = True
                r.close_completed("1", first, True)
                self.assertTrue(first.is_closed())
                self.assertFalse(r.keep_browser_open)
                self.assertEqual(ctx.pages, [r.page])
                r.page.set_content("<title>next</title>")
                self.assertEqual(r.page.title(), "next")
                kept = ctx.new_page()
                r.close_completed("2", r.page)
                self.assertEqual(ctx.pages, [kept])
            finally:
                ctx.close()
