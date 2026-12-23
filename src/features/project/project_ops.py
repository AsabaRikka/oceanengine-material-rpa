"""限定在当前账户的项目表内操作。任何点击结果不明时阻止自动重试。"""
import re
import time
from contextlib import contextmanager
from src.models.task import PendingSubmission, verify_account

ID = re.compile(r"ID\s*[:：]\s*(\d+)")
MODAL = ':is([role="dialog"],.ovui-modal,.oc-modal,.ovui-popover,.oc-popover):visible'


def projects(page):
    table = page.locator("table.ovui-table:visible").filter(
        has=page.locator(".oc-promotion-product-adinfo-name"))
    if table.count() != 1:
        raise RuntimeError("无法唯一识别项目表")
    return table.locator("tbody tr.ovui-tr:visible:not(.ovui-t-summary)").filter(
        has=page.locator(".oc-promotion-product-adinfo-name"))


def identity(row):
    ids = ID.findall(row.locator("td").nth(2).inner_text(timeout=2000))
    if len(ids) != 1:
        raise RuntimeError("项目 ID 缺失或不唯一")
    return ids[0]


def by_id(page, key):
    row = projects(page).filter(has_text=re.compile(rf"ID\s*[:：]\s*{key}(?!\d)"))
    if row.count() != 1 or identity(row) != key:
        raise RuntimeError(f"项目 {key} 不在当前列表或不唯一")
    return row


def checked(row):
    return row.locator('td:first-child input[type=checkbox]:checked, td:first-child [aria-checked=true], '
                       'td:first-child .ovui-checkbox--checked').count() > 0


def selected(page):
    return [identity(row) for row in projects(page).all() if checked(row)]


def unique(locator, label):
    if locator.count() != 1:
        raise RuntimeError(f"{label}数量不为 1，已阻止操作")
    return locator


@contextmanager
def submitted(label):
    try:
        yield
    except Exception as exc:
        raise PendingSubmission(f"{label}结果未确认，请检查后台，勿直接重试。{exc}") from exc


class ProjectOps:
    def guard_account(self, account):
        self.check_stop()
        verify_account(self.page.url, account)

    def open_projects(self, account):
        self.check_stop()
        with self.timed_step(account, "打开账户并核对项目列表"):
            self.page.goto(f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={account}",
                           wait_until="domcontentloaded", timeout=60000)
            self.open_and_wait_for_interactive_manage_page(account)
            self.guard_account(account)
            self.page.locator(".oc-promotion-product-adinfo-name:visible").first.wait_for(timeout=8000)
            return identity(projects(self.page).first)

    def wait_evidence(self, account, predicate):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            self.guard_account(account)
            msg = self.get_visible_submit_message() or ""
            if "失败" in msg or "错误" in msg:
                raise RuntimeError(msg[:160])
            if predicate():
                return
            self.page.wait_for_timeout(200)
        raise RuntimeError("等待页面回读超时")

    def process_delete_project_account(self, account_id, allow_confirm_delete):
        page = self.page
        key = self.open_projects(account_id)
        with self.timed_step(account_id, f"核对首个项目 {key}"):
            if selected(page) or page.get_by_text(re.compile(r"已选\s*[1-9]\d*\s*个")).filter(visible=True).count():
                raise RuntimeError("页面已有勾选，停止删除")
            row = by_id(page, key)
            box = row.locator('td:first-child label.ovui-checkbox:visible')
            if not box.count():
                box = row.locator('td:first-child :is(input[type=checkbox],[role=checkbox]):visible')
            unique(box, "项目勾选框").click(timeout=3000)
            badge = page.get_by_text(re.compile(r"^已选\s*1\s*个(?:项目)?$")).filter(visible=True)
            badge.wait_for(timeout=3000)
            toolbar = badge.locator("xpath=ancestor::*[.//*[normalize-space(text())='删除']][1]")
            button = toolbar.get_by_text("删除", exact=True).filter(visible=True)
            if selected(page) != [key]:
                raise RuntimeError("所选项目与目标不一致")
            self.guard_account(account_id)
            unique(button, "批量删除按钮").click(timeout=3000)
            dialog = page.locator(MODAL).filter(has_text="删除")
            dialog.wait_for(timeout=6000)
            if not allow_confirm_delete:
                self.keep_browser_open = True
                self.status(account_id, "测试完成", "已打开确认框，未删除", note=key)
                return True
            text = dialog.inner_text()
            if not re.search(r"(?<!\d)1\s*个项目", text) or any(i != key for i in ID.findall(text)):
                raise RuntimeError("弹窗未明确对应 1 个目标项目，未删除")
            confirm = unique(dialog.get_by_role("button", name="确定", exact=True), "确认按钮")
            if selected(page) != [key] or not badge.is_visible():
                raise RuntimeError("提交前项目选择发生变化")
            self.guard_account(account_id)
            with submitted("删除项目"):
                confirm.click(timeout=3000)
                dialog.wait_for(state="hidden", timeout=6000)
                def absent():
                    if self.is_page_still_loading():
                        return False
                    if page.get_by_text(re.compile(r"^共\s*0\s*条记录$")).filter(visible=True).count():
                        return True
                    if not page.locator(".oc-promotion-product-adinfo-name:visible").count():
                        return False
                    keys = [identity(item) for item in projects(page).all()]
                    return bool(keys) and key not in keys
                self.wait_evidence(account_id, absent)
                page.reload(wait_until="domcontentloaded", timeout=30000)
                self.open_and_wait_for_interactive_manage_page(account_id)
                self.wait_evidence(account_id, absent)
        self.status(account_id, "已完成", "已核实删除项目", note=key)
        return True
