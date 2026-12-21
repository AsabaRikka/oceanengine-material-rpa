import queue
import threading
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from all_videos import AllVideos, VideoPicker, batches
from boost_flow import PendingSubmission
from boost_result import ClickedOnly
from oceanengine_rpa_desktop import App, OceanEngineRPA, Tk


def pages(count, disabled=()):
    return [{str(i): i not in disabled for i in range(start, min(start+100, count))}
            for start in range(0, count, 100)]


class PlanTests(unittest.TestCase):
    def test_full_tail_and_gaps(self):
        for total, disabled, sizes in [(0, [], []), (100, [], [100]), (431, [], [100]*4+[31]),
                                       (431, range(0, 240, 10), [100]*4+[7]),
                                       (201, range(1, 200), [2]), (100, range(100), [])]:
            plan = list(batches(pages(total, disabled)))
            groups = [set.union(*batch.values()) for batch in plan]
            self.assertEqual(list(map(len, groups)), sizes)
            self.assertEqual(set().union(*groups), {str(i) for i in range(total) if i not in disabled})

    def test_duplicates_rejected(self):
        with self.assertRaises(RuntimeError):
            list(batches([{"1": True}, {"1": True}]))

    def test_two_projects_separate_budgets(self):
        r = OceanEngineRPA(queue.Queue(), threading.Event())
        r.page = Mock()
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1, "22": 2})
        picks = []
        def open_picker(project, number):
            picker = Mock()
            picker.total = 101
            picker.snapshot.return_value = pages(101)
            picker.add.side_effect = lambda group, _: set.union(*group.values())
            picker.flow.project = project
            picker.flow.finish.return_value = False
            picks.append(picker)
            return picker
        job.open_picker = open_picker
        with patch("all_videos.capture_task", side_effect=lambda flow, *_: Mock(project=flow.project)):
            job.run("6000", "24", True, False, False)
        self.assertEqual((job.done, job.videos), (4, 202))
        for picker in picks:
            picker.flow.fill.assert_called_once_with("6000", "24", True)
            self.assertFalse(picker.flow.finish.call_args.args[-1])

    def test_partial_failure_does_not_retry_account(self):
        r = OceanEngineRPA(queue.Queue(), threading.Event())
        r.page = Mock()
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1})
        picker = Mock(total=101)
        picker.snapshot.return_value = pages(101)
        picker.add.return_value = set(map(str,range(100)))
        picker.flow.finish.return_value = True
        job.open_picker = Mock(side_effect=[picker,RuntimeError("入口异常")])
        with patch("all_videos.capture_task", return_value=Mock(project="11")), patch(
                "all_videos.confirm_submission",return_value="创建成功") as submit:
            with self.assertRaises(PendingSubmission):
                job.run("6000", "24", True, True, False)
            submit.assert_called_once()
            self.assertEqual(job.done,1)

    def test_closed_unverified_not_repeated(self):
        r = OceanEngineRPA(queue.Queue(), threading.Event())
        r.page = Mock()
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1})
        picker = Mock(total=101)
        picker.snapshot.return_value = pages(101)
        picker.add.side_effect = lambda group, _: set.union(*group.values())
        picker.flow.finish.return_value = True
        picker.flow.form.is_visible.return_value = False
        job.open_picker = Mock(return_value=picker)
        with patch("all_videos.capture_task", return_value=Mock(project="11")), patch(
                "all_videos.confirm_submission",side_effect=ClickedOnly("已点击")) as submit:
            with self.assertRaises(PendingSubmission):
                job.run("6000", "24", True, True, False)
            self.assertEqual(submit.call_count,2)
            self.assertEqual((job.videos,job.uncertain),(101,2))


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def test_projects(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.route("**/*",lambda route:route.fulfill(content_type="text/html",body="""
        <meta charset="utf-8">
        <table class="ovui-table"><tbody id="rs"></tbody></table>
        <ul class="ovui-pagination">共 3 条记录
        <li class="ovui-page-turner__item ovui-page-turner__item--active">1</li>
        <li class="ovui-page-turner__item" onclick="nextPage(this)">2</li></ul>
        <script>
        function render(ids){rs.innerHTML=ids.map(i=>'<tr class="ovui-tr"><td></td><td></td><td class="oc-promotion-product-adinfo-name">ID：'+i+'</td></tr>').join('')}
        function nextPage(e){e.previousElementSibling.className='ovui-page-turner__item';e.classList.add('ovui-page-turner__item--active');render([33])}
        render([11,22])
        </script>"""))
        p.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
        self.assertEqual(AllVideos(Mock(page=p),"123").projects(), {"11":1,"22":1,"33":2})

    def test_invert_and_verify(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""<table><thead><tr><th onclick="document.querySelectorAll('tbody input').forEach(x=>x.checked=true)"><input type="checkbox"></th></tr></thead><tbody></tbody></table>
        <script>document.querySelector('tbody').innerHTML=[1,2,3,4].map(i=>'<tr><td onclick="this.firstChild.checked=!this.firstChild.checked"><input type="checkbox">ID:'+i+'</td></tr>').join('')</script>""")
        flow = Mock(page=p, table=p.locator("table"), rows=p.locator("tbody tr"))
        flow.prepare.return_value = 4
        flow.selected.side_effect=lambda:set(p.locator("tbody input:checked").evaluate_all("xs=>xs.map(x=>x.parentNode.innerText.split(':')[1])"))
        picker = VideoPicker(flow)
        items = dict.fromkeys("1234",True)
        picker.read = Mock(return_value=items)
        with patch("all_videos.confirm_in"),patch("all_videos.expect"):
            self.assertEqual(picker.add({1:set("234")},[items]),set("234"))
        flow.verify_added.assert_called_once_with(set("234"))


class InterfaceTests(unittest.TestCase):
    def test_opt_in(self):
        root = Tk()
        self.addCleanup(root.destroy)
        ui = App(root)
        for cb in root.tk.call("after","info"):
            root.after_cancel(cb)
        self.assertFalse(ui.all_videos.get())
        ui.all_videos.set(True)
        ui.update_video_mode()
        self.assertEqual(str(ui.range_box.cget("state")), "disabled")
        self.assertEqual(ui.start_button.cget("text"), "一键全量起量")
        ui.ids_text.insert("1.0","123")
        ui.allow_submit.set(True)
        with patch("oceanengine_rpa_desktop.messagebox.askyesno",return_value=False) as ask:
            ui.start_material()
            self.assertIn("每个任务单独",ask.call_args.args[1])
        self.assertIsNone(ui.worker)
        ui.allow_submit.set(False)
        with patch("oceanengine_rpa_desktop.threading.Thread"):
            ui.start_material()
        self.assertTrue(ui.current_rpa.all_videos)
