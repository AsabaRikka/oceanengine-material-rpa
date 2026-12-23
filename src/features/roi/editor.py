import re
from decimal import Decimal
from src.features.project.project_ops import ID, MODAL, by_id, submitted, unique

ROI = re.compile(r"(?:项目)?ROI\s*系数\s*[:：]?\s*([0-9.]+)")


class RoiEditor:
    def process_roi_account(self, account_id, roi_value, allow_submit):
        page = self.page
        key = self.open_projects(account_id)
        with self.timed_step(account_id, f"核对项目 {key} ROI"):
            row = by_id(page, key)
            def read():
                values = ROI.findall(by_id(page, key).inner_text())
                if len(values) != 1:
                    raise RuntimeError("无法读出唯一的 ROI 系数")
                return Decimal(values[0])
            target = Decimal(roi_value)
            if read() == target:
                self.status(account_id, "已完成", "ROI 已符合目标", note=key)
                return True
            row.hover(timeout=3000)
            label = row.get_by_text(re.compile(r"^(?:项目)?ROI\s*系数")).first
            editor = label.locator("xpath=ancestor-or-self::*[.//iconpark-icon or .//*[contains(@class,'edit')] or .//button][1]")
            if "预算" in editor.inner_text(timeout=3000):
                raise RuntimeError("ROI 编辑区域与预算无法区分")
            edit = editor.locator("iconpark-icon:visible, [class*=edit]:visible, button:visible")
            unique(edit, "ROI 编辑按钮").click(timeout=3000)
            dialog = page.locator(MODAL).filter(has_text="ROI")
            dialog.wait_for(timeout=5000)
            field = unique(dialog.locator("input:visible:not([readonly]):not([disabled])"), "ROI 输入框")
            field.fill(roi_value)
            field.blur()
            if not allow_submit:
                self.keep_browser_open = True
                self.status(account_id, "测试完成", "ROI 已填写，未提交", note=key)
                return True
            confirm = unique(dialog.get_by_role("button", name="确定", exact=True), "ROI 确认按钮")
            by_id(page, key)
            if Decimal(field.input_value()) != target or any(i != key for i in ID.findall(dialog.inner_text())):
                raise RuntimeError("ROI 回读或项目 ID 不符")
            self.guard_account(account_id)
            with submitted("修改 ROI"):
                confirm.click(timeout=3000)
                dialog.wait_for(state="hidden", timeout=6000)
                self.wait_evidence(account_id, lambda: read() == target)
                page.reload(wait_until="domcontentloaded", timeout=30000)
                self.open_and_wait_for_interactive_manage_page(account_id)
                self.wait_evidence(account_id, lambda: read() == target)
        self.status(account_id, "已完成", "ROI 回读一致", note=f"{key} ROI={target}")
        return True
