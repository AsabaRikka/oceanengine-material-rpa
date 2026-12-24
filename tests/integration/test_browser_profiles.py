"""用空白目录验证浏览器切换，不接触本机登录数据。"""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from src.browser import session
from src.core.runner import OceanEngineRPA


class ProfileTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.legacy = Path(folder.name) / "浏览器登录资料"
        self.enterContext(patch.object(session, "USER_DATA_DIR", self.legacy))
        self.enterContext(patch.dict(session._last_working, clear=True))

    def test_switch_and_restart(self):
        for system, expected in [(True, "chrome"), (False, "chromium"),
                                 (True, "chrome"), (False, "chromium")]:
            r = OceanEngineRPA(Queue(), Event())
            try:
                r.open_browser(system)
                self.assertEqual(r.login_channel, expected)
                r.context.set_offline(True)
                r.page.set_content('<button onclick="document.title=123">test</button>')
                r.page.get_by_role("button").click(timeout=3000)
                self.assertEqual(r.page.title(), "123")
            finally:
                r.cleanup_browser()
        self.assertTrue(self.legacy.is_dir())
        self.assertTrue(self.legacy.with_name("浏览器登录资料-Chromium").is_dir())

    def test_fallback_profiles_are_distinct(self):
        with patch.object(session, "sync_playwright") as start:
            launch = start.return_value.start.return_value.chromium.launch_persistent_context
            launch.side_effect = [RuntimeError("closed"), RuntimeError("closed"), Mock(pages=[Mock()])]
            r = OceanEngineRPA(Queue(), Event())
            try:
                r.open_browser(False)
                self.assertEqual(r.login_channel, "msedge")
                paths = [Path(c.args[0]) for c in launch.call_args_list]
                self.assertEqual(len(set(paths)), 3)
                self.assertEqual(paths[1], self.legacy)
            finally:
                r.cleanup_browser()

    def test_exit_code_without_browser_command_line(self):
        reason = session.launch_reason(Exception(
            "closed\n<launching> private-data\n<process did exit: exitCode=2147483651, signal=null>"))
        self.assertIn("2147483651", reason)
        self.assertNotIn("private-data", reason)
