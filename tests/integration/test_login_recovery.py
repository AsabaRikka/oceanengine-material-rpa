import unittest
from unittest.mock import Mock

from src.browser.login_recovery import LOGIN, LoginRecovery


TARGET = "https://ad.oceanengine.com/ad/web/std/manage?aadvid=123"
HOME = "https://business.oceanengine.com/ebp/home"
ERROR = "https://business.oceanengine.com/bp/api/common/transfer?appKey=0&scene=102"


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.page = Mock(url=ERROR)
        self.page.context.pages = [self.page, Mock(url=HOME)]
        self.page.get_by_text.return_value.count.return_value = 1
        self.recovery = LoginRecovery(self.page, TARGET, Mock())

    def test_failed_transfer_to_login_then_account(self):
        self.assertTrue(self.recovery.poll())
        self.assertEqual(self.page.goto.call_args.args[0], LOGIN)
        self.page.url = LOGIN
        self.assertTrue(self.recovery.poll())
        self.assertEqual(self.page.goto.call_count, 1)
        self.page.url = HOME
        self.assertTrue(self.recovery.poll())
        self.assertEqual(self.page.goto.call_args.args[0], TARGET)
        self.page.url = TARGET
        self.assertFalse(self.recovery.poll())
        self.assertEqual(self.page.goto.call_count, 2)

    def test_new_workbench_tab_only(self):
        self.page.url = LOGIN
        self.recovery.poll()
        self.page.goto.assert_not_called()
        self.page.context.pages.append(Mock(url=HOME))
        self.recovery.poll()
        self.assertEqual(self.page.goto.call_args.args[0], TARGET)

    def test_already_on_workbench(self):
        self.page.url = HOME
        self.recovery.poll()
        self.assertEqual(self.page.goto.call_args.args[0], TARGET)

    def test_no_redirect_loop(self):
        self.recovery.poll()
        with self.assertRaisesRegex(RuntimeError, "仍未识别"):
            self.recovery.poll()
        self.assertEqual(self.page.goto.call_count, 1)

    def test_normal_transfer_and_account_unchanged(self):
        self.page.get_by_text.return_value.count.return_value = 0
        self.assertTrue(self.recovery.poll())
        self.page.url = TARGET
        self.assertFalse(self.recovery.poll())
        self.page.goto.assert_not_called()

    def test_unrelated_host_is_not_login(self):
        self.page.url = ERROR.replace("oceanengine.com", "oceanengine.com.example.org")
        self.assertFalse(self.recovery.poll())
        self.page.goto.assert_not_called()
