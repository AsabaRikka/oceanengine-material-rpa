from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch
from tkinter import Tk

from tests.ui_case import isolated_app
from src.ui.app import App
from src.core.schedule_manager import SCHEDULE_MODE_DAILY_TIMES


class BatchLoop(TestCase):
    def setUp(self):
        self.root = Tk()
        self.root.withdraw()
        self.addCleanup(self.destroy)
        self.u = u = isolated_app(self, self.root)
        u.dispatch = Mock()
        u.ids_text.insert("1.0","101 102")
        u.budget.set("3000")
        u.editor.add()
        u.ids_text.insert("1.0","201")
        u.duration.set("6")
        u.budget.set("6000")
        u.all_videos.set(True)
        u.repeat_boost.set(True)
        u.sync_schedule_controls()

    def destroy(self):
        for t in self.root.tk.call("after","info"):
            self.root.after_cancel(t)
        self.root.destroy()

    def finish(self, *states):
        u = self.u
        self.assertEqual(len(states),len(u.round_ids))
        for a,state in zip(u.round_ids,states):
            u.update_status(dict(account_id=a,status=state))
        u.received_summary = True
        u.finish_round()

    def test_temporary_inputs_leave_draft_intact(self):
        u = self.u
        u.editor.begin_temporary()
        u.ids_text.delete("1.0","end")
        u.ids_text.insert("1.0","999")
        u.budget.set("100")
        u.editor.restore_if_idle()
        self.assertEqual(u.ids_text.get("1.0","end-1c"),"201")
        self.assertEqual(u.budget.get(),"6000")

    def test_modes_repeat_per_project(self):
        u = self.u
        u.mode_buttons["strict"].invoke()
        u.rank_count.set("170")
        u.editor.add()
        u.ids_text.insert("1.0","301")
        u.mode_buttons["all"].invoke()
        u.limit_vars["rounds"].set("2")
        u.start_material()
        for cycle in range(2):
            if cycle:
                u.trigger_next_round_now()
            for full,strict,count in [(False,False,2),(False,True,1),(True,False,1)]:
                settings = u.session.data["settings"]
                self.assertEqual((settings["all_videos"],settings["strict_rank"]),(full,strict))
                if strict:
                    self.assertEqual(settings["rank_count"],"170")
                self.finish(*(["测试完成"]*count))
        self.assertEqual(u.dispatch.call_count,6)

    def test_whole_queue_and_limit(self):
        u = self.u
        u.limit_vars["rounds"].set("2")
        u.start_button.invoke()
        self.assertEqual(u.round_ids,["101","102"])
        self.assertEqual(u.session.data["settings"]["budget"],"3000")
        self.assertIn("批次 1",u.tree.set(u.rows["101"],"batch"))
        self.finish("已完成","待核实")
        self.assertEqual(u.round_ids,["201"])
        self.assertEqual(u.session.data["settings"]["duration"],"6")
        self.assertEqual(u.session.data["settings"]["budget"],"6000")
        self.finish("已完成")
        self.assertTrue(u.is_loop_waiting)
        self.assertGreater((u.next_run_at-datetime.now()).total_seconds(),3500)
        u.trigger_next_round_now()
        self.assertEqual(u.round_ids,["101"])
        self.assertEqual(u.loop_round,2)
        self.finish("已完成")
        self.finish("已完成")
        self.assertIsNone(u.batch_run)
        self.assertIsNone(u.timer)
        self.assertEqual(u.dispatch.call_count,4)

    def test_daily_wait_and_cancel(self):
        u = self.u
        u.schedule_mode.set(SCHEDULE_MODE_DAILY_TIMES)
        u.schedule_times_text.set("08:10,19:20")
        u.on_schedule_mode_changed()
        u.start_material()
        u.dispatch.assert_not_called()
        self.assertIn(u.next_run_at.strftime("%H:%M"), ["08:10","19:20"])
        u.trigger_next_round_now()
        self.finish("已完成","测试完成")
        self.finish("已完成")
        self.assertIn(u.next_run_at.strftime("%H:%M"), ["08:10","19:20"])
        u.stop()
        u.trigger_next_round_now()
        self.assertEqual(u.dispatch.call_count,2)

    def test_retry_in_place(self):
        u = self.u
        u.auto_retry_count.set("1")
        u.repeat_boost.set(False)
        u.start_material()
        session = u.session
        self.finish("失败","部分完成")
        self.assertTrue(u.retry_wait)
        u.root.after_cancel(u.timer)
        u.next_run_at = datetime.now()
        u.tick_countdown()
        self.assertEqual(u.round_ids,["101"])
        self.assertIs(u.session,session)
        self.finish("已完成")
        self.assertEqual(u.round_ids,["201"])
        self.finish("已完成")
        self.assertEqual(u.get_failed_or_skipped_accounts(),[])
        self.assertIsNone(u.batch_run)

    def test_copy_requires_distinct_accounts(self):
        u = self.u
        u.editor.add(True)
        with patch("tkinter.messagebox.showwarning") as warn:
            u.start_material()
            self.assertIn("重复",warn.call_args.args[1])
        u.dispatch.assert_not_called()

    def test_reopen_preview_only(self):
        u = self.u
        u.allow_submit.set(True)
        u.editor.flush()
        raw = (u.local/"batches.json").read_text(encoding="utf8")
        self.assertNotIn("submit",raw)
        self.assertNotIn("repeat",raw)
        v = App(self.root)
        self.assertEqual([g.budget for g in v.editor.groups],["3000","6000"])
        v.editor.switch(1)
        self.assertEqual(v.ids_text.get("1.0","end-1c"),"201")
        self.assertTrue(v.all_videos.get())
        self.assertFalse(v.allow_submit.get())
        self.assertFalse(v.repeat_boost.get())
        self.assertFalse(v.is_running)

    def test_confirmation_cancel(self):
        self.u.allow_submit.set(True)
        with patch("tkinter.messagebox.askyesno",return_value=False) as ask:
            self.u.start_material()
            self.assertIn("每轮",ask.call_args.args[1])
        self.u.dispatch.assert_not_called()
