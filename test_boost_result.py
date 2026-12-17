import queue
import threading
import time
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from boost_flow import BoostFlow
from boost_result import TaskKey, PendingSubmission, SubmissionReview, match_task, confirm_submission
from oceanengine_rpa_desktop import App, OceanEngineRPA, Tk


def runner():
    return OceanEngineRPA(queue.Queue(), threading.Event())


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.key = TaskKey("123", "456", "测试任务", 100, time.time())
        self.row = {"任务名称": "测试任务\nID: 1234", "调控素材": "共100个素材", "任务状态": "调控中",
                    "调控预算": "999999.00", "创建时间": time.strftime("%Y-%m-%d %H:%M:%S")}

    def test_created_without_toast(self):
        self.assertEqual(match_task(self.key, [self.row], ["999999"]), "1234")
        flow = Mock()
        flow.controls.budget_guard.amount = "999999"
        flow.controls.budget_guard.poll.return_value = None
        rpa = runner()
        rpa.get_visible_submit_message = Mock(return_value="")
        with patch("boost_result.lookup", return_value=("1234", False)):
            self.assertIn("1234", confirm_submission(rpa, flow, self.key, set(), "24", True))
        flow.finish.assert_not_called()

    def test_conflicting_records(self):
        for change in ({"创建时间": "2020-01-01 00:00:00"}, {"调控素材": "共1个素材"},
                       {"任务状态": "创建失败"}, {"调控预算": "300"}):
            with self.assertRaises(PendingSubmission):
                match_task(self.key, [self.row | change], ["999999"])
        with self.assertRaises(PendingSubmission):
            match_task(self.key, [self.row, self.row], ["999999"])

    def test_unknown_excluded_from_retry(self):
        rpa = runner()
        rpa.open_browser = Mock()
        rpa.process_account = Mock(side_effect=PendingSubmission("待核实"))
        rpa.run(["123"], "999999", "24", True, True, True)
        summary = next(v for k, v in rpa.ui_queue.queue if k == "summary")
        self.assertEqual((summary["success"], summary["pending"], summary["fail"]), (0, 1, 0))
        self.assertFalse(summary["failed_accounts"] or summary["skipped_accounts"])

    def test_incomplete_or_unknown_never_retries(self):
        for outcome, complete in (("lookup", True), ("lowered", False)):
            flow = Mock()
            flow.controls.budget_guard.amount = "999999"
            rpa = runner()
            rpa.wait_for_submit_result = Mock(return_value=outcome)
            with patch("boost_result.lookup", return_value=(None, complete)), self.assertRaises(PendingSubmission):
                confirm_submission(rpa, flow, self.key, set(), "24", True)
            flow.finish.assert_not_called()

    def test_late_manual_success_updates_correct_row(self):
        root = Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = App(root)
        ui.account_ids = ["123", "456"]
        ui.update_status({"account_id": "123", "status": "待核实", "seq": 1})
        ui.update_status({"account_id": "456", "status": "已完成", "seq": 2})
        rpa = OceanEngineRPA(ui.ui_queue, ui.stop_event)
        rpa.active_seq, rpa.total_accounts = 1, 2
        flow = Mock()
        flow.page.is_closed.return_value = False
        guard = flow.controls.budget_guard
        guard.amount = "999999"
        guard.poll.side_effect = [False, None]
        review = SubmissionReview(rpa, flow, self.key)
        rpa.active_seq = 2
        guard.amount = "6000.00"
        with patch("boost_result.lookup", side_effect=[(None, True), ("1234", True)]) as lookup:
            self.assertFalse(review.poll())
            lookup.assert_not_called()
            self.assertFalse(review.poll())
            review.next_check = 0
            self.assertIsNone(review.poll())
            lookup.assert_called_with(flow.page, self.key, ["999999", "6000.00"])
        ui.drain_queue()
        self.assertEqual(ui.tree.item(ui.rows["123"], "values")[0:3], ("1", "123", "已完成"))
        self.assertIn("成功 2", ui.progress_text.get())
        self.assertIn("待核实 0", ui.progress_text.get())
        self.assertEqual(ui.get_failed_or_skipped_accounts(), [])
        flow.finish.assert_not_called()

    def test_closed_drawer_is_not_proof_of_success(self):
        flow = Mock()
        flow.page.is_closed.return_value = False
        flow.controls.budget_guard.poll.return_value = None
        rpa = runner()
        review = SubmissionReview(rpa, flow, self.key)
        with patch("boost_result.lookup", return_value=(None, True)):
            self.assertFalse(review.poll())
            review.next_check = 0
            self.assertIsNone(review.poll())
        self.assertFalse(any(k == "status" for k, _ in rpa.ui_queue.queue))
        flow.finish.assert_not_called()


class RejectionTests(unittest.TestCase):
    def test_stale_footer_and_one_correction(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, channel="chrome")
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body="""
                  <div class="ovui-drawer"><div class="ovui-drawer__header">新建素材起量调控任务</div>
                  <div>项目ID：456</div><div>已添加：1/100</div>
                  <div class="create-product-add-group-list"><span>ID: 12</span></div>
                  <div class="oc-row"><span>任务名称</span><textarea>测试任务</textarea></div>
                  <div class="oc-row"><span>起量日预算</span><input class="ovui-input" id="money"></div>
                  <div class="duration-control"><input placeholder="请选择天数"><input placeholder="请选择小时"></div>
                  <div class="exploration"><span>放量探索</span><button class="ovui-switch ovui-switch--checked">开</button></div>
                  <div class="oc-drawer-footer"><span id="err"></span>
                  <button onclick="attempts.push(money.value);err.innerText='[塔防游戏]行业的预算上限为6000.00'">确定</button>
                  </div></div><script>window.attempts=[]</script>"""))
                page.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
                rpa = runner()
                flow = BoostFlow(page, rpa.check_stop, rpa.log)
                flow.fill("999999", "24", True)
                key = TaskKey("123", "456", "测试任务", 1, time.time())
                self.assertTrue(flow.finish("123", {"12"}, "999999", "24", True, True))
                rpa.get_visible_submit_message = Mock(side_effect=["", "创建失败"])
                with patch("boost_result.lookup", side_effect=[(None, True), (None, True)]), \
                        self.assertRaises(PendingSubmission):
                    confirm_submission(rpa, flow, key, {"12"}, "24", True)
                self.assertEqual(page.evaluate("attempts"), ["999999", "6000.00"])
            finally:
                browser.close()
