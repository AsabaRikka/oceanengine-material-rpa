import gc
import queue
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from src.services.account_import import parse_file
from src.features.boost.boost_flow import PendingSubmission
from src.features.boost.boost_result import TaskKey
from src.ui.app import App
from tests.ui_case import isolated_app
from tkinter import Tk
from src.core.runner import OceanEngineRPA
from scripts.package_local import normalize
from src.services.run_history import Round, LIMITS, read, attach
from src.core.work_pool import Work
from src.services.diagnostics import Diagnostics


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.caps = dict.fromkeys(LIMITS,0)
        self.key = TaskKey("123","11","test",1,time.time())

    def new(self,path=None):
        return Round(self.root,["123"],{},self.caps,"material","提交",path)

    def test_changed_task_before_submit(self):
        from src.features.boost.boost_flow import BoostFlow
        flow = Mock(expected_task=self.key)
        with patch("src.features.boost.boost_result.capture_task",return_value=TaskKey("123","12","test",1,time.time())):
            with self.assertRaisesRegex(RuntimeError,"已变更"):
                BoostFlow.verify_task(flow,"123",{"1"})

    def test_atomic_budget(self):
        gc.collect()
        self.caps["budget"]=600
        job=self.new()
        def send(i):
            try:
                job.reserve(self.key,[str(i)],"300")
                return True
            except RuntimeError:
                return False
        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(send,range(40))),2)
        self.assertEqual(len(read(job.path)["batches"]),2)

    def test_daily_across_sessions(self):
        self.caps["daily"]=1
        self.new().reserve(self.key,["x"],100)
        with self.assertRaisesRegex(RuntimeError,"每日"):
            self.new().reserve(self.key,["y"],100)

    def test_resume(self):
        job=self.new()
        flow=Mock()
        done=attach(flow,Mock(session=job),self.key,{"1"})
        flow.before_submit(900)
        flow.before_submit(600)
        done("创建成功")
        self.assertEqual(job.metrics(),(1,1,600))
        with self.assertRaises(PendingSubmission):
            job.reserve(self.key,["1"],600)
        job.reserve(self.key,["2"],600)
        job=self.new(job.path)
        with patch("src.services.run_history.lookup",return_value=(None,True)), self.assertRaises(PendingSubmission):
            job.recover(Mock(),"123","11")
        with patch("src.services.run_history.lookup",return_value=("555",True)):
            self.assertEqual(job.recover(Mock(),"123","11"),{"1","2"})

    def test_frozen_targets(self):
        job=self.new()
        job.freeze("123",{"11":1})
        job.remaining("123","11",[{"a":True,"b":True}],set())
        recovered=self.new(job.path)
        self.assertEqual(recovered.freeze("123",{"11":2,"22":1}),{"11":2})
        self.assertEqual(recovered.remaining("123","11",[{"b":True,"c":True}],{"a"}),[{"b":True,"c":False}])
        with self.assertRaises(PendingSubmission):
            recovered.remaining("123","11",[{"c":True}],{"a"})

    def test_failure_pause(self):
        self.caps["failures"]=2
        event=threading.Event()
        job=self.new()
        for key in ["123","234"]:
            job.outcome(key,"失败",event,Mock())
        self.assertTrue(event.is_set())

    def test_import_columns_precision(self):
        import openpyxl
        path=self.root/"sample.csv"
        path.write_text("账户ID,预算,时长\n1234567890123456,3000,24\nbad,500,6",encoding="utf8")
        ids,notes,preview=parse_file(path,lambda h,m:m[0])
        self.assertEqual(ids,["1234567890123456"])
        self.assertTrue(notes and preview)
        book=openpyxl.Workbook()
        book.active.append(["预算","账户ID"])
        book.active.append([500,1234567890123456])
        book.active.append([500,"001234567890123456"])
        path=path.with_suffix(".xlsx")
        book.save(path)
        ids,notes,_=parse_file(path,lambda h,m:m[0])
        self.assertEqual(ids,["001234567890123456"])
        self.assertIn("精度",notes[0])

    def test_redaction(self):
        log=Diagnostics(self.root,"test")
        log.log("secret: DEMO\nhttps://example.org 1234567890123456",True)
        log.export(self.root/"out.zip")
        with ZipFile(self.root/"out.zip") as z:
            text=z.read("error.log").decode()
            self.assertNotIn("DEMO",text)
            self.assertNotIn("1234567",text)
            self.assertNotIn("example.org",text)

    def test_normalized(self):
        path=self.root/"lib.zip"
        with ZipFile(path,"w") as z:
            z.writestr("test.pyc",b"hello")
        normalize(path)
        old=path.read_bytes()
        normalize(path)
        self.assertEqual(old,path.read_bytes())

    def test_pool(self):
        w=Work(range(500),threading.Event(),False,5)
        gc.collect()
        def run(slot):
            return list(w.take(Mock(pause=threading.Event()),slot))
        with ThreadPoolExecutor(5) as pool:
            got=sum(pool.map(run,range(5)),[])
        self.assertEqual(sorted(got),list(enumerate(range(500),1)))

    def test_throttle(self):
        w=Work(range(10),threading.Event(),True,3)
        w.feedback("超时")
        w.feedback("超时")
        self.assertEqual(w.limit,2)
        with patch("src.core.work_pool.psutil.virtual_memory",return_value=Mock(available=200,percent=99)):
            self.assertFalse(w.allowed(0))


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Tk()
        root.withdraw()
        self.ui=isolated_app(self, root)
        self.ui.local=Path(self.temp.name)
        self.ui.diag=Diagnostics(self.ui.local,"test")
        self.ui.dispatch=Mock()
        self.ui.ids_text.insert("1.0","101 102 103")
        def close():
            self.ui.end_session()
            for timer in root.tk.call("after","info"):
                root.after_cancel(timer)
            root.destroy()
        self.addCleanup(close)

    def test_retry_cancellation(self):
        u=self.ui
        u.start_material()
        u.update_status(dict(account_id="101",status="失败"))
        u.end_session()
        u.budget.set("250")
        u.allow_confirm_delete_project.set(True)
        with patch("tkinter.messagebox.askyesno",return_value=False):
            u.start_delete_projects()
        u.retry_failed_or_skipped()
        self.assertEqual(u.dispatch.call_args.args[:2],(["101"],"material"))
        self.assertEqual(u.budget.get(),"999999")
        self.assertFalse(u.allow_confirm_delete_project.get())

    def test_stop(self):
        u=self.ui
        u.start_material()
        u.toggle_pause()
        self.assertTrue(u.pause.is_set())
        u.emergency_stop()
        u.finish_round()
        self.assertFalse(u.pause.is_set())
        self.assertEqual(set(u.status_by_account.values()),{"已取消"})

    def test_scan(self):
        u=self.ui
        u.allow_submit.set(True)
        u.repeat_boost.set(True)
        u.scan()
        self.assertFalse(u.allow_submit.get())
        self.assertFalse(u.plan.repeat_enabled)
        self.assertEqual(u.session.mode,"扫描")

    def test_round_limit(self):
        u=self.ui
        u.limit_vars["rounds"].set("1")
        u.repeat_boost.set(True)
        u.start_material()
        u.received_summary=True
        for key in u.account_ids:
            u.status_by_account[key]="测试完成"
        u.finish_round()
        self.assertIsNone(u.plan)
        self.assertFalse(u.is_loop_waiting)


