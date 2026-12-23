from datetime import datetime
import unittest
from src.core.schedule_manager import (
    SCHEDULE_MODE_DAILY_TIMES,
    SCHEDULE_MODE_INTERVAL,
    ScheduleConfig,
    compute_next_run_time,
    format_countdown,
    format_schedule_times,
    parse_positive_int,
    parse_schedule_times,
)


class ScheduleManagerTests(unittest.TestCase):
    def test_parse_schedule_times_normalizes_sorts_and_deduplicates(self):
        result = parse_schedule_times("21:00，9:05; 09:05  12：30\n00:00")
        self.assertEqual(result, [(0, 0), (9, 5), (12, 30), (21, 0)])
        self.assertEqual(format_schedule_times(result), "00:00, 09:05, 12:30, 21:00")

    def test_parse_schedule_times_rejects_invalid_inputs(self):
        for bad in ["", "   ", "25:00", "12:60", "abc", "9:5"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_schedule_times(bad)

    def test_parse_positive_int_bounds(self):
        self.assertEqual(parse_positive_int("0", "重试", minimum=0, maximum=10), 0)
        self.assertEqual(parse_positive_int("60", "间隔", minimum=1, maximum=1440), 60)
        for bad in ["", "-1", "11", "abc", "1.5"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_positive_int(bad, "重试", minimum=0, maximum=10)

    def test_compute_next_run_time_interval(self):
        now = datetime(2026, 11, 23, 10, 15, 30)
        nxt = compute_next_run_time(SCHEDULE_MODE_INTERVAL, interval_minutes=45, now=now)
        self.assertEqual(nxt, datetime(2026, 11, 23, 11, 0, 30))

    def test_compute_next_run_time_daily_same_day_and_rollover(self):
        slots = [(9, 0), (14, 30), (21, 0)]
        # Before first slot
        self.assertEqual(
            compute_next_run_time(SCHEDULE_MODE_DAILY_TIMES, schedule_times=slots, now=datetime(2026, 11, 23, 8, 59, 59)),
            datetime(2026, 11, 23, 9, 0, 0),
        )
        # Exactly at 09:00:00 should advance to 14:30:00
        self.assertEqual(
            compute_next_run_time(SCHEDULE_MODE_DAILY_TIMES, schedule_times=slots, now=datetime(2026, 11, 23, 9, 0, 0)),
            datetime(2026, 11, 23, 14, 30, 0),
        )
        # After last slot rolls over to tomorrow's first slot
        self.assertEqual(
            compute_next_run_time(SCHEDULE_MODE_DAILY_TIMES, schedule_times=slots, now=datetime(2026, 11, 23, 21, 0, 1)),
            datetime(2026, 11, 24, 9, 0, 0),
        )

    def test_format_countdown(self):
        self.assertEqual(format_countdown(-5), "00:00")
        self.assertEqual(format_countdown(65), "01:05")
        self.assertEqual(format_countdown(3661), "01:01:01")

from pathlib import Path
from unittest.mock import patch, Mock
from tempfile import TemporaryDirectory
from src.ui.app import App
from tests.ui_case import isolated_app
from tkinter import Tk


class DesktopScheduleTests(unittest.TestCase):
    def setUp(self):
        self.root = Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ui = isolated_app(self, self.root)
        self.ui.dispatch = Mock()
        self.ui.ids_text.insert("1.0", "123 456 789")
        self.ui.repeat_boost.set(True)
        self.ui.sync_schedule_controls()

    def tearDown(self):
        for timer in self.root.tk.call("after","info"):
            self.root.after_cancel(timer)

    def finish(self, statuses):
        ui = self.ui
        for account, state in statuses.items():
            ui.ui_queue.put(("status", dict(account_id=account, status=state)))
        ui.ui_queue.put(("summary", dict(
            failed_accounts=[a for a,s in statuses.items() if s == "失败"],
            skipped_accounts=[a for a,s in statuses.items() if s == "已跳过"])))
        ui.ui_queue.put(("finished", None))
        ui.drain_queue()

    def test_wait_then_run_and_stop(self):
        ui = self.ui
        ui.schedule_mode.set(SCHEDULE_MODE_DAILY_TIMES)
        ui.on_schedule_mode_changed()
        ui.start_material()
        ui.dispatch.assert_not_called()
        self.assertTrue(ui.is_loop_waiting)
        ui.run_now_button.invoke()
        self.assertEqual(ui.dispatch.call_count,1)
        self.finish(dict.fromkeys(ui.account_ids, "测试完成"))
        self.assertTrue(ui.is_loop_waiting)
        ui.stop_button.invoke()
        ui.trigger_next_round_now()
        self.assertIsNone(ui.timer)
        self.assertFalse(ui.is_loop_waiting)
        self.assertEqual(ui.dispatch.call_count,1)
        self.assertFalse(ui.start_button.instate(["disabled"]))

    def test_retry_excludes_pending_even_in_next_round(self):
        ui = self.ui
        ui.auto_retry_count.set("1")
        ui.start_material()
        self.finish({"123":"已完成", "456":"待核实", "789":"失败"})
        self.assertTrue(ui.retry_wait)
        self.root.after_cancel(ui.timer)
        ui.next_run_at = datetime.now()
        ui.tick_countdown()
        self.assertEqual(ui.dispatch.call_args.args[0], ["789"])
        self.finish({"789":"已完成"})
        self.assertEqual(ui.kpi_success_var.get(), "2")
        ui.trigger_next_round_now()
        self.assertEqual(ui.dispatch.call_args.args[0], ["123","789"])
        self.assertEqual(ui.status_by_account["456"],"待核实")

    def test_cancel_on_changed_parameters(self):
        ui = self.ui
        ui.run_immediately.set(False)
        ui.start_material()
        ui.allow_submit.set(True)
        ui.trigger_next_round_now()
        ui.dispatch.assert_not_called()
        self.assertIsNone(ui.plan)

    def test_import_and_clear(self):
        with TemporaryDirectory() as folder:
            path = Path(folder,"accounts.csv")
            path.write_text("ID\n123,456\n123",encoding="utf-8-sig")
            with patch("src.ui.desktop_view.filedialog.askopenfilename", return_value=str(path)), \
                    patch("src.ui.dialogs.account_import.messagebox.askyesno",return_value=True) as preview:
                self.ui.import_accounts_from_file()
                preview.assert_called_once()
        self.assertEqual(self.ui.ids_text.get("1.0","end-1c"), "123\n456")
        self.ui.clear_accounts()
        self.assertIn("0 个",self.ui.account_count_text.get())

    def test_retry_requires_final_failure(self):
        ui=self.ui
        ui.account_ids=["123","456","789"]
        ui.failed_accounts=ui.account_ids.copy()
        ui.status_by_account.update({"123":"部分完成","456":"待核实"})
        self.assertEqual(ui.get_failed_or_skipped_accounts(),[])

    def test_manual_retry_once(self):
        ui=self.ui
        ui.account_ids=["123"]
        ui.failed_accounts=["123"]
        ui.status_by_account["123"]="失败"
        ui.retry_failed_or_skipped()
        self.assertFalse(ui.plan.repeat_enabled)
        self.finish({"123":"已完成"})
        self.assertIsNone(ui.timer)

    def test_real_submission_requires_confirmation(self):
        ui=self.ui
        ui.allow_submit.set(True)
        with patch("tkinter.messagebox.askyesno",return_value=False) as ask:
            ui.start_material()
            self.assertIn("直到手动停止",ask.call_args.args[1])
        ui.dispatch.assert_not_called()
        self.assertIsNone(ui.timer)
