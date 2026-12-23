import queue
import threading
import time
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from src.features.boost.boost_flow import BoostFlow
from src.features.boost.boost_result import ClickedOnly, TaskKey, PendingSubmission, SubmissionReview, match_task, confirm_submission
from src.ui.app import App
from tests.ui_case import isolated_app
from src.core.runner import OceanEngineRPA
from tkinter import Tk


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
        with patch("src.features.boost.boost_result.lookup", return_value=("1234", False)):
            self.assertIn("1234", confirm_submission(rpa, flow, self.key, set(), "24", True))
        flow.finish.assert_not_called()

    def test_optional_check_skips_final_lookup(self):
        flow = Mock()
        flow.controls.budget_guard.amount = "999999"
        rpa = runner()
        rpa.wait_for_submit_result = Mock(side_effect=["lookup", "lookup", "success", "rejected"])
        flow.form.is_visible.side_effect = [True, False]
        with patch("src.features.boost.boost_result.lookup") as lookup:
            args = (rpa, flow, self.key, {"12"}, "24", True)
            with self.assertRaises(ClickedOnly):
                confirm_submission(*args, verify_history=False)
            self.assertIn("流程完成", confirm_submission(*args, verify_history=False))
            self.assertIn("创建成功", confirm_submission(*args, verify_history=False))
            with self.assertRaisesRegex(PendingSubmission, "平台提示创建失败"):
                confirm_submission(*args, verify_history=False)
            lookup.assert_not_called()
            flow.finish.assert_not_called()

    def test_rejection_wins_over_closed_form(self):
        flow = Mock()
        flow.controls.budget_guard.poll.return_value = None
        flow.form.is_visible.return_value = False
        rpa = runner()
        rpa.get_visible_submit_message = Mock(return_value="任务创建失败")
        with self.assertRaisesRegex(PendingSubmission, "平台提示创建失败"):
            confirm_submission(rpa, flow, self.key, {"12"}, "24", True, verify_history=False)
        flow.finish.assert_not_called()

    def test_duplicate_prevention_stays_on(self):
        flow = Mock()
        guard = flow.controls.budget_guard
        guard.amount = "999999"
        rpa = runner()
        def lower(*args, **kwargs):
            guard.amount = "6000"
            return "lowered"
        rpa.wait_for_submit_result = lower
        with patch("src.features.boost.boost_result.lookup", return_value=("1234", True)) as lookup:
            result = confirm_submission(rpa, flow, self.key, {"12"}, "24", True, verify_history=False)
            lookup.assert_called_once()
            self.assertIn("1234", result)
            flow.finish.assert_not_called()

    def test_manual_check_is_optional(self):
        for enabled in (False, True):
            rpa, flow = runner(), Mock()
            rpa.open_material_scale_menu = Mock()
            rpa.find_new_task_menu_item = Mock()
            rpa.is_disabled_menu_item = Mock(return_value=False)
            flow.add_top_videos.return_value = {"12"}
            flow.finish.return_value = False
            with patch("src.features.boost.account.capture_task", return_value=self.key) as capture:
                rpa.run_boost_form(flow, "123", "999999", "24", False, True, enabled)
            self.assertEqual(capture.call_count, int(enabled))
            self.assertEqual(isinstance(rpa.budget_guards[0], SubmissionReview), enabled)

    def test_checkbox_default_and_dispatch(self):
        root = Tk()
        self.addCleanup(root.destroy)
        ui = isolated_app(self, root)
        root.update()
        def children(node):
            for child in node.winfo_children():
                yield child
                yield from children(child)
        checkbox = next(w for w in children(root) if w.winfo_class() == "TCheckbutton"
                        and "核对后台记录" in w.cget("text"))
        self.assertTrue(checkbox.winfo_ismapped())
        self.assertLessEqual(checkbox.winfo_x() + checkbox.winfo_width(), checkbox.master.winfo_width())
        self.assertFalse(ui.verify_history.get())
        ui.ids_text.insert("1.0", "123")
        for enabled in (False, True):
            if enabled:
                checkbox.invoke()
            self.assertFalse(ui.allow_submit.get())
            with patch("threading.Thread") as thread:
                ui.start_material()
            args = thread.call_args.kwargs["args"]
            if hasattr(ui, "parallel_task_args") and args[0] == "material":
                args = ui.parallel_task_args("material", args[2])
            self.assertIs(args[-1], enabled)
            ui.worker = None
            ui.end_session()  # 模拟线程不发 finished，需要解锁下一次编辑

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
            with patch("src.features.boost.boost_result.lookup", return_value=(None, complete)), self.assertRaises(PendingSubmission):
                confirm_submission(rpa, flow, self.key, set(), "24", True)
            flow.finish.assert_not_called()

    def test_late_manual_success_updates_correct_row(self):
        root = Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = isolated_app(self, root)
        ui.account_ids = ["123", "456"]
        ui.update_status({"account_id": "123", "status": "待核实", "seq": 1})
        ui.update_status({"account_id": "456", "status": "已完成", "seq": 2})
        self.assertIn("待核实 1", ui.progress_text.get())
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
        with patch("src.features.boost.boost_result.lookup", side_effect=[(None, True), ("1234", True)]) as lookup:
            self.assertFalse(review.poll())
            lookup.assert_not_called()
            self.assertFalse(review.poll())
            review.next_check = 0
            self.assertIsNone(review.poll())
            lookup.assert_called_with(flow.page, self.key, ["999999", "6000.00"])
        ui.drain_queue()
        self.assertEqual(ui.tree.item(ui.rows["123"], "values")[0:3], ("1", "123", "已完成"))
        self.assertIn("成功 2", ui.progress_text.get())
        self.assertNotIn("待核实", ui.progress_text.get())
        self.assertEqual(ui.get_failed_or_skipped_accounts(), [])
        flow.finish.assert_not_called()

    def test_parallel_elapsed_excludes_queue_and_freezes(self):
        root = Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = isolated_app(self, root)
        ui.account_ids = ["1", "2"]

        def send(account, status, at):
            ui.update_status(dict(account_id=account, status=status, event_time=at, elapsed="0.5s"))

        def elapsed(account):
            return ui.tree.set(ui.rows[account], "total_elapsed")

        send("1", "执行中", 10)
        send("2", "等待中", 10)
        self.assertEqual(elapsed("2"), "")
        send("2", "执行中", 70)
        send("1", "执行中", 71)
        with patch("time.monotonic", return_value=75):
            ui.refresh_elapsed()
        self.assertEqual((elapsed("1"), elapsed("2")), ("00:01:05", "00:00:05"))
        send("1", "已完成", 76)
        send("2", "失败", 3671)
        ui.refresh_elapsed()
        self.assertEqual((elapsed("1"), elapsed("2")), ("00:01:06", "01:00:01"))
        self.assertEqual(ui.tree.set(ui.rows["1"], "elapsed"), "0.5s")
        self.assertFalse(ui.account_starts)

    def test_closed_drawer_is_not_proof_of_success(self):
        flow = Mock()
        flow.page.is_closed.return_value = False
        flow.controls.budget_guard.poll.return_value = None
        rpa = runner()
        review = SubmissionReview(rpa, flow, self.key)
        with patch("src.features.boost.boost_result.lookup", return_value=(None, True)):
            self.assertFalse(review.poll())
            review.next_check = 0
            self.assertIsNone(review.poll())
        self.assertFalse(any(k == "status" for k, _ in rpa.ui_queue.queue))
        flow.finish.assert_not_called()


