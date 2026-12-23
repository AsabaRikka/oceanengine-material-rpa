import time


class PageControls:
    def open_material_scale_menu(self):
        self.check_stop()
        self.page.get_by_role("button", name="素材起量", exact=True).first.hover(timeout=8000)
        self.wait_for_new_task_menu(timeout_ms=5000)

    def has_material_scale_button(self):
        button = self.page.get_by_role("button", name="素材起量", exact=True).first
        return button.is_visible()

    def wait_for_new_task_menu(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            if self.find_new_task_menu_item() is not None:
                return
            time.sleep(0.15)
        raise RuntimeError("没有出现“新建任务”菜单项")

    def find_new_task_menu_item(self):
        script = """
        text => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
          };
          const poppers = Array.from(document.querySelectorAll(
            '.ovui-dropdown__popper--show, .ovui-dropdown-content, .ovui-popper, .oc-dropdown-menu, .oc-popover, .arco-trigger-popup, .ant-dropdown, [role="menu"]'
          )).filter(visible);
          const scopes = poppers.length ? poppers : [document];
          for (const scope of scopes) {
            const items = Array.from(scope.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"]'));
            const item = items.find(el => normalize(el.textContent) === text && visible(el));
            if (item) return item;
          }
          const fallback = Array.from(document.querySelectorAll('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"], div, span'))
            .filter(visible)
            .find(el => normalize(el.textContent) === text);
          if (fallback) {
            return fallback.closest('[data-auto-id^="OCDropdownItem_"], .ovui-dropdown-item, [role="menuitem"], li, button, [role="button"]') || fallback;
          }
          return null;
        }
        """
        return self.page.evaluate_handle(script, "新建任务").as_element()

    def is_disabled_menu_item(self, element):
        return bool(
            element.evaluate(
                """
                el => {
                  const cls = String(el.className || '').toLowerCase();
                  const style = window.getComputedStyle(el);
                  return el.disabled === true || el.getAttribute('aria-disabled') === 'true' || cls.includes('disabled') || style.cursor === 'not-allowed';
                }
                """
            )
        )

    def is_disabled_button(self, element):
        return bool(
            element.evaluate(
                """
                el => {
                  const target = el.closest('button, [role="button"]') || el;
                  const cls = String(target.className || el.className || '').toLowerCase();
                  const style = window.getComputedStyle(target);
                  return target.disabled === true
                    || target.getAttribute('aria-disabled') === 'true'
                    || cls.includes('disabled')
                    || cls.includes('is-disabled')
                    || style.cursor === 'not-allowed'
                    || style.pointerEvents === 'none';
                }
                """
            )
        )

    def get_ad_switch_descriptors(self):
        script = """
        () => {
          const normalize = value => String(value || '').replace(/\\s+/g, ' ').trim();
          const visible = el => {
            if (!el || !el.getBoundingClientRect) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0
              && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
          };
          const enabled = el => {
            const node = el.closest('.oc-switch, .ovui-switch, [role="switch"], button[aria-checked]') || el;
            const checked = normalize(node.getAttribute('aria-checked') || el.getAttribute('aria-checked')).toLowerCase();
            if (checked === 'true') return true;
            if (checked === 'false') return false;
            const input = node.querySelector('input[type="checkbox"]') || (node.matches('input[type="checkbox"]') ? node : null);
            if (input) return !!input.checked;
            const cls = normalize(node.className || el.className || '').toLowerCase();
            if (/\\b(checked|open|active|on)\\b/.test(cls)) return true;
            if (/\\b(off|close|closed|disabled)\\b/.test(cls)) return false;
            const style = window.getComputedStyle(node);
            if (style.backgroundColor.includes('0, 85, 255') || style.backgroundColor.includes('22, 100, 255')) return true;
            const knob = node.querySelector('.ovui-switch__handle, [class*="handle"], [class*="Handler"]');
            if (knob) {
              const rect = node.getBoundingClientRect();
              const knobRect = knob.getBoundingClientRect();
              return (knobRect.left + knobRect.right) / 2 > (rect.left + rect.right) / 2;
            }
            return null;
          };
          const selectors = "[role='row'], tr, .arco-table-tr, .ovui-tr, [class*='table-row'], [class*='tableRow']";
          const rows = Array.from(document.querySelectorAll(selectors)).filter(visible);
          const seen = new Set();
          const result = [];
          for (const row of rows) {
            const text = normalize(row.textContent);
            const switchNodes = Array.from(row.querySelectorAll(
              '.oc-switch, .ovui-switch, [role="switch"], button[aria-checked]'
            )).filter(visible);
            const sw = switchNodes.find(item => item.matches('.ovui-switch, [role="switch"], button[aria-checked]')) || switchNodes[0];
            if (!sw || seen.has(sw)) continue;
            if (text.includes('项目名称') && !text.includes('ID:')) continue;
            if (!/ID\\s*[:：]\\s*\\d+/.test(text)) continue;
            seen.add(sw);
            result.push({enabled: enabled(sw), text: text.slice(0, 260)});
          }
          return result.map((item, row_index) => ({...item, row_index}));
        }
        """
        return self.page.evaluate(script)
