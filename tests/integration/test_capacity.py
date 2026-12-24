import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from queue import Queue
from threading import Event
from unittest.mock import Mock, patch
from playwright.sync_api import sync_playwright

from src.browser.session import channels, launch_reason
from src.core.work_pool import parallel
from src.core.runner import OceanEngineRPA
from src.services.run_history import Round
from src.features.boost.account import BoostAccount
from src.features.boost.all_videos import AllVideos
from src.features.boost.task_capacity import (
    CapacityReached, EntryDisabled, at_capacity, check_entry, inspect_tasks,
)
from src.models.task import PendingSubmission, SkipAccount
from tests.regression.test_control_tasks import HTML


class CapacityTests(unittest.TestCase):
    def test_full_preview_breaks_failure_streak_without_refresh(self):
        r = OceanEngineRPA(Queue(), Event())
        r.open_browser = Mock()
        r.page = Mock()
        r.close_completed = Mock()
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1})
        job._open_picker = Mock(side_effect=CapacityReached("已有10/10个素材起量任务"))
        job.reload_project_list = Mock()
        r.process_account = lambda *_: job.run("300", "24", True, False, False)
        with TemporaryDirectory() as tmp:
            r.session = Round(Path(tmp), ["123"], {}, {"failures": 2}, "material", "预览")
            r.session.failures = 1
            summary = r.run_worker("material", ["123"], ("300","24",False,True,False), False)
            self.assertEqual(summary["skipped_accounts"], ["123"])
            job.reload_project_list.assert_not_called()
            self.assertEqual(r.session.failures, 0)
            self.assertEqual(r.session.data["states"], {"123": "已跳过"})

    def test_project_quota_fraction(self):
        for text in ("当前项目下已有10/10个素材起量任务，暂不可新建",
                     "当前项目下已有 6 ／ 6 个素材起量任务，暂不可新建"):
            self.assertTrue(at_capacity(text), text)
        for text in ("当前项目下已有9/10个素材起量任务，暂不可新建",
                     "当前项目下已有0/0个素材起量任务，暂不可新建",
                     "当前项目下已有10/10个素材起量任务，暂不可新建，权限不足",
                     "已选10/10个素材", "当前项目下已有10/10个素材起量任务"):
            self.assertFalse(at_capacity(text), text)

    def test_explicit_signal_only(self):
        for msg in ("素材起量任务数已达上限", "项目已达到调控任务上限", "剩余可创建任务：0"):
            self.assertTrue(at_capacity(msg), msg)
        for msg in ("调控中10个", "每日任务上限为10个", "任务预算已达上限", "任务数未达上限",
                    "无权限", "任务达到上限后将不可创建", "仅剩1个任务", "素材数量达到上限"):
            self.assertFalse(at_capacity(msg), msg)

    def test_channel_follows_login(self):
        self.assertEqual(next(channels(False, "chrome")), ("chrome", {"channel": "chrome"}))
        self.assertIn("锁冲突",launch_reason(Exception("closed\nProcessSingleton")))

    def test_cancel_during_launch(self):
        stop, events, master = Event(), Queue(), Mock()
        master.open_browser.side_effect = lambda _: stop.set()
        result = parallel("material", ["123","456"], (), 2, False, Mock(return_value=master),
                          stop=stop, events=events, template=None, workers=[])
        self.assertEqual((result["fail"],result["stopped"]),(0,2))
        master.page.goto.assert_not_called()
        self.assertNotIn("启动失败",str(list(events.queue)))

    def test_delayed_success(self):
        job = BoostAccount()
        job.check_stop = Mock()
        job.get_visible_submit_message = Mock(side_effect=["","", "任务创建成功"])
        with patch("src.features.boost.account.time") as clock:
            clock.time.side_effect = [0,1,9,15,21]
            self.assertEqual(job.wait_for_submit_result(reconcile=True),"success")

    def test_first_project_full_continue_next(self):
        job = AllVideos(Mock(), "123")
        job.r.stop_event.is_set.return_value = False
        job.projects = Mock(return_value={"11":1,"22":1})
        job.open_picker = Mock(side_effect=CapacityReached("任务数已达上限"))
        with self.assertRaisesRegex(SkipAccount, "已达任务上限"):
            job.run("300", "24", True, True, False)
        self.assertEqual(job.open_picker.call_count,2)

    @patch("src.features.boost.all_videos.confirm_submission",return_value="创建成功")
    @patch("src.features.boost.all_videos.capture_task",return_value=Mock(project="11"))
    def test_10_is_not_fixed_limit(self, capture, confirmed):
        for count in (6,10,12):
            job = AllVideos(Mock(), "123")
            job.r.stop_event.is_set.return_value = False
            job.projects = Mock(return_value={"11":1})
            picker = Mock(total=1300)
            pages = [{str(i*100+j):True for j in range(100)} for i in range(13)]
            picker.snapshot.return_value = pages
            picker.add.side_effect = lambda group, _: set.union(*group.values())
            picker.flow.finish.return_value = True
            job.open_picker = Mock(side_effect=[picker]*count+[CapacityReached("任务数已达上限")])
            self.assertTrue(job.run("300","24",True,True,False))
            self.assertEqual(job.done,count)
            self.assertEqual(job.videos,count*100)
            self.assertEqual(picker.flow.finish.call_count,count)
            self.assertIn("剩余未执行",job.r.status.call_args.kwargs["note"])

    def test_transient_disabled_or_timeout(self):
        for error in (EntryDisabled("请稍后"),AssertionError("等待列表超时")):
            job = AllVideos(Mock(), "123")
            job.reload_project_list = Mock()
            job._open_picker = Mock(side_effect=[error, "ready"])
            self.assertEqual(job.open_picker("11", 1),"ready")
            job.reload_project_list.assert_called_once()

    def test_do_not_retry_after_click(self):
        job = AllVideos(Mock(), "123")
        job._open_picker = Mock(side_effect=PendingSubmission("结果不明"))
        with self.assertRaises(PendingSubmission):
            job.open_picker("11",1)
        job._open_picker.assert_called_once()


