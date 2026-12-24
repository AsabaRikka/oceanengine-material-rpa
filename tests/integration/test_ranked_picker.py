from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import Tk
from unittest import TestCase
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from src.features.boost.boost_flow import BoostFlow
from src.features.boost.ranked_picker import RankedPicker
from src.features.boost.video_picker import batches
from src.features.boost.all_videos import AllVideos
from src.models.batch import rank_limit
from src.services.run_history import Round
from src.services.batch_store import load
from tests.stress.stress_videos import HTML
from tests.ui_case import isolated_app


class RankingBrowserTests(TestCase):
    def test_auto_and_strict(self):
        today = date.today().isoformat()
        html = (HTML.replace("TOTAL","240").replace("DELAY","120")
                .replace("i%8===0","i%5===0")
                .replace('<div class=ovui-pagination>',f'<input placeholder="请选择开始日期" value="{today}">'
                         f'<input placeholder="请选择结束日期" value="{today}"><div class=ovui-pagination>')
                .replace('</th></tr>', '</th><th>素材</th><th><span>消耗(元)</span>'
                         '<i class="ovui-th__sorter-down--active" style="display:block;height:2px"></i></th></tr>')
                .replace("</td></tr>", "</td><td>'+(300-i)+'</td></tr>"))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(offline=True)
            def open_picker(limit):
                page.goto("about:blank")
                page.set_content(html)
                return RankedPicker(BoostFlow(page, lambda:None, lambda _:None), limit)
            for limit, end in [(100,100),(0,125),(137,137)]:
                picker = open_picker(limit)
                pages = picker.snapshot()
                plan = list(batches(pages))
                seen = set()
                for i, group in enumerate(plan):
                    if i:
                        picker = open_picker(limit)
                    selected = picker.add(group, pages)
                    self.assertFalse(seen & selected)
                    seen.update(selected)
                self.assertEqual(seen, {str(n) for n in range(1,end+1) if n%5})
            browser.close()


class RankingTests(TestCase):
    def test_multi_project_preview(self):
        r = Mock(all_videos=False, rank_limit=200, session=None)
        r.stop_event.is_set.return_value = False
        job = AllVideos(r, "1")
        job.projects = Mock(return_value={"11":1,"22":1,"33":2})
        def open_picker(project, number):
            picker = Mock(total=250)
            picker.flow.project = project
            picker.flow.finish.return_value = False
            picker.add.side_effect = lambda group, _: set.union(*group.values())
            picker.snapshot.return_value = self.snapshot(200, 200 if project=="22" else 30)
            return picker
        job.open_picker = Mock(side_effect=open_picker)
        with patch("src.features.boost.all_videos.capture_task",
                   side_effect=lambda flow,*_: Mock(project=flow.project)):
            job.run("300","24",True,False,False)
        self.assertEqual((job.done,job.videos,job.clicked),(4,340,0))
        self.assertEqual([c.args[0] for c in job.open_picker.call_args_list],["11","11","22","33","33"])

    def snapshot(self, limit, disabled):
        picker = RankedPicker.__new__(RankedPicker)
        picker.total, picker.limit, picker.flow = 250, limit, Mock()
        picker.read = lambda n,seen: {str(i):i>disabled for i in range(100*(n-1)+1,min(250,n*100)+1)}
        picker.flow.read_page.side_effect = lambda n,*_: {k:0 for k in picker.read(n,())}
        picker.pager = Mock()
        with patch("src.features.boost.ranked_picker.turn"):
            return picker.snapshot()

    def test_boundaries(self):
        for n,disabled,sizes in [(200,30,[100,70]),(100,100,[]),(50,20,[30]),(500,10,[100,100,40]),(0,200,[50])]:
            groups = batches(self.snapshot(n,disabled))
            self.assertEqual([sum(map(len,g.values())) for g in groups],sizes)
        for value in ("","-1","1.2","0","abc"):
            with self.assertRaises(ValueError):
                rank_limit(False,True,value)

    def test_legacy_history(self):
        with TemporaryDirectory() as tmp:
            old = Round(Path(tmp),["1"],{"all_videos":False},{},"material","提交")
            for _ in range(2):
                current = Round(Path(tmp),["1"],dict(all_videos=False,strict_rank=False,rank_count="100"),
                                {},"material","提交",old.path)
                self.assertTrue(current.legacy_single)

    def test_switch_save_scan(self):
        root = Tk()
        self.addCleanup(root.destroy)
        u = isolated_app(self,root)
        u.ids_text.insert("1.0","123")
        u.mode_buttons["strict"].invoke()
        u.rank_count.set("200")
        u.editor.add()
        u.mode_buttons["auto"].invoke()
        u.editor.switch(0)
        root.update()
        self.assertEqual(u.video_mode.get(),"strict")
        self.assertFalse(u.rank_entry.instate(["disabled"]))
        u.editor.flush()
        path = u.local/"batches.json"
        self.assertEqual([g.scope for g in load(path)],["前 200 · 不补位","前 100 · 自动补位"])
        template = u.snapshot_settings(True)
        u.apply_settings({"all_videos":True})
        self.assertEqual(u.video_mode.get(),"all")
        u.apply_settings(template)
        self.assertEqual(u.video_mode.get(),"strict")
        with patch("threading.Thread"):
            u.scan()
            self.assertEqual(u.current_rpa.rank_limit,200)
            self.assertEqual(u.session.mode,"扫描")
        for t in root.tk.call("after","info"):
            root.after_cancel(t)
