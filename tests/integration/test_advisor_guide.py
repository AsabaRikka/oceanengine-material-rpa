"""在本地 Chromium 页面验证 Advisor 遮挡，不请求广告平台。"""
import unittest
from unittest.mock import Mock

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from src.features.boost.boost_flow import BoostFlow


PAGE = """
<button onclick="this.textContent='已打开'">添加项目已选素材</button>
<div class="copilot-layout">
  <aside class="advisor-launch-guide" aria-label="Advisor 上线指引"
         style="position:fixed; inset:0; background:white">
    <button onclick="window.unwanted=true">立即体验</button>
    <button aria-label="关闭" onclick="this.parentNode.remove()">×</button>
  </aside>
</div>
"""


class AdvisorGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(headless=True, channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content(PAGE)
        self.target = self.page.get_by_text("添加项目已选素材", exact=True)
        self.flow = BoostFlow(self.page, Mock(), Mock())

    def test_reproduce_interception(self):
        with self.assertRaisesRegex(PlaywrightTimeoutError, "intercepts pointer events"):
            self.target.click(timeout=800)

    def test_close_guide_and_resume(self):
        with self.flow.handle_guides():
            self.target.click(timeout=2500)
        self.assertTrue(self.page.get_by_text("已打开").is_visible())
        self.assertEqual(self.page.locator("aside").count(), 0)
        self.assertFalse(self.page.evaluate("window.unwanted"))
        self.page.set_content(PAGE)
        with self.assertRaises(PlaywrightTimeoutError):
            self.target.click(timeout=500)

    def test_late_guide_without_close(self):
        self.page.set_content("<p>等待</p>")
        with self.flow.handle_guides():
            self.page.set_content(PAGE.replace('aria-label="关闭"', 'aria-label="其他"'))
            self.target.click(timeout=2500)
        self.assertFalse(self.page.evaluate("window.unwanted"))
        self.assertTrue(self.page.get_by_text("已打开").is_visible())

    def test_unrelated_dialog_still_blocks(self):
        self.page.set_content(PAGE.replace("Advisor 上线指引", "提交确认"))
        with self.flow.handle_guides(), self.assertRaises(PlaywrightTimeoutError):
            self.target.click(timeout=600)
        self.assertTrue(self.page.locator("aside").is_visible())
