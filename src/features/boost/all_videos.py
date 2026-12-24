import re
import time
from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect
from src.features.boost.boost_flow import BoostFlow, PageSizeError, PendingSubmission, verify_account
from src.services.error_log import diagnostic
from src.services.run_history import Round, attach
from src.features.boost.boost_result import capture_task, confirm_submission
from src.features.boost.video_picker import batches, turn, VideoPicker, VideoPageError, TOTAL
from src.features.boost.task_capacity import CapacityReached, EntryDisabled, check_entry, inspect_tasks
from src.models.task import SkipAccount
from src.features.boost.ranked_picker import RankedPicker
from src.features.boost.entry_wait import EntryWaitError, wait_for_entry
from src.models.batch import scope_label


PROJECT = re.compile(r"项目ID\s*[:：]\s*(\d+)")


def row_ready(page, project):
    return page.locator("tbody tr.ovui-tr:visible").filter(
        has=page.locator(".oc-promotion-product-adinfo-name"),
        has_text=re.compile(rf"ID\s*[:：]\s*{project}(?!\d)")).count() == 1


class AllVideos:
    def __init__(self, runner, account):
        self.r, self.account = runner, account
        self.limit = runner.rank_limit if getattr(runner, "all_videos", None) is False else None
        self.page = runner.page
        self.url = f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={account}"
        self.rows = self.page.locator("table.ovui-table:visible").filter(
            has=self.page.locator(".oc-promotion-product-adinfo-name")
        ).first.locator("tbody tr.ovui-tr:visible:not(.ovui-t-summary)")
        self.pager = self.page.locator(".ovui-pagination:visible")
        self.session = runner.session if isinstance(getattr(runner,"session",None),Round) else None
        self.opened = False
        self.batch = ""
        self.stage = "打开起量表单"
        self.done = self.uncertain = self.videos = 0
        self.clicked = self.clicked_videos = 0

    def progress(self, text):
        self.r.status(self.account, "执行中", text)
        self.r.log(f"{self.account}：{text}")

    def project_ids(self, previous=()):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            self.r.check_stop()
            ids = self.rows.evaluate_all(r"""rs=>rs.map(r=>
                r.cells[2]?.innerText.match(/ID\s*[:：]\s*(\d+)/)?.[1])""")
            if ids and None not in ids and not set(previous).intersection(ids) and len(set(ids)) == len(ids):
                return ids
            self.page.wait_for_timeout(200)
        raise RuntimeError("项目列表未刷新或项目 ID 不唯一")

    def projects(self):
        verify_account(self.page.url, self.account)
        expect(self.pager).to_contain_text(TOTAL, timeout=15000)
        total = int(TOTAL.search(self.pager.inner_text())[1].replace(",", ""))
        found = {}
        number = 1
        if total:
            turn(self.pager, number)
        while len(found) < total:
            ids = self.project_ids(found)
            found.update(dict.fromkeys(ids, number))
            if len(found) < total:
                number += 1
                turn(self.pager, number)
        if len(found) != total:
            raise RuntimeError("项目列表数量发生变化")
        return found

    def reload_project_list(self):
        self.r.check_stop()
        verify_account(self.page.url, self.account)
        self.page.goto(self.url, wait_until="domcontentloaded", timeout=60000)
        self.r.open_and_wait_for_interactive_manage_page(self.account)
        verify_account(self.page.url, self.account)

    def open_picker(self, project, number):
        try:
            return self._open_picker(project, number)
        except (PageSizeError, EntryDisabled, PlaywrightTimeout, AssertionError) as exc:
            self.r.check_stop()
            self.r.log(diagnostic(exc, self.account, self.stage, project=project, batch=self.batch,
                                  details="提交前刷新表单 1/1"))
            self.progress(f"项目 {project} 表单未就绪，刷新重试一次")
            if not isinstance(exc, PageSizeError):
                self.reload_project_list()
                self.opened = False
            return self._open_picker(project, number)

    def _open_picker(self, project, number):
        self.r.check_stop()
        if self.opened:
            reusable = (self.session and self.session.mode=="提交" and
                        not self.page.locator(".ovui-drawer:visible, .ovui-modal:visible").count()
                        and row_ready(self.page, project))
            if not reusable:
                self.reload_project_list()
        self.opened = True
        row = self.rows.filter(has_text=re.compile(rf"ID\s*[:：]\s*{project}(?!\d)"))
        extra = row.locator("xpath=following-sibling::tr[1]")
        entry = extra.get_by_role("button", name="素材起量", exact=True)
        item = self.page.get_by_text("新建任务", exact=True).filter(visible=True)
        # 只恢复打开菜单的步骤。选择素材、点击创建及提交均在重试范围外。
        for attempt in range(1, 5):
            self.r.check_stop()
            verify_account(self.page.url, self.account)
            if attempt == 3:
                self.progress(f"项目 {project} 刷新管理页，保留当前分批进度")
                self.reload_project_list()
            try:
                step = "定位项目分页"
                turn(self.pager, number)
                step = "定位项目行"
                row.wait_for(timeout=10000)
                self.page.mouse.move(4, 4)
                if attempt > 1:
                    self.page.wait_for_timeout(150 * attempt)
                cell = row.locator("td").nth(2)
                if attempt % 2 == 0:
                    cell.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
                step = "悬停项目行"
                cell.hover(timeout=3500)
                step = "显示项目操作栏"
                expect(extra).to_have_class(re.compile(r"\bcustom-active-extra-row\b"), timeout=3000)
                step = "定位素材起量按钮"
                wait_for_entry(extra, entry, self.r.check_stop, 6500 if attempt == 1 else 1800)
                check_entry(self.page, entry, "素材起量")
                step = "悬停素材起量按钮"
                entry.hover(timeout=3000)
                step = "等待新建任务菜单"
                item.wait_for(timeout=3500)
                break
            except (PlaywrightTimeout, AssertionError) as exc:
                reason = str(exc) if isinstance(exc, EntryWaitError) else next((line.strip() for line in str(exc).splitlines()
                               if "intercepts pointer events" in line), "等待超时")
                self.progress(f"项目 {project} 第 {attempt}/4 次{step}失败，{reason[:160]}")
                if attempt == 4:
                    raise RuntimeError(f"项目 {project} 刷新后仍无法{step}，未提交本批") from exc
        verify_account(self.page.url, self.account)
        check_entry(self.page, item, "新建任务")
        self.r.check_stop()
        item.click(timeout=5000)
        flow = BoostFlow(self.page, self.r.check_stop, self.r.log)
        flow.form.get_by_role("button", name="添加项目已选素材").wait_for(timeout=20000)
        if PROJECT.findall(flow.form.inner_text()) != [project]:
            raise RuntimeError("表单的项目 ID 不匹配，未提交")
        if self.limit is None:
            return VideoPicker(flow)
        flow.spend_range = self.r.spend_range
        return RankedPicker(flow, self.limit)

    def read_or_select(self, picker, project, number, group=None, pages=None):
        # 只重建未提交的选材表单。沿用原批 ID，避免在半选状态下重复点击。
        for attempt in range(2):
            self.r.check_stop()
            try:
                result = picker.snapshot() if group is None else picker.add(group, pages)
                if group is not None and result != set().union(*group.values()):
                    raise RuntimeError("选材与本批计划不一致，未提交")
                return picker, result
            except (PlaywrightTimeout, VideoPageError) as exc:
                if attempt:
                    raise
                self.r.check_stop()
                verify_account(self.page.url, self.account)
                self.r.log(diagnostic(exc, self.account, self.stage, project=project,
                                      batch=self.batch, details="提交前重开空表单 1/1"))
                self.progress(f"项目 {project} {self.stage}超时或分页异常，重开空表单一次")
                picker = self.open_picker(project, number)
                if picker is None:
                    raise RuntimeError("重新打开后起量入口不可用") from exc

    def run_project(self, project, number, budget, hours, boost, submit, verify):
        self.stage = "打开起量表单"
        used = set()
        if self.session and submit:
            used = self.session.recover(self.page, self.account, project)
            self.progress(f"项目 {project} 正在检查调控任务")
            self.active_count = inspect_tasks(self, project)
        picker = self.open_picker(project, number)
        if picker is None:
            if self.session and submit and self.session.has_batches(self.account, project):
                raise PendingSubmission("原项目已有提交记录，起量入口不可用，请核对剩余批次")
            self.progress(f"项目 {project} 未开放起量，已跳过")
            return False
        self.stage = "扫描视频"
        picker, pages = self.read_or_select(picker, project, number)
        usable = pages
        if self.session and submit:
            usable = self.session.remaining(self.account,project,pages,used)
        plan = list(batches(usable))
        if self.session:
            self.session.scan(self.account,project,plan,budget)
            if self.session.mode=="扫描":
                count = sum(sum(v.values()) for v in usable)
                self.progress(f"扫描项目 {project}，可选 {count} 条，预计 {len(plan)} 批")
                self.done += len(plan)
                self.videos += count
                return bool(plan)
            if used and not plan:
                self.progress(f"项目 {project} 已处理，无需重复提交")
                self.recovered = True
                return True
        count = sum(sum(v.values()) for v in pages)
        self.progress(f"项目 {project} 共 {picker.total} 条视频，可选 {count} 条，"
                      f"跳过 {picker.total-count} 条，分 {len(plan)} 个任务，每任务 {budget} 元")
        for index, group in enumerate(plan, 1):
            self.r.check_stop()
            self.batch = f"{index}/{len(plan)}"
            self.stage = "打开起量表单"
            tag = f"项目 {project} 第 {self.batch} 批"
            if index > 1:
                self.progress(f"{tag} 正在重新打开起量表单")
                picker = self.open_picker(project, number)
                if picker is None:
                    raise RuntimeError("起量入口不可用")
            self.progress(f"{tag} 正在添加视频")
            self.stage = "选择视频"
            picker, selected = self.read_or_select(picker, project, number, group, pages)
            flow = picker.flow
            self.stage = "填写并校验预算和时长"
            flow.fill(budget, hours, boost)
            self.stage = "读取任务标识"
            key = capture_task(flow, self.account, selected)
            if key.project != project:
                raise RuntimeError("当前表单的项目已发生变化")
            self.progress(f"{tag} {len(selected)} 条，任务名 {key.name}")
            result = "已填表，未提交"
            self.stage = "提交前检查及确认"
            after = attach(flow,self.r,key,selected) if submit else None
            if flow.finish(self.account, selected, budget, hours, boost, submit):
                self.clicked += 1
                self.clicked_videos += len(selected)
                self.stage = "提交结果核对"
                try:
                    result = confirm_submission(self.r, flow, key, selected, hours, boost, verify_history=verify)
                    if after:
                        after(result)
                except PendingSubmission:
                    raise
                except Exception as exc:
                    raise PendingSubmission(f"点击后核对异常：{type(exc).__name__}") from exc
            self.done += 1
            self.videos += len(selected)
            self.progress(f"{tag} {result}，预算 {flow.controls.budget_guard.amount} 元")
        return bool(plan)

    def run(self, budget, hours, boost, submit, verify):
        projects = self.projects()
        self.recovered = False
        if self.session and submit:
            projects = self.session.freeze(self.account,projects)
        errors, skipped, pending, capped = [], 0, [], []
        for project, number in projects.items():
            self.stage, self.batch = "打开项目", ""
            self.active_count = None
            try:
                if not self.run_project(project, number, budget, hours, boost, submit, verify):
                    skipped += 1
            except CapacityReached as exc:
                msg = exc.describe(project, self.active_count, self.batch)
                self.progress(msg)
                capped.append(msg)
            except Exception as exc:
                self.r.log(diagnostic(exc, self.account, self.stage, project=project, batch=self.batch,
                                      details=f"预算={budget} 时长={hours}h 提交={submit} 核对={verify} "
                                              f"累计点击批数={self.clicked} 完成批数={self.done}"))
                reason = f"{self.stage}：{str(exc).splitlines()[0][:180] if str(exc) else type(exc).__name__}"
                if isinstance(exc, PendingSubmission):
                    self.uncertain += 1
                    pending.append(reason)
                else:
                    errors.append(reason)
                self.progress(f"项目 {project} 中断：{reason}")
            if self.r.stop_event.is_set():
                break
        note = (f"共 {len(projects)} 个项目，跳过 {skipped} 个，处理 {self.done} 批 {self.videos} 条视频")
        if self.uncertain:
            note = (f"已点击 {self.clicked} 批 {self.clicked_videos} 条视频，"
                    f"完成 {self.done} 批，待核实 {self.uncertain} 批，共 {len(projects)} 个项目")
        if errors:
            note += f"，异常 {len(errors)} 个项目"
        if capped:
            note += f"，{len(capped)} 个项目达到上限，剩余未执行"
        if self.uncertain or (errors and submit and self.done):
            raise PendingSubmission((pending or errors)[0] + "。 " + note + "，勿整户重试")
        self.r.check_stop()
        if errors:
            raise RuntimeError(errors[0] + "。 " + note)
        if not self.done and not self.recovered:
            if capped:
                raise SkipAccount(capped[0])
            return False
        label = "扫描完成" if self.session and self.session.mode=="扫描" else scope_label(self.limit)
        if capped:
            label = "已达上限，剩余未执行"
        self.r.status(self.account, "已完成" if submit else "测试完成", label, note=note)
        self.r.log(f"{self.account}：{note}")
        return True
