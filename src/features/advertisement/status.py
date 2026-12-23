from src.features.project.project_ops import ID, by_id, submitted, unique
from src.models.task import PendingSubmission


class AdStatus:
    def process_ad_toggle_account(self, account_id, target_state, allow_toggle):
        self.open_projects(account_id)
        target = target_state == "开启"
        def snapshot():
            self.guard_account(account_id)
            result = {}
            for item in self.get_ad_switch_descriptors():
                ids = ID.findall(item["text"])
                if len(ids) != 1 or ids[0] in result or type(item["enabled"]) is not bool:
                    raise RuntimeError("广告 ID 或开关状态无法确认")
                result[ids[0]] = item["enabled"]
            if not result:
                raise RuntimeError("广告列表为空，无法核实状态")
            return result
        original = snapshot()
        pending = [key for key, state in original.items() if state != target]
        if not allow_toggle:
            self.keep_browser_open = True
            self.status(account_id, "测试完成", "仅识别，未修改", note=f"当前页需修改 {len(pending)} 个")
            return True
        for key in pending:
            now = snapshot()
            if now.keys() != original.keys() or now[key] == target:
                raise PendingSubmission("广告列表或状态已变化，已中止")
            row = by_id(self.page, key)
            switch = row.locator('.ovui-switch:visible, [role="switch"]:visible, button[aria-checked]:visible')
            button = unique(switch, "目标开关")
            self.guard_account(account_id)
            with submitted("切换广告"):
                button.click(timeout=3000)
                self.wait_evidence(account_id, lambda: snapshot().get(key) == target)
        with submitted("回读广告状态"):
            if snapshot() != dict.fromkeys(original, target):
                raise RuntimeError("广告列表或状态不一致")
        self.status(account_id, "已完成", f"当前页广告已{target_state}", note=f"共 {len(original)} 个，修改 {len(pending)} 个")
        return True
