from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from src.models.batch import Batch, retry_groups, validate
from src.ui.controllers.account_batches import BatchRun
from src.services.diagnostics import Diagnostics
from src.ui.app import App
from tests.ui_case import isolated_app
from tkinter import Tk

A = Batch("一","101 102，101","3000","24","","今天",False,True,False)
B = Batch("二","201","6000","6","","本月",True,False,True)


class Rules(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(A.accounts(),["101","102"])
        self.assertEqual(retry_groups([A,B],["201"]),[B])

    def test_bad_input(self):
        for bad in [dict(raw="102"),dict(raw="1a"),dict(duration="25"),dict(budget="0"),
                    dict(start="24:01"),dict(raw=""),dict(name="")]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"第 2 批"):
                validate([A,replace(B,**bad)],datetime.now())

    def test_time(self):
        now=datetime(2027,2,1,14,3,43)
        self.assertEqual(replace(A,start="14:20").due(now),datetime(2027,2,1,14,20))
        self.assertEqual(replace(A,start="2027-02-02 09:01").due(now),datetime(2027,2,2,9,1))
        with self.assertRaises(ValueError):
            replace(A,start="14:02").due(now)


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Tk()
        root.withdraw()
        ui=self.ui=isolated_app(self, root)
        ui.local=Path(temp.name)
        ui.diag=Diagnostics(ui.local,"test")
        ui.dispatch=Mock()
        def close():
            ui.end_session()
            for timer in root.tk.call("after","info"):
                root.after_cancel(timer)
            root.destroy()
        self.addCleanup(close)

    def finish(self, status="测试完成"):
        ui=self.ui
        for account in ui.round_ids:
            ui.update_status(dict(account_id=account,status=status))
        ui.received_summary=True
        ui.apply_summary(dict(failed_accounts=ui.round_ids if status=="失败" else [],skipped_accounts=[]))
        ui.finish_round()

    def test_sequential(self):
        u=self.ui
        BatchRun(u,[A,B],False).begin()
        self.assertEqual(u.round_ids,["101","102"])
        self.assertEqual(u.session.data["settings"]["budget"],"3000")
        first=u.session.path
        self.finish("失败")
        self.assertEqual(u.round_ids,["201"])
        self.assertNotEqual(first,u.session.path)
        self.assertEqual(u.session.data["settings"]["duration"],"6")
        self.finish()
        self.assertIsNone(u.batch_run)
        self.assertEqual(u.get_failed_or_skipped_accounts(),["101","102"])
        self.assertEqual(u.budget.get(),"999999")
        with patch.object(u,"open_batches") as editor:
            u.retry_failed_or_skipped()
            editor.assert_called_once_with([replace(A,raw="101\n102")])

    def test_worker_args(self):
        u=self.ui
        del u.dispatch
        u.concurrency.set("1")
        with patch("threading.Thread") as thread:
            thread.return_value.is_alive.return_value=False
            BatchRun(u,[A,B],True).begin()
            self.assertEqual(thread.call_args.kwargs["args"],(["101","102"],"3000","24",False,True,True,False))
            self.finish("已完成")
            self.assertEqual(thread.call_args.kwargs["args"],(["201"],"6000","6",False,True,False,True))
            self.assertTrue(u.current_rpa.all_videos)
            self.assertEqual(u.current_rpa.spend_range,"本月")
            self.finish("已完成")
            self.assertIsNone(u.run_lock)

    def test_parallel_preview(self):
        u=self.ui
        del u.dispatch
        u.allow_submit.set(True)
        with patch("threading.Thread") as thread:
            thread.return_value.is_alive.return_value=False
            BatchRun(u,[A,B],False).begin()
            args=thread.call_args.kwargs["args"]
            self.assertEqual(args[1],["101","102"])
            self.assertEqual(u.parallel_task_args("material",args[2]),("3000","24",False,True,False))
            self.finish()
            args=thread.call_args.kwargs["args"]
            self.assertEqual(u.parallel_task_args("material",args[2]),("6000","6",False,False,True))
            self.finish()

    def test_wait_stop(self):
        u=self.ui
        stamp=(datetime.now()+timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        BatchRun(u,[replace(A,start=stamp),B],False).begin()
        self.assertTrue(u.is_loop_waiting)
        u.trigger_next_round_now()
        u.stop()
        u.dispatch.assert_not_called()
        self.assertIsNone(u.timer)
        self.assertEqual(set(u.status_by_account.values()),{"已取消"})

    def test_pause_after_first(self):
        u=self.ui
        run=BatchRun(u,[A,B],False)
        run.begin()
        u.toggle_pause()
        self.finish()
        self.assertTrue(u.is_loop_waiting)
        self.assertEqual(u.dispatch.call_count,1)
        u.root.after_cancel(u.timer)
        u.toggle_pause()
        run.wait()
        self.assertEqual(u.dispatch.call_count,2)
        self.finish()

    def test_interrupt(self):
        u=self.ui
        BatchRun(u,[A,B],False).begin()
        u.emergency_stop()
        self.finish("已停止")
        self.assertEqual(u.dispatch.call_count,1)
        self.assertEqual(u.status_by_account["201"],"已取消")

    def test_editor(self):
        u=self.ui
        u.ids_text.insert("1.0","101")
        d=u.open_batches()
        d.fields["budget"].set("250")
        d.add()
        d.ids.insert("1.0","201")
        d.fields["budget"].set("500")
        d.move(-1)
        self.assertEqual(d.groups[0].raw,"201")
        d.submit.set(True)
        with patch("src.ui.dialogs.batch_editor.messagebox.askyesno",return_value=False):
            d.start()
        u.dispatch.assert_not_called()
        d.close()
        d=u.open_batches()
        self.assertFalse(d.submit.get())
        self.assertEqual([g.budget for g in d.groups],["500","250"])
        d.start()
        self.assertEqual(u.session.mode,"预览")
        self.assertEqual(u.round_ids,["201"])
        self.finish()
        self.finish()
