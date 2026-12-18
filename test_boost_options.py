import queue
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from boost_dates import bounds, RANGES
from boost_result import PendingSubmission
from oceanengine_rpa_desktop import App, OceanEngineRPA, Tk


def runner():
    return OceanEngineRPA(queue.Queue(), threading.Event())


class OptionTests(unittest.TestCase):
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
        ui = App(root)
        root.update()
        self.assertTrue(ui.auto_close.get())
        self.assertEqual(ui.spend_range.get(), "今天")
        ui.spend_range.set("本月")
        ui.auto_close.set(False)
        ui.ids_text.insert("1.0", "1234567890123456")
        with patch("oceanengine_rpa_desktop.threading.Thread"):
            ui.start_material()
        self.assertEqual(ui.current_rpa.spend_range, "本月")
        self.assertFalse(ui.current_rpa.auto_close)
        ui.append_log("加载失败\nAuthorization: Bearer private\nhttps://example.org/?key=test")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "log.txt")
            with patch("oceanengine_rpa_desktop.filedialog.asksaveasfilename", return_value=str(path)) as dialog:
                ui.export_log()
            self.assertEqual(dialog.call_args.kwargs["initialfile"], "log.txt")
            text = path.read_text(encoding="utf-8-sig")
            for part in ("加载失败", "***3456", "本月"):
                self.assertIn(part, text)
            for part in ("1234567890123456", "private", "example.org"):
                self.assertNotIn(part, text)
        with patch("oceanengine_rpa_desktop.filedialog.asksaveasfilename", return_value=""), \
                patch("oceanengine_rpa_desktop.save_log") as write:
            ui.export_log()
            write.assert_not_called()

    def test_close_only_submitted_success(self):
        for submit, enabled, error in [(True, True, None), (False, True, None),
                                       (True, False, None), (True, True, PendingSubmission("未知")),
                                       (True, True, RuntimeError("异常"))]:
            r = runner()
            r.auto_close = enabled
            r.page = Mock()
            r.page.is_closed.return_value = False
            r.open_browser = r.cleanup_browser = Mock()
            r.process_account = Mock(side_effect=error)
            r.run(["123"], "999999", "24", False, submit, True)
            self.assertEqual(r.page.close.call_count, int(enabled and submit and not error))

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
