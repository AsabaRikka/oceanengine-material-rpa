import gc
import queue
import threading
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from src.features.boost.all_videos import AllVideos
from src.features.boost.entry_wait import EntryWaitError, wait_for_entry
from src.features.boost.video_picker import VideoPicker, batches
from src.features.boost.boost_flow import BoostFlow, PageSizeError, PendingSubmission
from src.ui.app import App
from src.core.runner import OceanEngineRPA
from tkinter import Tk


def pages(count, disabled=()):
    return [{str(i): i not in disabled for i in range(start, min(start+100, count))}
            for start in range(0, count, 100)]
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def test_page_number_updates_before_rows(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""
        <div class="ovui-pagination"><ul>
          <li class="ovui-page-turner__item ovui-page-turner__item--active">1</li>
          <li class="ovui-page-turner__item" onclick="change(this)">2</li>
        </ul></div><table><tbody id="data"></tbody></table>
        <script>
        function draw(start) {
          data.innerHTML=Array.from({length:100},(_,i)=>
            '<tr><td><input type="checkbox"></td><td>素材ID：'+(start+i)+'</td></tr>').join('')
        }
        function change(el) {
          el.previousElementSibling.classList.remove("ovui-page-turner__item--active")
          el.classList.add("ovui-page-turner__item--active")
          setTimeout(()=>draw(101),750)
        }
        draw(1)
        </script>""")
        flow = Mock(page=p, rows=p.locator("tbody tr"), picker=p.locator("body"))
        flow.prepare.return_value = 200
        self.assertEqual(VideoPicker(flow).read(2), {str(i): True for i in range(101, 201)})

    def test_selection_waits_for_exact_ids_even_when_count_matches(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""
        <div class="ovui-drawer"><div class="ovui-drawer__header">添加素材</div>
        <div class="table-cascader-right">
        <div class="oc-selected-panel-title-left">已选(1/100)</div><span id="chosen">ID: 12</span>
        </div></div><script>setTimeout(()=>chosen.innerText='ID: 123',650)</script>""")
        flow = BoostFlow(p, lambda:None, lambda _:None)
        self.assertEqual(flow.selected({"123"}), {"123"})
        with self.assertRaisesRegex(RuntimeError, "同步超时"):
            flow.selected({"12"})

    def test_menu_requires_second_hover(self):
        self.check_menu("", "", "if(++enters===2) menu.hidden=false", 2)

    def test_slow_entry_keeps_hover(self):
        self.check_menu('onmouseenter="if(++enters===1)setTimeout(()=>boost.hidden=false,3500)"',
                        'hidden id="boost"', 'menu.hidden=false', 1)

    def test_entry_diagnostics_and_stop(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content('<div class="custom-active-extra-row"><button hidden>素材起量</button></div>')
        extra = p.locator("div")
        entry = extra.get_by_role("button", name="素材起量", exact=True)
        with self.assertRaisesRegex(RuntimeError, "停止"):
            wait_for_entry(extra, entry, Mock(side_effect=[None, RuntimeError("停止")]), 6500)
        for script, reason in [("e=>e", "隐藏"), ("e=>e.replaceChildren()", "未找到"),
                               ("e=>e.className=''", "收起")]:
            extra.evaluate(script)
            with self.assertRaisesRegex(EntryWaitError, reason):
                wait_for_entry(extra, entry, Mock(), 50)

    def check_menu(self, row_event, attrs, button_event, expected):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
        <meta charset="utf-8"><table class="ovui-table"><tbody>
        <tr class="ovui-tr"><td></td><td></td><td class="oc-promotion-product-adinfo-name" %s>ID：11</td></tr>
        <tr class="custom-active-extra-row"><td colspan="3">
        <button %s onmouseenter="%s">素材起量</button></td></tr>
        </tbody></table><button hidden id="menu" onclick="clicks++">新建任务</button>
        <ul class="ovui-pagination"><li class="ovui-page-turner__item--active">1</li></ul>
        <script>var enters=0, clicks=0</script>""" % (row_event, attrs, button_event)))
        p.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
        with patch("src.features.boost.all_videos.BoostFlow") as flow, patch("src.features.boost.all_videos.VideoPicker") as picker:
            flow.return_value.form.inner_text.return_value = "项目ID：11"
            self.assertIs(AllVideos(Mock(page=p), "123").open_picker("11", 1), picker.return_value)
        self.assertEqual(p.evaluate("[enters, clicks]"), [expected, 1])

    def test_menu_recovers_after_reload_without_replaying_first_batch(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
        <meta charset="utf-8"><table class="ovui-table"><tbody>
        <tr class="ovui-tr"><td></td><td></td><td class="oc-promotion-product-adinfo-name">ID：11</td></tr>
        <tr class="custom-active-extra-row"><td colspan="3">
        <button onmouseenter="if(loads!==2) menu.hidden=false">素材起量</button></td></tr>
        </tbody></table><button hidden id="menu" onclick="sessionStorage.clicks=+(sessionStorage.clicks||0)+1">新建任务</button>
        <ul class="ovui-pagination"><li class="ovui-page-turner__item--active">1</li></ul>
        <script>const loads=+(sessionStorage.loads||0)+1; sessionStorage.loads=loads</script>"""))
        p.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
        r = Mock(page=p)
        job = AllVideos(r, "123")
        with patch("src.features.boost.all_videos.BoostFlow") as flow, patch("src.features.boost.all_videos.VideoPicker") as picker, patch(
                "src.features.boost.all_videos.capture_task", return_value=Mock(project="11")), patch(
                "src.features.boost.all_videos.confirm_submission", return_value="创建成功") as submit:
            flow.return_value.form.inner_text.return_value = "项目ID：11"
            pick = picker.return_value
            pick.total = 101
            pick.snapshot.return_value = pages(101)
            pick.add.side_effect = lambda group, _: set.union(*group.values())
            pick.flow.finish.return_value = True
            job.run_project("11", 1, "3000", "24", True, True, False)
        self.assertEqual(p.evaluate("[loads, +sessionStorage.clicks]"), [3, 2])
        self.assertEqual([c.args[3] for c in submit.call_args_list], [set(row) for row in pages(101)])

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

    def test_header_fills_only_planned_prefix(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""<table><thead><tr><th onclick="hits++"><input type=checkbox></th></tr></thead></table>
        <script>var hits=0</script>""")
        flow = Mock(page=p, table=p.locator("table"), rows=p.locator("tbody tr"))
        flow.prepare.return_value = 200
        data = pages(200, range(74, 100))
        picker = VideoPicker(flow)
        picker.read = Mock(side_effect=data)
        group = next(batches(data))
        planned = set.union(*group.values())
        flow.selected.side_effect = [set(group[1]), planned]
        with patch("src.features.boost.video_picker.confirm_in"), patch("src.features.boost.video_picker.expect"):
            self.assertEqual(picker.add(group, data), planned)
        self.assertEqual(p.evaluate("hits"), 2)
        self.assertEqual(len(planned), 100)
        picker.read = Mock(side_effect=data)
        flow.selected.side_effect = [set(group[1]), planned - {"100"} | {"199"}]
        with patch("src.features.boost.video_picker.confirm_in") as confirm, self.assertRaises(RuntimeError):
            picker.add(group, data)
        confirm.assert_not_called()

    def test_paginate_after_input_disappears(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""
        <div class=ovui-drawer><div class=ovui-drawer__header>新建素材起量调控任务</div>
        <span>已添加：0/100</span><button>添加项目已选素材</button></div>
        <div class=ovui-drawer><div class=ovui-drawer__header>添加素材</div>
        <div class=ovui-tabs__tab--active>视频</div><div class=table-cascader-right>已选(0/100)</div>
        <span>共 200 条记录</span><div class=ovui-pagination id=pager>
        <input value="10条/页" onclick="opt.hidden=false"></div>
        <button hidden id=opt onclick="refresh()">100条/页</button>
        <table class=table-container-main><tbody id=data></tbody></table></div>
        <script>function refresh(){
          pager.innerHTML='';opt.hidden=true;
          setTimeout(()=>{
            pager.innerHTML='<input value="100条/页">';
            data.innerHTML='<tr><td>1</td></tr>'.repeat(100)
          },5300)
        }</script>""")
        flow = BoostFlow(p, lambda:None, lambda _:None)
        self.assertEqual(flow.prepare(ranked=False), 200)

    def test_invert_and_verify(self):
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.set_content("""<table><thead><tr><th onclick="document.querySelectorAll('tbody input').forEach(x=>x.checked=true)"><input type="checkbox"></th></tr></thead><tbody></tbody></table>
        <script>document.querySelector('tbody').innerHTML=[1,2,3,4].map(i=>'<tr><td onclick="this.firstChild.checked=!this.firstChild.checked"><input type="checkbox">ID:'+i+'</td></tr>').join('')</script>""")
        flow = Mock(page=p, table=p.locator("table"), rows=p.locator("tbody tr"))
        flow.prepare.return_value = 4
        flow.selected.side_effect=lambda expected:set(p.locator("tbody input:checked").evaluate_all("xs=>xs.map(x=>x.parentNode.innerText.split(':')[1])"))
        picker = VideoPicker(flow)
        items = dict.fromkeys("1234",True)
        picker.read = Mock(return_value=items)
        with patch("src.features.boost.video_picker.confirm_in"),patch("src.features.boost.video_picker.expect"):
            self.assertEqual(picker.add({1:set("234")},[items]),set("234"))
        flow.verify_added.assert_called_once_with(set("234"))
