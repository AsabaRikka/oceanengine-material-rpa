"""全项目视频起量。先冻结每个项目的可选 ID，再按单任务上限分批。"""
import re
import time
from collections import defaultdict

from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect

from boost_flow import BoostFlow, LIMIT, PageSizeError, PendingSubmission, confirm_in, verify_account
from error_log import diagnostic
from run_history import Round, attach
from boost_result import capture_task, confirm_submission


PROJECT = re.compile(r"项目ID\s*[:：]\s*(\d+)")
TOTAL = re.compile(r"共\s*([\d,]+)\s*条记录")
ROW_IDS = r"rows=>rows.map(r=>r.cells[1]?.innerText.match(/素材ID\s*[:：]\s*(\d+)/)?.[1])"


def batches(pages):
    seen = set()
    group = defaultdict(set)
    count = 0
    for number, items in enumerate(pages, 1):
        for key, enabled in items.items():
            if key in seen:
                raise RuntimeError("视频分页重复，未提交该项目")
            seen.add(key)
            if enabled:
                group[number].add(key)
                count += 1
                if count == LIMIT:
                    yield dict(group)
                    group.clear()
                    count = 0
    if count:
        yield dict(group)


def turn(pager, number):
    active = pager.locator(".ovui-page-turner__item--active:visible")
    if active.count() and active.inner_text().strip() == str(number):
        return
    button = pager.locator("li.ovui-page-turner__item").filter(has_text=re.compile(rf"^{number}$"))
    if button.count() == 1:
        button.click()
    else:
        jump = pager.locator("input:visible").last
        jump.fill(str(number))
        jump.press("Enter")
    expect(active).to_have_text(str(number), timeout=15000)


class VideoPicker:
    def __init__(self, flow):
        self.flow = flow
        self.pager = flow.picker.locator(".ovui-pagination:visible")
        self.total = flow.prepare(ranked=False)

    def read(self, number, seen=()):
        flow = self.flow
        flow.check_stop()
        previous = []
        if self.total > LIMIT:
            active = self.pager.locator(".ovui-page-turner__item--active:visible")
            if active.count() and active.inner_text().strip() != str(number):
                previous = flow.rows.evaluate_all(ROW_IDS)
            turn(self.pager, number)
        target = min(LIMIT, self.total - (number - 1) * LIMIT)
        expect(flow.rows).to_have_count(target, timeout=15000)
        until = time.monotonic() + 15
        last = None
        while time.monotonic() < until:
            flow.check_stop()
            flow.page.wait_for_timeout(120)
            raw = flow.rows.evaluate_all(r"""rows=>rows.map(r=>{
                const box=r.cells[0]?.querySelector('input[type=checkbox]');
                const id=r.cells[1]?.innerText.match(/素材ID\s*[:：]\s*(\d+)/)?.[1];
                return [id, !!box && !box.disabled && !box.closest('.ovui-checkbox--disabled,[aria-disabled=true]')];
            })""")
            items = dict(raw)
            if (raw == last and len(items) == target and None not in items
                    and items.keys() != set(previous)
                    and not set(seen).intersection(items)):
                return items
            last = raw
        raise RuntimeError(f"视频第 {number} 页数据变化或 ID 重复，停止当前项目")

    def snapshot(self):
        pages, seen = [], set()
        size = (self.total + LIMIT - 1) // LIMIT
        for n in range(1, size + 1):
            rows = self.read(n, seen)
            pages.append(rows)
            seen.update(rows)
            self.flow.log(f"扫描视频第 {n}/{size} 页，已读取 {len(seen)} 条")
        return pages

    def locate(self, group, pages):
        wanted = set().union(*group.values())
        if any(not keys.issubset(pages[n-1]) for n, keys in group.items()):
            raise RuntimeError("重定位目标不在原批次分页内，未提交")
        self.flow.log("视频列表发生变化，按本批原始素材 ID 重新定位")
        current = self.snapshot()
        moved = {}
        for n, rows in enumerate(current, 1):
            keys = {k for k in wanted.intersection(rows) if rows[k]}
            if keys:
                moved[n] = keys
        missing = len(wanted) - sum(map(len, moved.values()))
        if missing:
            raise RuntimeError(f"本批有 {missing} 条视频已消失或禁选，未提交")
        return moved, current

    def add(self, group, pages):
        count = len(set().union(*group.values()))
        if count != sum(map(len, group.values())) or not 0 < count <= LIMIT:
            raise RuntimeError("本批视频 ID 重复或数量异常")
        if self.total != sum(map(len, pages)):
            group, pages = self.locate(group, pages)
        flow = self.flow
        selected = set()
        pending = dict(group)
        relocated = False
        # 正常只走一遍。若分页改变，只重新定位尚未选中的 ID。
        while pending:
            n = next(iter(pending))
            wanted = pending[n]
            items = self.read(n)
            if items.keys() != pages[n-1].keys() or not all(items.get(k) for k in wanted):
                if relocated:
                    raise RuntimeError("视频分页再次变化，未提交本批")
                pending, pages = self.locate(pending, pages)
                relocated = True
                continue
            del pending[n]
            ready = {key for key, enabled in items.items() if enabled}
            if not wanted <= ready or selected.intersection(wanted):
                raise RuntimeError("本批素材已禁选或重复，停止当前项目")
            # 表头按页面顺序补到上限。只有截断后恰好是原定 ID 才能使用。
            prefix = [key for key, enabled in items.items() if enabled][:LIMIT - len(selected)]
            bulk = set(prefix) == wanted
            invert = not bulk and not selected and len(ready - wanted) < len(wanted)
            if bulk or invert:
                flow.table.locator("thead th").first.filter(
                    has=flow.page.locator('input[type="checkbox"]')).click()
                if invert and flow.selected(ready) != ready:
                    raise RuntimeError("本页全选结果发生变化，未提交")
                toggle = ready - wanted if invert else set()
                flow.log(f"视频第 {n} 页使用表头全选，预计新增 {len(wanted)} 条，取消 {len(toggle)} 条")
            else:
                toggle = wanted
            for index, key in enumerate(items):
                if key in toggle:
                    flow.check_stop()
                    row = flow.rows.nth(index)
                    expect(row).to_contain_text(key)
                    row.locator("td").first.click()
            selected.update(wanted)
            if flow.selected(selected) != selected:
                raise RuntimeError("全量起量勾选名单与本批 ID 不符，未提交")
            flow.log(f"视频第 {n} 页勾选完成，本批已选 {len(selected)} 条")
        flow.check_stop()
        confirm_in(flow.picker).click()
        expect(flow.picker).to_have_count(0)
        flow.verify_added(selected)
        return selected


