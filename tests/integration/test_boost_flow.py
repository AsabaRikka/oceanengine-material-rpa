import queue
import threading
import unittest
from unittest.mock import Mock, patch

from src.features.boost.boost_flow import BoostFlow, parse_rows, validate_values, verify_account
from src.core.runner import OceanEngineRPA


class BoostTests(unittest.TestCase):
    def test_descending_ties_and_zero(self):
        rows = [("A 素材ID: 1", "1,200.00"), ("素材ID：2", "0"), ("素材ID: 3", "0.00")]
        self.assertEqual(list(parse_rows(rows)), ["1", "2", "3"])

    def test_invalid_rows(self):
        row = ("素材ID: 1", "1")
        for rows in ([], [row, row], [("A", "2")], [("素材ID: 2", "-")],
                     [row, ("素材ID: 2", "2")]):
            with self.subTest(rows=rows), self.assertRaises(RuntimeError):
                parse_rows(rows)
        with self.assertRaises(RuntimeError):
            parse_rows([row], previous_cost=0)

    def test_values(self):
        validate_values("999999", "24")
        validate_values("100", "0.5")
        for args in (("", "24"), ("NaN", "1"), ("0", "24"), ("123", "0.4"), ("5", "25")):
            with self.assertRaises(ValueError):
                validate_values(*args)

    def test_wrong_account(self):
        for url in ("https://ad.oceanengine.com/?aadvid=2", "https://example.org/?aadvid=1"):
            with self.assertRaises(RuntimeError):
                verify_account(url, "1")

    def test_selection_cross_page(self):
        flow = BoostFlow(Mock(), Mock(), Mock())
        flow.prepare = Mock(return_value=201)
        flow.read_page = Mock(side_effect=[{str(i): 0 for i in range(n, n+100)} for n in (0, 100)])
        first = {str(i) for i in range(74)}
        full = first | {str(i) for i in range(100, 126)}
        flow.selected = Mock(side_effect=[first, full, full])
        flow.verify_added = Mock()
        with patch("src.features.boost.boost_flow.expect"), patch("src.features.boost.boost_flow.confirm_in") as confirm:
            self.assertEqual(flow.add_top_videos(), full)
            confirm.assert_called_once_with(flow.picker)
            confirm.return_value.click.assert_called_once()
            flow.verify_added.assert_called_once_with(full)
            self.assertEqual(flow.read_page.call_count, 2)

    def test_empty_or_unexpected_selection(self):
        for chosen in (set(), {"2"}):
            flow = BoostFlow(Mock(), Mock(), Mock())
            flow.prepare = Mock(return_value=1)
            flow.read_page = Mock(return_value={"1": 1})
            flow.selected = Mock(return_value=chosen)
            with self.assertRaises(RuntimeError), patch("src.features.boost.boost_flow.confirm_in") as confirm:
                flow.add_top_videos()
            confirm.assert_not_called()

    def test_ranked_partial_page(self):
        flow = BoostFlow(Mock(), Mock(), Mock())
        old = set(map(str, range(99)))
        flow.selected = Mock(side_effect=[old, old | {"101"}])
        with patch("src.features.boost.boost_flow.expect"):
            flow.rows.nth.return_value.get_by_role.return_value.is_disabled.return_value = False
            chosen = flow.select_page({"100": 10, "101": 8, "102": 7}, old)
        self.assertEqual(chosen, old | {"101"})
        self.assertEqual(flow.rows.nth.call_count, 2)

    def test_final_button_dry_run_and_stop(self):
        flow = BoostFlow(Mock(url="https://ad.oceanengine.com/?aadvid=1"), Mock(), Mock())
        flow.verify_added, flow.verify_fields = Mock(), Mock()
        args = ("1", {"2"}, "999999", "24", True)
        with patch("src.features.boost.boost_flow.expect"), patch("src.features.boost.boost_flow.confirm_in") as confirm:
            self.assertFalse(flow.finish(*args, False))
            confirm.assert_called_once_with(flow.form)
            flow.check_stop.side_effect = [None, RuntimeError("停止")]
            with self.assertRaises(RuntimeError):
                flow.finish(*args, True)
            confirm.return_value.click.assert_not_called()

    def test_missing_success_message_never_counts_as_success(self):
        rpa = OceanEngineRPA(queue.Queue(), threading.Event())
        rpa.get_visible_submit_message = Mock(return_value="")
        with patch("time.time", side_effect=[0, 1, 31]), \
                patch("time.sleep"), self.assertRaisesRegex(RuntimeError, "待核实"):
            rpa.wait_for_submit_result()

    def test_explicit_result(self):
        rpa = OceanEngineRPA(queue.Queue(), threading.Event())
        rpa.get_visible_submit_message = Mock(side_effect=["任务创建成功", "任务创建失败"])
        rpa.wait_for_submit_result()
        with self.assertRaisesRegex(RuntimeError, "创建失败"):
            rpa.wait_for_submit_result()