class OfflineCapacity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome",headless=True)
        cls.addClassCleanup(cls.browser.close)

    def test_disabled_tooltips(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content('<button disabled title="本项目起量任务数已达上限">素材起量</button>')
        with self.assertRaisesRegex(CapacityReached,"本项目"):
            check_entry(page,page.locator("button"),"素材起量")
        page.set_content('<div aria-disabled="true" title="当前项目下已有10/10个素材起量任务，暂不可新建"><span>新建任务</span></div>')
        with self.assertRaisesRegex(CapacityReached,"10/10"):
            check_entry(page,page.locator("span"),"新建任务")
        page.set_content('<div aria-disabled="true" title="无权限"><span>新建任务</span></div>')
        with self.assertRaisesRegex(EntryDisabled,"无权限"):
            check_entry(page,page.locator("span"),"新建任务")

    def test_count_all_pages_and_release_tab(self):
        ctx = self.browser.new_context(offline=True)
        self.addCleanup(ctx.close)
        ctx.route("**/*",lambda route:route.fulfill(status=200,content_type="text/html",body=HTML))
        page = ctx.new_page()
        job = AllVideos(Mock(page=page),"123")
        page.goto(job.url)
        self.assertEqual(inspect_tasks(job,"111"),2)
        self.assertEqual(ctx.pages,[page])
        self.assertFalse(page.locator("#panel").is_visible())

    def test_aria_marker(self):
        from src.features.boost.video_picker import turn
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content("""<ul><li aria-current="page">1</li><li class="ovui-page-turner__item"
            onclick="this.previousElementSibling.removeAttribute('aria-current');this.setAttribute('aria-current','page')">2</li></ul>""")
        turn(page.locator("ul"),2)
        self.assertEqual(page.locator('[aria-current="page"]').inner_text(),"2")
