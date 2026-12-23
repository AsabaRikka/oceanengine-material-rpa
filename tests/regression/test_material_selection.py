import threading
import unittest
import queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.features.material.material_selection import MaterialSelector, problem_reasons
from src.ui.app import App
from src.core.runner import OceanEngineRPA


class ProblemReasonTests(unittest.TestCase):
    def test_duplicate(self):
        self.assertEqual(problem_reasons('投放中', '重复投放'), ['重复投放'])

    def test_rejected_with_prefix(self):
        self.assertEqual(problem_reasons('未投放\n审核不通过\n查看建议', ''), ['审核不通过'])

    def test_rejected_with_spaces(self):
        self.assertEqual(problem_reasons('审 核 不 通 过', ''), ['审核不通过'])

    def test_reasons_overlap(self):
        self.assertEqual(problem_reasons('审核不通过', '重复投放'), ['重复投放', '审核不通过'])

    def test_other_statuses_not_selected(self):
        for status in ['审核中', '审核通过', '已暂停', '未投放', '投放中']:
            with self.subTest(status=status):
                self.assertEqual(problem_reasons(status, '优化建议'), [])

    def test_does_not_match_wrong_column(self):
        self.assertEqual(problem_reasons('重复投放', '审核不通过'), [])

    def test_stop_before_page_access(self):
        stop = threading.Event()
        stop.set()
        selector = MaterialSelector(None, stop, lambda _: None)
        with self.assertRaisesRegex(RuntimeError, '用户停止'):
            selector.select_all_pages()

    def test_unconfirmed_delete_does_not_access_page(self):
        selector = MaterialSelector(None, threading.Event(), lambda _: None)
        self.assertEqual(selector.delete_selected({'materials': {'1': []}}, confirmed=False), 0)

    def test_empty_delete_does_not_access_page(self):
        selector = MaterialSelector(None, threading.Event(), lambda _: None)
        self.assertEqual(selector.delete_selected({'materials': {}}, confirmed=True), 0)

    def test_delete_rejects_extra_selected_material(self):
        rows = {'1': self.row(True), '2': self.row(True)}
        with self.assertRaisesRegex(RuntimeError, '名单不一致'):
            MaterialSelector.validate_delete_selection({'1'}, rows)

    def test_delete_rejects_missing_selection(self):
        with self.assertRaisesRegex(RuntimeError, '名单不一致'):
            MaterialSelector.validate_delete_selection({'1'}, {'1': self.row(False)})

    def test_delete_rejects_normal_or_disabled(self):
        for row in [dict(self.row(True), status='投放中'), dict(self.row(True), disabled=True)]:
            with self.assertRaisesRegex(RuntimeError, '状态变化或不可删除'):
                MaterialSelector.validate_delete_selection({'1'}, {'1': row})

    def test_delete_accepts_only_matching_selection(self):
        MaterialSelector.validate_delete_selection({'1'}, {'1': self.row(True), '2': self.row(False)})

    def test_parallel_cleanup_arguments(self):
        self.assertEqual(App.parallel_task_args(None, 'select_materials', (['1', '2'], True, False)), (False,))
        self.assertEqual(App.parallel_task_args(None, 'select_materials', (['1', '2'], False, True)), (True,))

    def test_parallel_cleanup_dispatch_and_summary(self):
        barrier = threading.Barrier(2)
        calls = []

        class FakeRPA(OceanEngineRPA):
            def open_browser(self, use_system_chrome):
                self.page = Mock()
                self.context = Mock()

            def cleanup_browser(self):
                pass

            def open_and_wait_for_interactive_manage_page(self, account_id):
                pass

            def process_select_materials_account(self, account_id, confirm_delete=False):
                barrier.wait(timeout=5)
                calls.append((account_id, confirm_delete, self.active_seq))
                self.status(account_id, '已完成')

        host = SimpleNamespace(ui_queue=queue.Queue(), stop_event=threading.Event(), current_rpas=[])
        host.parallel_task_args = lambda kind, args: App.parallel_task_args(host, kind, args)
        host.append_parallel_log = lambda summary: None
        ids = ['1', '2', '3', '4']
        with patch('src.ui.controllers.dispatch.OceanEngineRPA', FakeRPA):
            App.run_parallel_task(host, 'select_materials', ids, (ids, False, True), 2, False)
        self.assertEqual(sorted(calls), [(key, True, int(key)) for key in ids])
        events = list(host.ui_queue.queue)
        summary = next(payload for kind, payload in events if kind == 'summary')
        self.assertEqual(summary['success'], 4)
        self.assertEqual(summary['fail'], 0)
        self.assertEqual(sum(kind == 'finished' for kind, _ in events), 1)

    def deletion_mocks(self, text):
        stop = threading.Event()
        page, drawer, dialog = Mock(), Mock(), Mock()
        page.locator.return_value.filter.return_value = dialog
        drawer.inner_text.return_value = '已选1个'
        dialog.inner_text.return_value = text
        selector = MaterialSelector(page, stop, lambda _: None)
        selector.drawer = lambda: drawer
        selector.scan_all_pages = lambda: {'1': self.row(True)}
        selection = {'materials': {'1': ['审核不通过']}, 'all_ids': ['1']}
        return selector, stop, drawer, dialog, selection

    def test_cancel_on_dialog_count_mismatch(self):
        selector, _, _, dialog, selection = self.deletion_mocks('你确定要删除所选的2个素材吗？')
        with self.assertRaisesRegex(RuntimeError, '弹窗的素材数量不一致'):
            selector.delete_selected(selection, confirmed=True)
        dialog.get_by_role.assert_called_once_with('button', name='取消', exact=True)

    def test_stop_before_final_confirmation(self):
        selector, stop, drawer, dialog, selection = self.deletion_mocks('你确定要删除所选的1个素材吗？')
        drawer.get_by_text.return_value.click.side_effect = lambda **_: stop.set()
        with self.assertRaisesRegex(RuntimeError, '用户停止'):
            selector.delete_selected(selection, confirmed=True)
        dialog.get_by_role.assert_not_called()

    def test_confirmation_click_completes_without_post_checks(self):
        selector, _, _, dialog, selection = self.deletion_mocks('你确定要删除所选的1个素材吗？')
        normal = dict(self.row(False), status='投放中')
        selection['all_ids'] = ['1', '2']
        selector.scan_all_pages = Mock(return_value={'1': self.row(True), '2': normal})
        self.assertEqual(selector.delete_selected(selection, confirmed=True), 1)
        selector.scan_all_pages.assert_called_once()
        dialog.get_by_role.assert_called_once_with('button', name='确定', exact=True)
        dialog.get_by_role.return_value.click.assert_called_once_with(timeout=3000)
        selector.page.reload.assert_not_called()
        selector.page.close.assert_not_called()

    def test_unrelated_list_changes_do_not_block_delete(self):
        normal = dict(self.row(False), status='投放中')
        cases = [
            (['1'], {'1': self.row(True), '2': normal}),
            (['1', '2'], {'1': self.row(True)}),
            (['1', '2'], {'1': self.row(True), '3': normal}),
            (['1', '2'], {'2': normal, '1': self.row(True)}),
        ]
        for original_ids, current_rows in cases:
            with self.subTest(original=original_ids, current=list(current_rows)):
                selector, _, _, dialog, selection = self.deletion_mocks('你确定要删除所选的1个素材吗？')
                selection['all_ids'] = original_ids
                selector.scan_all_pages = Mock(return_value=current_rows)
                self.assertEqual(selector.delete_selected(selection, confirmed=True), 1)
                dialog.get_by_role.assert_called_once_with('button', name='确定', exact=True)
                selector.scan_all_pages.assert_called_once()
                selector.page.reload.assert_not_called()

    def test_target_changes_still_block_before_delete_click(self):
        cases = [
            {},
            {'1': self.row(False)},
            {'1': self.row(True), '2': self.row(True)},
            {'1': dict(self.row(True), status='投放中')},
            {'1': dict(self.row(True), disabled=True)},
        ]
        for current_rows in cases:
            with self.subTest(rows=current_rows):
                selector, _, drawer, dialog, selection = self.deletion_mocks('你确定要删除所选的1个素材吗？')
                selector.scan_all_pages = Mock(return_value=current_rows)
                with self.assertRaisesRegex(RuntimeError, '删除已阻止'):
                    selector.delete_selected(selection, confirmed=True)
                drawer.get_by_text.assert_not_called()
                dialog.get_by_role.assert_not_called()

    def test_account_with_no_problem_materials_reports_no_action(self):
        events = queue.Queue()
        rpa = OceanEngineRPA(events, threading.Event())
        rpa.context = Mock()
        rpa.open_and_wait_for_interactive_manage_page = Mock()
        page = rpa.context.new_page.return_value
        page.url = "https://ad.oceanengine.com/ad/web/std/manage?aadvid=1"
        table = page.locator.return_value.filter.return_value
        table.count.return_value = 1
        rows = table.locator.return_value.filter.return_value
        rows.count.return_value = 1
        rows.first.locator.return_value.nth.return_value.inner_text.return_value = '测试项目\nID：1'
        with patch('src.features.material.cleanup.MaterialSelector') as selector:
            selector.return_value.select_all_pages.return_value = {
                'selected': 0, 'duplicate': 0, 'rejected': 0, 'pages': 1, 'materials': {}, 'all_ids': []}
            selector.return_value.delete_selected.return_value = 0
            rpa.process_select_materials_account('1', confirm_delete=True)
        statuses = [payload for kind, payload in list(events.queue) if kind == 'status']
        self.assertEqual(statuses[-1]['step'], '没有问题素材，无需删除')
        self.assertEqual(statuses[-1]['note'], '未点击删除按钮')
        page.close.assert_not_called()

    @staticmethod
    def row(checked):
        return {'checked': checked, 'status': '审核不通过', 'diagnosis': '', 'disabled': False}


if __name__ == '__main__':
    unittest.main()
