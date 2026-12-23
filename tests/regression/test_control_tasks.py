import unittest
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from src.features.control.control_tasks import ControlTasks, MODES, PendingSubmission, targets
from src.ui.app import App
from tests.ui_case import isolated_app
from tkinter import Tk


HTML = """
<meta charset="utf-8">
<table class="ovui-table"><thead><tr><th>项目名称</th></tr></thead>
<tbody><tr class="ovui-tr"><td></td><td></td><td>ID：111
<button class="oc-promotion-product-adinfo-name" onclick="panel.hidden=false">项目一</button></td></tr>
<tr class="ovui-tr"><td></td><td></td><td>ID：222
<button class="oc-promotion-product-adinfo-name" onclick="throw Error()">项目二</button></td></tr></tbody></table>
<div hidden class="ovui-drawer" id="panel">项目ID：111
<button onclick="render()">调控</button><div id="data"></div></div>
<div hidden class="ovui-modal" id="modal">确定要删除吗？<span id="promptText"></span>
<button onclick="removeBatch()">确定</button></div>
<script>
let items=[['11','调控中'],['12','已完成'],['13','调控中'],['14','已完成'],['15','已完成',true]];
let selected=[],removed=[],pos=0,offset=0,wrong=false;
function render(){
    selected=[];
    data.innerHTML='<div id="toolbar"></div><table><thead><tr><th></th><th>任务名称</th><th>操作</th><th>任务状态</th><th>调控预算</th></tr></thead><tbody>'+
    items.slice(pos,pos+2).map(([id,state,disabled])=>'<tr><td><label class="ovui-checkbox"><input type="checkbox" '+(disabled?'disabled':'')+' onchange="pick()"></label></td><td>ID: '+id+'</td><td>删除</td><td>'+state+'</td><td>100</td></tr>').join('')+
    '</tbody></table><ul class="ovui-pagination">共 '+items.length+' 条记录'+
    Array.from({length:Math.ceil(items.length/2)},(_,i)=>'<li class="ovui-page-turner__item '+(pos==i*2?'ovui-page-turner__item--active':'')+'" onclick="pos='+i*2+';render()">'+(i+1)+'</li>').join('')+
    '<li class="ovui-page-turner__item" onclick="pos+=2;render()"><span class="ovui-page-turner__next-icon">下页</span></li></ul>';
}
function pick(){
    selected=[...document.querySelectorAll('input:checked')].map(c=>c.closest('tr').cells[1].innerText.slice(4));
    document.getElementById('toolbar').innerHTML='已选'+selected.length+'个 <button onclick="ask()">删除</button>';
}
function ask(){
    modal.hidden=false;
    promptText.innerText='所选的'+(selected.length+offset)+(wrong?'个项目':'个素材起量任务');
}
function removeBatch(){
    removed.push(...selected);
    items=items.filter(([id])=>!selected.includes(id));
    pos=0;modal.hidden=true;render()
}
</script>
"""


class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.page = self.browser.new_page()
        page.set_default_timeout(2000)
        self.addCleanup(page.close)
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=HTML))
        page.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
        self.t = ControlTasks(page, "123", lambda: None, lambda _: None)
        self.t.open_first()
        self.assertEqual(self.t.project, "111")

    def test_preview(self):
        self.assertEqual([self.t.execute(m) for m in MODES], [2, 2, 4])
        self.assertEqual(self.page.evaluate("removed"), [])
        self.assertEqual(self.page.locator("input:checked").count(), 0)

    def test_completed_only(self):
        self.assertEqual(self.t.execute(MODES[0], True), 2)
        self.assertEqual(self.page.evaluate("removed"), ["12", "14"])

    def test_running_only(self):
        self.assertEqual(self.t.execute(MODES[1], True), 2)
        self.assertEqual(self.page.evaluate("removed"), ["11", "13"])

    def test_all_repagination(self):
        self.assertEqual(self.t.execute(MODES[2], True), 4)
        self.assertEqual(self.page.evaluate("items.map(x=>x[0])"), ["15"])

    def test_empty(self):
        self.page.evaluate("items=[];render()")
        self.assertEqual(self.t.execute(MODES[2], True), 0)

    def test_invalid_dialog(self):
        self.page.evaluate("offset=1")
        with self.assertRaisesRegex(RuntimeError,"确认框"):
            self.t.execute(MODES[0], True)
        self.assertEqual(self.page.evaluate("removed"), [])

    def test_wrong_type(self):
        self.page.evaluate("wrong=true")
        with self.assertRaisesRegex(RuntimeError,"确认框"):
            self.t.execute(MODES[0], True)
        self.assertEqual(self.page.evaluate("removed"), [])

    def test_status_change(self):
        before = self.t.scan()
        self.page.evaluate("items[1][1]='调控中';pos=0;render()")
        with self.assertRaisesRegex(RuntimeError,"变化"):
            self.t.select_batch(MODES[0],before,targets(before, MODES[0]))
        self.assertEqual(self.page.evaluate("removed"), [])

    def test_mismatched_account(self):
        self.t.account = "987"
        with self.assertRaises(RuntimeError):
            self.t.execute(MODES[2], True)

    def test_no_retry_after_unexpected_change(self):
        self.page.evaluate("const run=removeBatch; removeBatch=()=>{run();items[0][0]='99';render()}; void 0")
        with self.assertRaises(PendingSubmission):
            self.t.execute(MODES[2], True)
        self.assertEqual(self.page.evaluate("removed"), ["11","12"])


class DispatchTests(unittest.TestCase):
    def test_cancel_and_reset(self):
        root = Tk()
        self.addCleanup(root.destroy)
        ui = isolated_app(self, root)
        for callback in root.tk.call("after", "info"):
            root.after_cancel(callback)
        ui.ids_text.insert("1.0","123")
        self.assertEqual(ui.task_filter.get(), MODES[0])
        self.assertFalse(ui.confirm_tasks.get())
        ui.confirm_tasks.set(True)
        with patch("tkinter.messagebox.askyesno", return_value=False):
            ui.start_controls()
        self.assertIsNone(ui.worker)
        self.assertFalse(ui.confirm_tasks.get())
        ui.task_filter.set(MODES[1])
        with patch("threading.Thread") as thread:
            ui.start_controls()
            args = thread.call_args.kwargs["args"]
            if args[0] == "controls":
                args = ui.parallel_task_args("controls",args[2])
            self.assertEqual(args[-2:], (MODES[1],False))
