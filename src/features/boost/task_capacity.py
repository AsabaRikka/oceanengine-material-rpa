"""读取当前项目的调控状态。只有平台明确提示时才按任务满额处理。"""
import re
import time
from playwright.sync_api import Error as BrowserError

from src.features.control.control_tasks import ControlTasks
from src.models.task import verify_account
from src.services.error_log import redact


class CapacityReached(RuntimeError):
    def describe(self, project, active, batch):
        msg = f"项目 {project} 已达任务上限，{self}"
        if active is not None:
            msg += f"，开始时调控中 {active} 条"
        if batch:
            msg += f"，第 {batch} 批未提交"
        return msg


class EntryDisabled(RuntimeError):
    pass


def at_capacity(text):
    text = re.sub(r"\s+", "", text)
    if re.search(r"预算|金额|素材数|视频数|权限|未达|尚未|未满|若|如果|上限后|上限时|即将|接近", text):
        return False
    # 仅按当前项目明确给出的正数满额比例判断，不假定每个项目都是 10 个。
    if re.search(r"当前项目下已有([1-9]\d*)[/／]\1个素材起量任务[，,]?暂不可新建", text):
        return True
    return bool(re.search(
        r"(?:起量|调控)?任务(?:数(?:量)?|个数|创建数)?(?:已|已经)?(?:达(?:到)?|超出|超过)(?:了)?(?:创建|数量|平台|当日|每日|\d+个)?上限"
        r"|任务(?:数(?:量)?)?已满(?:[，。！,!]|$)"
        r"|(?:已达(?:到)?|已超出)(?:本项目|当前项目|同时运行的|可创建的|素材起量|调控|起量)*任务(?:数(?:量)?|创建)?上限"
        r"|(?:剩余可创建|还可创建)(?:起量|调控)?任务(?:数(?:量)?)?[:：]?0(?:个|$)", text))


def check_entry(page, element, label):
    disabled = "e=>!!e.closest('[aria-disabled=true],.ovui-dropdown-item--disabled,.ovui-button--disabled')"
    if not (element.is_disabled() or element.evaluate(disabled)):
        return
    # 禁用按钮可能不接收事件，移到按钮中心让其外层触发气泡。
    before = page.locator('[role=tooltip]:visible,.ovui-tooltip:visible,.ovui-popover:visible')
    existing = set(before.all_inner_texts())
    box = element.bounding_box(timeout=1200)
    if box:
        page.mouse.move(box["x"] + box["width"]/2, box["y"] + box["height"]/2)
    page.wait_for_timeout(550)
    if not (element.is_disabled() or element.evaluate(disabled)):
        return
    hints = element.evaluate("""e=>{
        const texts=[];
        for (const el of [e,e.parentElement]) {
            if(!el) continue;
            texts.push(el.title, el.getAttribute('aria-label'),el.getAttribute('data-tooltip'));
            for (const id of (el.getAttribute('aria-describedby')||'').split(' '))
                texts.push(document.getElementById(id)?.innerText)
        }
        return texts.filter(Boolean)
    }""")
    fresh = set(before.all_inner_texts()) - existing
    if len(fresh) == 1:
        hints.extend(fresh)
    hints = [redact(s.strip())[:180] for s in hints if s.strip() and s.strip()!=label]
    reason = "，".join(dict.fromkeys(hints))[:320] or "页面未提供禁用原因"
    if at_capacity(reason):
        raise CapacityReached(f"{label}已禁用，{reason}")
    raise EntryDisabled(f"{label}已禁用，{reason}")


def inspect_tasks(job, project):
    """只读预检，不推断固定额度，不操作原选材页面。"""
    job.r.check_stop()
    verify_account(job.page.url, job.account)
    tab = None
    try:
        tab = job.page.context.new_page()
        tab.set_default_timeout(4000)
        tab.goto(job.url, wait_until="domcontentloaded", timeout=15000)
        verify_account(tab.url, job.account)
        names = tab.locator(".oc-promotion-product-adinfo-name:visible")
        names.first.wait_for(timeout=8000)
        row = tab.locator("tbody tr.ovui-tr:visible:not(.ovui-t-summary)").filter(
            has=names, has_text=re.compile(rf"\bID\s*[:：]\s*{project}(?!\d)"))
        if not row.count():
            search = tab.get_by_placeholder("输入项目ID或名称后回车搜索", exact=True)
            search.fill(project)
            search.press("Enter")
        row.locator(".oc-promotion-product-adinfo-name").click()
        drawer = tab.locator(".ovui-drawer:visible").filter(
            has_text=re.compile(rf"项目ID\s*[:：]\s*{project}(?!\d)"))
        drawer.get_by_text("调控", exact=True).click()
        drawer.locator("thead th").filter(has_text="任务名称").first.wait_for()
        deadline = time.monotonic() + 12

        def check():
            job.r.check_stop()
            if time.monotonic() >= deadline:
                raise RuntimeError("预检超时，未读完调控列表")

        reader = ControlTasks(tab, job.account, check, job.r.log)
        reader.drawer = drawer
        active = total = 0
        for rows in reader.pages():
            active += sum(state == "调控中" for state, _, _ in rows.values())
            total += len(rows)
        job.progress(f"项目 {project} 调控列表共 {total} 条，调控中 {active} 条")
        return active
    except (BrowserError, RuntimeError) as exc:
        job.r.check_stop()
        job.progress(f"项目 {project} 调控数量未知，继续检查入口。{redact(str(exc))[:110]}")
        return None
    finally:
        if tab is not None and not tab.is_closed():
            tab.close()
