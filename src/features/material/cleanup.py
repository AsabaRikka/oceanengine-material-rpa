import re
from src.features.boost.boost_result import PendingSubmission
from src.features.material.material_selection import MaterialSelector
from src.features.project.project_ops import identity, projects
from src.config import MANAGE_URL_PREFIX


class MaterialCleanup:
    def process_select_materials_account(self, account_id, confirm_delete=False):
        self.check_stop()
        if not self.close_materials:
            self.page = self.context.new_page()
        self.page.set_default_timeout(10_000)
        self.keep_browser_open = True
        with self.timed_step(account_id, "打开账户并等待加载"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
            self.open_and_wait_for_interactive_manage_page(account_id)
        with self.timed_step(account_id, "打开首个项目的视频素材"):
            self.guard_account(account_id)
            row = projects(self.page).first
            key = identity(row)
            row.locator(".oc-promotion-product-adinfo-name").click(timeout=5000)
            def check_target():
                self.guard_account(account_id)
                drawer = self.page.locator(".ovui-drawer:visible").filter(
                    has_text=re.compile(rf"项目ID\s*[:：]\s*{key}(?!\d)"))
                if drawer.count() != 1 or not drawer.filter(has_text="素材名称和ID").count():
                    raise RuntimeError("素材面板与项目不一致")
        with self.timed_step(account_id, "跨页勾选重复投放及审核不通过素材"):
            selector = MaterialSelector(self.page, self.stop_event, self.log)
            selector.guard = check_target
            result = selector.select_all_pages()
        note = (f"已勾选 {result['selected']} 条；重复投放 {result['duplicate']} 条，"
                f"审核不通过 {result['rejected']} 条（可重叠）；{result['pages']} 页")
        if confirm_delete:
            with self.timed_step(account_id, "核对并确认删除问题素材"):
                result['submitted_delete'] = selector.delete_selected(result, confirmed=True)
                if self.close_materials and result['submitted_delete']:
                    try:
                        self.page.locator(".ovui-modal:visible").filter(has_text="确定要删除吗").wait_for(state="hidden", timeout=10000)
                        check_target()
                        if set(result["materials"]).intersection(selector.scan_all_pages()):
                            raise RuntimeError("删除后列表仍有目标素材")
                    except Exception as exc:
                        raise PendingSubmission(f"请核实素材删除结果 {exc}") from exc
            if result['submitted_delete']:
                self.status(account_id, "已完成", "已核实删除" if self.close_materials else "已点击确定，未核实", note=note)
                self.log(f"{account_id}：已完成删除确认点击，自动关页={self.close_materials}。")
            else:
                self.status(account_id, "已完成", "没有问题素材，无需删除", note="未点击删除按钮")
                self.log(f"{account_id}：没有问题素材，无需删除。")
        else:
            self.status(account_id, "测试完成", "问题素材已勾选，未删除", note=note)
            self.log(f"{account_id}：{note}。自动关页={self.close_materials}。")
        return result
