import gc
import queue
import threading
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from all_videos import AllVideos, VideoPicker, batches
from boost_flow import BoostFlow, PageSizeError, PendingSubmission
from oceanengine_rpa_desktop import App, OceanEngineRPA, Tk


def pages(count, disabled=()):
    return [{str(i): i not in disabled for i in range(start, min(start+100, count))}
            for start in range(0, count, 100)]


class PlanTests(unittest.TestCase):
    def test_page_size_recovery_only_once_before_selection(self):
        job = AllVideos(Mock(), "123")
        picker = Mock()
        job._open_picker = Mock(side_effect=[PageSizeError("分页未就绪"), picker])
        self.assertIs(job.open_picker("11", 1), picker)
        self.assertEqual(job._open_picker.call_count, 2)
        job._open_picker = Mock(side_effect=PageSizeError("仍不可用"))
        with self.assertRaises(PageSizeError):
            job.open_picker("11", 1)
        self.assertEqual(job._open_picker.call_count, 2)
        job._open_picker = Mock(side_effect=PendingSubmission("已点击"))
        with self.assertRaises(PendingSubmission):
            job.open_picker("11", 1)
        job._open_picker.assert_called_once()

    def test_ten_batches_continue_after_success(self):
        r = Mock()
        r.stop_event.is_set.return_value = False
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1})
        picker = Mock(total=1000)
        picker.snapshot.return_value = pages(1000)
        picker.add.side_effect = lambda group, _: set.union(*group.values())
        picker.flow.finish.return_value = True
        job.open_picker = Mock(return_value=picker)
        with patch("all_videos.capture_task", return_value=Mock(project="11")), patch(
                "all_videos.confirm_submission", return_value="页面确认创建成功") as submit:
            self.assertTrue(job.run("3000", "24", True, True, False))
        self.assertEqual((job.done, job.videos, job.open_picker.call_count, submit.call_count),
                         (10, 1000, 10, 10))
        self.assertEqual([call.args[1] for call in picker.flow.finish.call_args_list],
                         [set(page) for page in pages(1000)])

    def test_relocate_original_ids_only(self):
        flow = Mock()
        flow.prepare.return_value = 101
        picker = VideoPicker(flow)
        initial = pages(201)
        current = initial[1:]
        picker.snapshot = Mock(return_value=current)
        group = {2: set(initial[1])}
        self.assertEqual(picker.locate(group, initial)[0], {1: group[2]})
        picker.total = 201
        picker.read = Mock(return_value=initial[0])
        picker.snapshot.return_value = [initial[1], initial[0], initial[2]]
        self.assertEqual(picker.locate(group, initial)[0], {1: group[2]})
        picker.snapshot.return_value = pages(201, [100])
        with self.assertRaisesRegex(RuntimeError, "1 条视频"):
            picker.add(group, initial)
        flow.verify_added.assert_not_called()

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

    def test_click_then_lookup_failure_keeps_cause_and_count(self):
        r = OceanEngineRPA(queue.Queue(), threading.Event())
        r.page = Mock()
        job = AllVideos(r, "1234567890123456")
        job.projects = Mock(return_value={"11": 1})
        picker = Mock(total=101)
        picker.snapshot.return_value = pages(101)
        picker.add.side_effect = lambda group, _: set.union(*group.values())
        picker.flow.finish.return_value = True
        job.open_picker = Mock(return_value=picker)

        def fail(*args, **kwargs):
            try:
                raise TimeoutError("Call log: locator('tr')\nAuthorization: Bearer private")
            except TimeoutError as exc:
                raise PendingSubmission("回查超时") from exc

        with patch("all_videos.capture_task", return_value=Mock(project="11")), patch(
                "all_videos.confirm_submission", side_effect=fail):
            with self.assertRaisesRegex(PendingSubmission, "回查超时.*已点击 1 批 100 条视频"):
                job.run("200", "4", True, True, True)
        picker.flow.finish.assert_called_once()
        text = next(v for k, v in r.ui_queue.queue if k == "log" and "[诊断]" in v)
        for part in ("***3456", "批次=1/2", "TimeoutError", "PendingSubmission", "locator('tr')"):
            self.assertIn(part, text)
        self.assertRegex(text, r"all_videos\.py:\d+ in run_project")
        self.assertNotIn("private", text)

    def test_closed_unverified_not_repeated(self):
        r = OceanEngineRPA(queue.Queue(), threading.Event())
        r.page = Mock()
        job = AllVideos(r, "123")
        job.projects = Mock(return_value={"11": 1})
        picker = Mock(total=945)
        picker.snapshot.return_value = pages(945)
        picker.add.side_effect = lambda group, _: set.union(*group.values())
        picker.flow.finish.return_value = True
        picker.flow.form.is_visible.return_value = False
        job.open_picker = Mock(return_value=picker)
        r.wait_for_submit_result = Mock(return_value="lookup")
        r.status = Mock()
        with patch("all_videos.capture_task", return_value=Mock(project="11")), patch("boost_result.lookup") as lookup:
            self.assertTrue(job.run("6000", "24", True, True, False))
            lookup.assert_not_called()
            self.assertEqual(picker.flow.finish.call_count, 10)
            self.assertEqual((job.videos, job.uncertain), (945, 0))
            self.assertEqual(r.status.call_args.args[1], "已完成")
            self.assertNotIn("待核实", r.status.call_args.kwargs["note"])
            self.assertIn("10 批 945 条视频", r.status.call_args.kwargs["note"])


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
        p = self.browser.new_page()
        self.addCleanup(p.close)
        p.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
        <meta charset="utf-8"><table class="ovui-table"><tbody>
        <tr class="ovui-tr"><td></td><td></td><td class="oc-promotion-product-adinfo-name">ID：11</td></tr>
        <tr class="custom-active-extra-row"><td colspan="3">
        <button onmouseenter="if(++enters===2) menu.hidden=false">素材起量</button></td></tr>
        </tbody></table><button hidden id="menu" onclick="clicks++">新建任务</button>
        <ul class="ovui-pagination"><li class="ovui-page-turner__item--active">1</li></ul>
        <script>var enters=0, clicks=0</script>"""))
        p.goto("https://ad.oceanengine.com/ad/web/std/manage?aadvid=123")
        with patch("all_videos.BoostFlow") as flow, patch("all_videos.VideoPicker") as picker:
            flow.return_value.form.inner_text.return_value = "项目ID：11"
            self.assertIs(AllVideos(Mock(page=p), "123").open_picker("11", 1), picker.return_value)
        self.assertEqual(p.evaluate("[enters, clicks]"), [2, 1])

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
        with patch("all_videos.BoostFlow") as flow, patch("all_videos.VideoPicker") as picker, patch(
                "all_videos.capture_task", return_value=Mock(project="11")), patch(
                "all_videos.confirm_submission", return_value="创建成功") as submit:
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
        with patch("all_videos.confirm_in"), patch("all_videos.expect"):
            self.assertEqual(picker.add(group, data), planned)
        self.assertEqual(p.evaluate("hits"), 2)
        self.assertEqual(len(planned), 100)
        picker.read = Mock(side_effect=data)
        flow.selected.side_effect = [set(group[1]), planned - {"100"} | {"199"}]
        with patch("all_videos.confirm_in") as confirm, self.assertRaises(RuntimeError):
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
        with patch("all_videos.confirm_in"),patch("all_videos.expect"):
            self.assertEqual(picker.add({1:set("234")},[items]),set("234"))
        flow.verify_added.assert_called_once_with(set("234"))


class InterfaceTests(unittest.TestCase):
    def test_stop_button_after_failure_closes_browser_and_unlocks_start(self):
        # 上一用例销毁的 Tk 变量必须由主线程回收。
        gc.collect()
        root = Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui = App(root)
        runner = ui.current_rpa = OceanEngineRPA(ui.ui_queue, ui.stop_event)
        runner.auto_close = False
        waiting = threading.Event()
        closed = threading.Event()
        def open_local(_):
            runner.playwright = sync_playwright().start()
            runner.browser = runner.playwright.chromium.launch(channel="chrome", headless=True)
            runner.context = runner.browser.new_context()
            runner.page = runner.context.new_page()
            runner.page.on("close", lambda _: closed.set())
        log = runner.log
        def observe(msg):
            if "任务窗口已保留" in msg:
                waiting.set()
            log(msg)
        runner.log = observe
        runner.open_browser = open_local
        runner.process_account = Mock(side_effect=RuntimeError("模拟菜单超时"))
        ui.start_button.config(state="disabled")
        ui.stop_button.config(state="normal")
        worker = threading.Thread(target=runner.run, args=(["123"], "3000", "24", True, False, True), daemon=True)
        worker.start()
        self.addCleanup(ui.stop_event.set)
        self.assertTrue(waiting.wait(15))
        ui.stop_button.invoke()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertTrue(closed.is_set())
        ui.drain_queue()
        self.assertEqual(str(ui.start_button.cget("state")), "normal")
        for cb in root.tk.call("after","info"):
            root.after_cancel(cb)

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