HTML = """<meta charset=utf-8>
<div><span id=badge hidden>已选1个</span><button hidden id=del onclick="dlg.hidden=false">删除</button></div>
<table class=ovui-table><thead><tr><th><input id=all type=checkbox></th><th>项目名称 投放设置</th></tr></thead>
<tbody><tr class=ovui-tr><td><input id=one type=checkbox onchange="badge.hidden=del.hidden=!this.checked"></td>
<td><button role=switch aria-checked=true onclick="this.setAttribute('aria-checked','false')">投放中</button></td>
<td><span class=oc-promotion-product-adinfo-name>测试</span> ID：11</td>
<td><div>ROI系数<span id=val>1.00</span><button onclick="roi.hidden=false">编辑</button></div></td></tr></tbody></table>
<div class=ovui-modal id=dlg hidden>确定要删除所选的1个项目吗？
<button onclick="sessionStorage.removed='1';empty();dlg.hidden=true">确定</button></div>
<div class=ovui-modal id=roi hidden>ROI系数<input id=edit>
<button onclick="sessionStorage.v=edit.value;val.innerText=edit.value;roi.hidden=true">确定</button></div>
<script>
function empty(){document.querySelector('table').outerHTML='<p>共 0 条记录</p>'}
if(sessionStorage.v)val.innerText=sessionStorage.v;
if(sessionStorage.removed)empty()
</script>"""


class OfflineBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw=sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser=pw.chromium.launch(channel="chrome",headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        r=self.r=OceanEngineRPA(queue.Queue(),threading.Event())
        p=self.p=r.page=self.browser.new_page()
        self.addCleanup(p.close)
        p.route("**/*",lambda route:route.fulfill(content_type="text/html",body=self.html))
        self.html=HTML
        r.open_and_wait_for_interactive_manage_page=Mock()

    def test_wrong_account(self):
        self.p.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=222")
        with patch.object(self.p,"goto"),self.assertRaisesRegex(RuntimeError,"账户不一致"):
            self.r.process_roi_account("111","1.2",True)
        self.assertTrue(self.p.locator("#roi").is_hidden())

    def test_missing_id(self):
        self.html=HTML.replace("ID：11","未知")
        with self.assertRaisesRegex(RuntimeError,"ID"):
            self.r.process_delete_project_account("111",True)
        self.assertFalse(self.p.locator("#all").is_checked())
        self.assertFalse(self.p.locator("#one").is_checked())

    def test_stop_before_delete(self):
        guard=self.r.guard_account
        def check(account):
            if self.p.locator("#dlg").is_visible():
                self.r.stop_event.set()
            guard(account)
        self.r.guard_account=check
        with self.assertRaisesRegex(RuntimeError,"停止"):
            self.r.process_delete_project_account("111",True)
        self.assertFalse(self.p.evaluate("!!sessionStorage.removed"))

    def test_delete(self):
        self.assertTrue(self.r.process_delete_project_account("111",True))
        self.assertTrue(self.p.evaluate("!!sessionStorage.removed"))

    def test_roi(self):
        self.assertTrue(self.r.process_roi_account("111","1.25",True))
        self.assertEqual(self.p.inner_text("#val"),"1.25")

    def test_switch(self):
        self.assertTrue(self.r.process_ad_toggle_account("111","暂停",True))
        self.assertEqual(self.p.get_attribute("[role=switch]","aria-checked"),"false")

    def test_missing_ad(self):
        with patch.object(self.r,"get_ad_switch_descriptors",side_effect=[[dict(enabled=True,text="ID：11")],[]]):
            with self.assertRaisesRegex(RuntimeError,"为空"):
                self.r.process_ad_toggle_account("111","暂停",True)
