import unittest
from unittest.mock import Mock, patch
from tkinter import Tk
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from src.browser.manage_page import ManagePage
from src.features.boost.all_videos import AllVideos
from src.features.boost.video_picker import VideoPageError, VideoPicker
from tests.ui_case import isolated_app


class LongTasks(unittest.TestCase):
    def job(self):
        job = AllVideos(Mock(), "123")
        job.page.url = job.url
        return job

    @patch("src.features.boost.all_videos.capture_task", return_value=Mock(project="11"))
    def test_stalled_selection_after_seven_batches(self, key):
        job = self.job()
        original, fresh = Mock(total=2100), Mock(total=2100)
        pages = [{str(i*100+j): True for j in range(100)} for i in range(21)]
        original.snapshot.return_value = pages
        original.add.side_effect = [set(p) for p in pages[:7]] + [PlaywrightTimeout("click")]
        fresh.add.side_effect = lambda group, _: set.union(*group.values())
        job.open_picker = Mock(side_effect=[original]*8+[fresh]*14)
        for picker in (original, fresh):
            picker.flow.finish.return_value = False
        job.run_project("11", 1, "300", "24", True, False, False)
        self.assertEqual([c.args[1] for picker in (original, fresh)
                          for c in picker.flow.finish.call_args_list], list(map(set, pages)))
        self.assertEqual(job.videos, 2100)

    def test_repeated_page_is_discarded_not_merged(self):
        job = self.job()
        job.stage, job.batch = "选择视频", "9/10"
        flow = Mock()
        flow.prepare.return_value = 1
        flow.rows.evaluate_all.return_value = [["x", True], ["x", True]]
        picker = VideoPicker(flow)
        new = job.open_picker = Mock()
        new.return_value.add.return_value = {"x"}
        with patch("src.features.boost.video_picker.expect"), patch(
                "src.features.boost.video_picker.time") as clock:
            clock.monotonic.side_effect = [0, 1, 2, 16]
            group, pages = {1: {"x"}}, [{"x": True}]
            recovered, result = job.read_or_select(picker, "11", 1, group, pages)
        self.assertIs(recovered, new.return_value)
        self.assertEqual(result, {"x"})
        new.return_value.add.assert_called_once_with(group, pages)
        self.assertIn("页内重复 1", job.r.log.call_args_list[0].args[0])
        flow.finish.assert_not_called()

    def test_recovery_stops_on_second_failure_or_account_change(self):
        job = self.job()
        job.stage = "扫描视频"
        picker = Mock()
        picker.snapshot.side_effect = VideoPageError("未刷新")
        job.open_picker = Mock(return_value=picker)
        with self.assertRaises(VideoPageError):
            job.read_or_select(picker, "11", 1)
        self.assertEqual(picker.snapshot.call_count, 2)
        job.page.url = job.url + "4"
        with self.assertRaisesRegex(RuntimeError, "目标账户不一致"):
            job.read_or_select(picker, "11", 1)
        job.open_picker.assert_called_once()

    def test_blank_manage_page_refreshes(self):
        runner = ManagePage()
        runner.log = runner.check_stop = Mock()
        runner.page = Mock(url=self.job().url)
        runner.page.context.pages = []
        runner.page.is_closed.return_value = False
        runner.page.get_by_text().filter().count.return_value = 0
        runner.close_activation_time_modal = Mock(return_value=False)
        runner.is_manage_page_loaded = lambda: runner.page.goto.called
        runner.is_page_still_loading = Mock(return_value=False)
        with patch("src.browser.manage_page.time") as clock:
            clock.time.side_effect = iter(range(1000))
            clock.sleep.side_effect = lambda n: None
            runner.open_and_wait_for_interactive_manage_page("123")
        runner.page.goto.assert_called_once()

    def test_export_after_log_rotation(self):
        root = Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui = isolated_app(self, root)
        ui.diag = Mock()
        ui.append_log("[诊断] 账户=1234567890123456 阶段=选择视频\n  at video_picker.py:79 in read")
        for i in range(3100):
            ui.append_log(f"第 {i} 批")
        path = ui.local / "long.txt"
        path.parent.mkdir(exist_ok=True, parents=True)
        with patch("src.ui.controllers.results.filedialog.asksaveasfilename",return_value=str(path)):
            ui.export_log()
            report = path.read_text("utf-8-sig")
            self.assertNotIn("1234567890123456", report)
            self.assertEqual(report.count("video_picker.py:79"), 1)
            ui.clear_log()
            ui.export_log()
            self.assertNotIn("video_picker.py:79", path.read_text("utf-8-sig"))