def row_ready(page, project):
    return page.locator("tbody tr.ovui-tr:visible").filter(
        has=page.locator(".oc-promotion-product-adinfo-name"),
        has_text=re.compile(rf"ID\s*[:：]\s*{project}(?!\d)")).count() == 1


class AllVideos:
    def __init__(self, runner, account):
        self.r, self.account = runner, account
        self.page = runner.page
        self.url = f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={account}"
        self.rows = self.page.locator("table.ovui-table:visible").filter(
            has=self.page.locator(".oc-promotion-product-adinfo-name")
        ).first.locator("tbody tr.ovui-tr:visible:not(.ovui-t-summary)")
        self.pager = self.page.locator(".ovui-pagination:visible")
        self.session = runner.session if isinstance(getattr(runner,"session",None),Round) else None
        self.opened = False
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
        except PageSizeError as exc:
            self.r.check_stop()
            self.progress(f"项目 {project} {exc}，重新打开本批空表单一次")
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
                entry.wait_for(timeout=3000)
                if entry.is_disabled():
                    return None
                step = "悬停素材起量按钮"
                entry.hover(timeout=3000)
                step = "等待新建任务菜单"
                item.wait_for(timeout=3500)
                break
            except (PlaywrightTimeout, AssertionError) as exc:
                reason = next((line.strip() for line in str(exc).splitlines()
                               if "intercepts pointer events" in line), "等待超时")
                self.progress(f"项目 {project} 第 {attempt}/4 次{step}失败，{reason[:160]}")
                if attempt == 4:
                    raise RuntimeError(f"项目 {project} 刷新后仍无法{step}，未提交本批") from exc
        verify_account(self.page.url, self.account)
        if item.is_disabled() or item.evaluate("e=>!!e.closest('[aria-disabled=true],.ovui-dropdown-item--disabled')"):
            return None
        self.r.check_stop()
        item.click(timeout=5000)
        flow = BoostFlow(self.page, self.r.check_stop, self.r.log)
        flow.form.get_by_role("button", name="添加项目已选素材").wait_for(timeout=20000)
        if PROJECT.findall(flow.form.inner_text()) != [project]:
            raise RuntimeError("表单的项目 ID 不匹配，未提交")
        return VideoPicker(flow)

    def run_project(self, project, number, budget, hours, boost, submit, verify):
        picker = self.open_picker(project, number)
        if picker is None:
            if self.session and submit and self.session.has_batches(self.account, project):
                raise PendingSubmission("原项目已有提交记录，起量入口不可用，请核对剩余批次")
            self.progress(f"项目 {project} 未开放起量，已跳过")
            return False
        self.stage = "扫描视频"
        pages = picker.snapshot()
        usable = pages
        used = set()
        if self.session and submit:
            used = self.session.recover(self.page,self.account,project)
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
            flow = picker.flow
            self.progress(f"{tag} 正在添加视频")
            self.stage = "选择视频"
            selected = picker.add(group, pages)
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
        errors, skipped, pending = [], 0, []
        for project, number in projects.items():
            self.stage, self.batch = "打开项目", ""
            try:
                if not self.run_project(project, number, budget, hours, boost, submit, verify):
                    skipped += 1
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
        if self.uncertain or (errors and submit and self.done):
            raise PendingSubmission((pending or errors)[0] + "。 " + note + "，勿整户重试")
        self.r.check_stop()
        if errors:
            raise RuntimeError(errors[0] + "。 " + note)
        if not self.done and not self.recovered:
            return False
        label = "扫描完成" if self.session and self.session.mode=="扫描" else "项目全素材起量"
        self.r.status(self.account, "已完成" if submit else "测试完成", label, note=note)
        self.r.log(f"{self.account}：{note}")
        return True
