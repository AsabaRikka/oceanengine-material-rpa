import re
import time
from src.browser.login_recovery import LoginRecovery
from src.features.boost.boost_flow import verify_account
from src.config import MANAGE_URL_PREFIX


class ManagePage:
    def open_and_wait_for_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                return self.wait_for_manage_page_ready(account_id, load_timeout_seconds=20)
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
                    continue
                raise RuntimeError("界面加载超时")
        return False

    def open_and_wait_for_interactive_manage_page(self, account_id):
        for attempt in range(1, 3):
            try:
                self.wait_for_manage_page_interactive(account_id, load_timeout_seconds=20)
                return
            except TimeoutError:
                if attempt == 1:
                    self.log(f"{account_id}：界面加载超过 20 秒，刷新后重试一次。")
                    self.page.goto(f"{MANAGE_URL_PREFIX}{account_id}", wait_until="domcontentloaded", timeout=30_000)
                    continue
                raise RuntimeError("界面加载超时")

    def wait_for_manage_page_interactive(self, account_id, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        recovery = LoginRecovery(self.page, MANAGE_URL_PREFIX + str(account_id), self.log)
        login_deadline = time.time() + 300
        loading_started_at = None
        stable_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.page.is_closed():
                raise RuntimeError("任务页已关闭")
            recovering = recovery.poll()
            if recovering and not recovery.waiting and not recovery.returned:
                if loading_started_at is None:
                    loading_started_at = time.time()
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    raise TimeoutError("登录中转页未响应")
                time.sleep(.5)
                continue
            if recovering or self.close_activation_time_modal():
                loading_started_at = None
                stable_started_at = None
                time.sleep(0.5)
                continue
            on_target = self.page.url.startswith(MANAGE_URL_PREFIX.split("?")[0])
            if on_target:
                verify_account(self.page.url, account_id)
            if self.page.get_by_text(re.compile(r"^(无权访问该账户|暂无该账户权限|账户已被封禁|无权限访问该账户)$")).filter(visible=True).count():
                raise RuntimeError("账户无权限或已停用，请检查登录账户")
            manage_loaded = self.is_manage_page_loaded()
            page_loading = self.is_page_still_loading()
            if not on_target:
                stable_started_at = None
                if loading_started_at is None:
                    loading_started_at = time.time()
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    raise TimeoutError("未进入目标管理页面")
                time.sleep(.5)
                continue
            if not manage_loaded or page_loading:
                stable_started_at = None
                if loading_started_at is None:
                    loading_started_at = time.time()
                    self.log("页面仍在加载中，等待加载完成...")
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    self.log(f"{account_id}：管理页等待超时，识别到管理内容={manage_loaded}，加载中={page_loading}")
                    raise TimeoutError("界面加载超时")
                time.sleep(1)
                continue
            if manage_loaded:
                loading_started_at = None
                if stable_started_at is None:
                    stable_started_at = time.time()
                elif time.time() - stable_started_at >= 0.4:
                    return
            time.sleep(.2 if manage_loaded else .5)
        raise RuntimeError("等待页面加载超时：5 分钟内没有进入投放管理页面")

    def wait_for_manage_page_ready(self, account_id, load_timeout_seconds=20):
        self.log("如果浏览器停在登录页，请在弹出的浏览器里完成登录；工具会自动继续。")
        recovery = LoginRecovery(self.page, MANAGE_URL_PREFIX + str(account_id), self.log)
        login_deadline = time.time() + 300
        page_ready_at = None
        loading_started_at = None
        while time.time() < login_deadline:
            self.check_stop()
            if self.page.is_closed():
                raise RuntimeError("任务页已关闭")
            if recovery.poll() or self.close_activation_time_modal():
                page_ready_at = None
                loading_started_at = None
                time.sleep(0.5)
                continue
            if self.page.url.startswith(MANAGE_URL_PREFIX.split("?")[0]):
                verify_account(self.page.url, account_id)
            if self.page.get_by_text(re.compile(r"^(无权访问该账户|暂无该账户权限|账户已被封禁|无权限访问该账户)$")).filter(visible=True).count():
                raise RuntimeError("账户无权限或已停用，请检查登录账户")
            manage_loaded = self.is_manage_page_loaded()
            page_loading = self.is_page_still_loading()
            if manage_loaded and page_loading:
                if loading_started_at is None:
                    loading_started_at = time.time()
                    self.log("页面仍在加载中，等待加载完成...")
                elif time.time() - loading_started_at >= load_timeout_seconds:
                    raise TimeoutError("界面加载超时")
                time.sleep(1)
                continue
            if manage_loaded:
                loading_started_at = None
                if self.has_material_scale_button():
                    return True
                if self.has_project_table_finished_loading():
                    if page_ready_at is None:
                        page_ready_at = time.time()
                        self.log("页面已加载完成，正在检查是否存在素材起量按钮...")
                    elif time.time() - page_ready_at >= 8:
                        self.close_activation_time_modal()
                        return False
            time.sleep(.2 if manage_loaded else .5)
        raise RuntimeError("等待页面加载超时：5 分钟内没有进入投放管理页面")

    def close_activation_time_modal(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const text = document.body ? normalize(document.body.innerText || '') : '';
          if (!text.includes('激活时间窗')) return false;

          const buttons = Array.from(document.querySelectorAll('button, [role="button"]')).filter(visible);
          const noUse = buttons.find(el => normalize(el.textContent).includes('暂时不用'));
          if (noUse) {
            noUse.click();
            return true;
          }

          const closeCandidates = Array.from(document.querySelectorAll(
            '[aria-label="Close"], [aria-label="close"], [aria-label="关闭"], [class*="close"], [class*="Close"], [class*="modal-close"], svg, i, span, button'
          )).filter(visible).map(el => {
            const rect = el.getBoundingClientRect();
            return {
              el,
              text: normalize(el.textContent),
              cls: String(el.className || '').toLowerCase(),
              aria: String(el.getAttribute('aria-label') || '').toLowerCase(),
              rect,
            };
          });
          const explicitClose = closeCandidates.find(item =>
            item.text === '×' || item.text === 'x' || item.text === '关闭' || item.cls.includes('close') || item.aria.includes('close') || item.aria.includes('关闭')
          );
          if (explicitClose) {
            explicitClose.el.click();
            return true;
          }

          const dialogNodes = Array.from(document.querySelectorAll('[role="dialog"], [class*="modal"], [class*="Modal"], div')).filter(visible)
            .filter(el => normalize(el.textContent).includes('激活时间窗'))
            .map(el => ({ el, rect: el.getBoundingClientRect(), len: normalize(el.textContent).length }))
            .filter(item => item.rect.width >= 300 && item.rect.height >= 160)
            .sort((a, b) => a.len - b.len);
          const dialog = dialogNodes[0];
          if (!dialog) return false;

          const x = dialog.rect.right - 44;
          const y = dialog.rect.top + 42;
          const target = document.elementFromPoint(x, y);
          if (target) {
            const options = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0 };
            target.dispatchEvent(new PointerEvent('pointerdown', options));
            target.dispatchEvent(new MouseEvent('mousedown', options));
            target.dispatchEvent(new PointerEvent('pointerup', options));
            target.dispatchEvent(new MouseEvent('mouseup', options));
            target.dispatchEvent(new MouseEvent('click', options));
            if (typeof target.click === 'function') target.click();
            return true;
          }
          return false;
        }
        """
        try:
            for _ in range(3):
                if self.page.evaluate(script):
                    self.log("已关闭‘激活时间窗’弹窗。")
                    time.sleep(0.6)
                    if not self.has_activation_time_modal():
                        return True
                else:
                    return False
        except Exception:
            return False
        return not self.has_activation_time_modal()

    def has_activation_time_modal(self):
        script = """
        () => {
          const text = document.body ? String(document.body.innerText || '') : '';
          return text.includes('激活时间窗');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def is_manage_page_loaded(self):
        script = """
        () => {
          const text = document.body ? document.body.innerText || '' : '';
          return text.includes('数据概览') || text.includes('新建项目') || text.includes('项目名称') || text.includes('共') && text.includes('记录');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def is_page_still_loading(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0
              && rect.height > 0
              && style.display !== 'none'
              && style.visibility !== 'hidden'
              && style.opacity !== '0';
          };
          const nodes = Array.from(document.querySelectorAll(
            '.ovui-spin, .ovui-loading, .arco-spin, .ant-spin, [class*="loading"], [class*="Loading"], [class*="spin"], [class*="Spin"]'
          )).filter(visible);
          if (nodes.some(el => normalize(el.textContent).includes('加载中'))) return true;
          const text = document.body ? normalize(document.body.innerText || '') : '';
          return text.includes('加载中...');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False

    def has_project_table_finished_loading(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const text = document.body ? normalize(document.body.innerText || '') : '';
          if (text.includes('加载中')) return false;
          return text.includes('项目名称') || text.includes('新建项目') || text.includes('暂无数据') || text.includes('共') && text.includes('项');
        }
        """
        try:
            return bool(self.page.evaluate(script))
        except Exception:
            return False