class RejectionTests(unittest.TestCase):
    def test_lookup_uses_project_name_without_hover_menu(self):
        from src.features.boost.boost_result import lookup
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, channel="chrome")
            try:
                page = browser.new_context().new_page()
                now = time.strftime("%Y-%m-%d %H:%M:%S")
                html = f"""
                <table><tbody><tr class="ovui-tr"><td>
                <button class="oc-promotion-product-adinfo-name" onclick="panel.hidden=false">项目</button>
                <div>ID: 456</div></td></tr></tbody></table>
                <div class="ovui-drawer" hidden id="panel">项目ID：456
                <button onclick="tasks.hidden=false">调控</button>
                <table id="tasks" hidden><thead><tr><th>任务名称</th><th>调控素材</th>
                <th>调控预算</th><th>任务状态</th><th>创建时间</th></tr></thead>
                <tbody><tr><td>测试任务<br>ID: 789</td><td>共100个素材</td>
                <td>300.00</td><td>调控中</td><td>{now}</td></tr></tbody></table>共1项</div>"""
                page.context.route("**/*", lambda route: route.fulfill(
                    content_type="text/html; charset=utf-8", body=html))
                key = TaskKey("123", "456", "测试任务", 100, time.time())
                self.assertEqual(lookup(page, key, ["300"]), ("789", True))
                self.assertEqual(page.context.pages, [page])
            finally:
                browser.close()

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
                with patch("src.features.boost.boost_result.lookup", side_effect=[(None, True), (None, True)]), \
                        self.assertRaises(PendingSubmission):
                    confirm_submission(rpa, flow, key, {"12"}, "24", True)
                self.assertEqual(page.evaluate("attempts"), ["999999", "6000.00"])
            finally:
                browser.close()
