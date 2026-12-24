import time
from src.browser.browser_review import account_tabs
from src.features.boost.all_videos import AllVideos
from src.features.boost.boost_result import PendingSubmission, SubmissionReview, capture_task, confirm_submission
from src.features.boost.boost_flow import BoostFlow, validate_values, verify_account
from src.services.run_history import attach
from src.config import MANAGE_URL_PREFIX
from src.models.task import SkipAccount


class BoostAccount:
    def process_account(self, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history=False):
        self.check_stop()
        if self.keep_browser_open or self.page.is_closed():
            previous = self.page
            self.page = self.context.new_page()
            self.page.set_default_timeout(10_000)
            self.budget_guards.clear()
            if not previous.is_closed():
                try:
                    previous.close()
                    self.log("已释放上一账户标签页，仅保留当前账户。")
                except Exception as exc:
                    self.log(f"释放上一账户标签页失败：{exc}")
        self.keep_browser_open = True
        with account_tabs(self.page, account_id, self.log):
            return self._run_account(account_id, budget, duration, allow_submit, enable_boost_strength, verify_history)

    def _run_account(self, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history):
        self.status(account_id, "执行中", "准备开始")

        with self.timed_step(account_id, "打开账户链接"):
            self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)

        legacy = getattr(self.session, "legacy_single", False) is True
        with self.timed_step(account_id, "等待页面加载/登录"):
            if not legacy:
                self.open_and_wait_for_interactive_manage_page(account_id)
            elif not self.open_and_wait_for_manage_page(account_id):
                raise SkipAccount("未找到素材起量入口，请核对项目资格或页面变化")

        validate_values(budget, duration)
        verify_account(self.page.url, account_id)
        flow = BoostFlow(self.page, self.check_stop, self.log, self.spend_range)
        with flow.handle_guides():
            if not legacy:
                result = AllVideos(self, account_id).run(
                    budget, duration, enable_boost_strength, allow_submit, verify_history)
                if not result:
                    raise SkipAccount("所有项目均无可起量视频或入口不可用")
                return result
            return self.run_boost_form(flow, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history)

    def run_boost_form(self, flow, account_id, budget, duration, allow_submit, enable_boost_strength, verify_history=False):
        with self.timed_step(account_id, "悬停素材起量并新建任务"):
            self.open_material_scale_menu()
            item = self.find_new_task_menu_item()
            if item is None:
                raise RuntimeError("没有找到新建任务")
            if self.is_disabled_menu_item(item):
                raise SkipAccount("新建任务为灰色")
            self.check_stop()
            item.click(timeout=5000)
            flow.form.wait_for(timeout=15000)

        if self.session and self.session.resumed:
            prior = self.session.data["batches"]
            for b in prior:
                if b["key"]["account"] == account_id:
                    self.session.recover(flow.page,account_id,b["key"]["project"])
                    self.status(account_id,"已完成","原批次已处理，跳过重复提交")
                    return True
        with self.timed_step(account_id, f"按{self.spend_range}消耗降序添加最多 100 条视频"):
            selected = flow.add_top_videos()
        with self.timed_step(account_id, "填写并核对起量参数"):
            flow.fill(budget, duration, enable_boost_strength)
        guard = flow.controls.budget_guard
        # 真实提交仍需保存任务标识，以防明确超限后补交时重复创建。
        key = capture_task(flow, account_id, selected) if allow_submit or verify_history else None
        if self.session:
            self.session.scan(account_id,"首个项目",[{1:selected}],budget)
        after = attach(flow,self,key,selected) if allow_submit else None
        review = SubmissionReview(self, flow, key) if verify_history else guard
        try:
            if not flow.finish(account_id, selected, budget, duration, enable_boost_strength, allow_submit):
                self.budget_guards.append(review)
                self.status(account_id, "测试完成", "已填表，未提交",
                            note=f"已添加 {len(selected)} 条视频，{guard.label} {guard.amount} 元")
                return True
            self.log(f"{account_id}：已点击确定，{guard.label} {guard.amount} 元，等待平台结果。")
            result = confirm_submission(self, flow, key, selected, duration, enable_boost_strength,
                                        verify_history=verify_history)
        except PendingSubmission:
            self.budget_guards.append(review)
            raise
        except Exception as exc:
            if after and any(b["key"]["account"] == account_id for b in self.session.data["batches"]):
                raise PendingSubmission("点击后出现异常，禁止整户重试") from exc
            raise
        if after:
            after(result)
        self.status(account_id, "已完成", "账户处理完成", note=result)
        self.log(f"{account_id}：{result}。")
        return True

    def wait_for_submit_result(self, guard=None, *, reconcile=False):
        deadline = time.time() + (20 if reconcile else 30)
        while time.time() < deadline:
            self.check_stop()
            visible_message = self.get_visible_submit_message()
            if guard is not None and "创建成功" not in (visible_message or ""):
                changed = guard.poll()
                if changed:
                    if reconcile:
                        return "lowered"
                    raise RuntimeError(f"平台提示预算上限，已回填 {guard.amount} 元，未再次提交，请核对")
                if reconcile and changed is None and not (visible_message and "创建" in visible_message and "失败" in visible_message):
                    return "lookup"
            if visible_message and ("创建失败" in visible_message or ("失败" in visible_message and "创建" in visible_message)):
                if reconcile:
                    self.log(f"平台提示：{visible_message[:100]}")
                    return "rejected"
                raise RuntimeError(f"页面提示创建失败：{visible_message}")
            if visible_message and ("任务创建成功" in visible_message or "创建成功" in visible_message):
                return "success"
            time.sleep(0.25)
        if reconcile:
            return "lookup"
        raise PendingSubmission("提交结果待核实，请先查看后台任务，避免重复提交")

    def get_visible_submit_message(self):
        script = """
        () => {
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const selectors = [
            '[role="alert"]',
            '[class*="message"]',
            '[class*="Message"]',
            '[class*="toast"]',
            '[class*="Toast"]',
            '[class*="notification"]',
            '[class*="Notification"]',
            '.ovui-message',
            '.oc-message',
            '.arco-message',
            '.ant-message'
          ].join(',');
          const nodes = Array.from(document.querySelectorAll(selectors)).filter(visible);
          const texts = nodes.map(el => normalize(el.textContent)).filter(Boolean);
          return texts.find(text => text.includes('创建成功') || text.includes('任务创建成功') || text.includes('创建失败') || (text.includes('创建') && text.includes('失败'))) || '';
        }
        """
        return self.page.evaluate(script)
