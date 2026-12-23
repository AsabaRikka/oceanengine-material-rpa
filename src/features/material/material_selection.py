import re
import time


def problem_reasons(status, diagnosis):
    compact = lambda text: re.sub(r"\s+", "", text or "")
    reasons = []
    if "重复投放" in compact(diagnosis):
        reasons.append("重复投放")
    if "审核不通过" in compact(status):
        reasons.append("审核不通过")
    return reasons


class MaterialSelector:
    """素材选择与受保护删除；不操作投放开关。"""

    def __init__(self, page, stop_event, log):
        self.guard = None
        self.page = page
        self.stop_event = stop_event
        self.log = log

    def check_stop(self):
        if self.stop_event.is_set():
            raise RuntimeError("用户停止执行")

    def drawer(self):
        return self.page.locator(".ovui-drawer:visible").filter(has_text="素材名称和ID").last

    def read_rows(self):
        return self.drawer().evaluate("""drawer => {
          const headers = Array.from(drawer.querySelectorAll('thead tr'))
            .map(row => Array.from(row.cells).map(cell => cell.innerText.trim()))
            .find(values => values.includes('素材名称和ID'));
          if (!headers) throw new Error('找不到素材表头');
          const name = headers.indexOf('素材名称和ID');
          const status = headers.indexOf('素材状态');
          const diagnosis = headers.indexOf('素材诊断');
          if (status < 0 || diagnosis < 0) throw new Error('素材状态或素材诊断列缺失');
          return Array.from(drawer.querySelectorAll('tbody tr')).flatMap(row => {
            const cells = Array.from(row.cells);
            const text = cells[name]?.innerText || '';
            const id = text.match(/素材ID\\s*[:：]\\s*(\\d+)/)?.[1];
            if (!id) return [];
            const checkbox = cells[0]?.querySelector('input[type="checkbox"]');
            if (!checkbox) throw new Error('素材选择框缺失：' + id);
            return [{id, status: cells[status].innerText,
              diagnosis: cells[diagnosis].innerText, checked: checkbox.checked,
              disabled: checkbox.disabled}];
          });
        }""")

    def wait_rows(self, old_ids=None, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check_stop()
            drawer = self.drawer()
            if drawer.count():
                text = drawer.inner_text()
                if "加载失败" in text:
                    raise RuntimeError("素材列表加载失败")
                if "加载中" not in text:
                    rows = self.read_rows()
                    if rows and (old_ids is None or [row['id'] for row in rows] != old_ids):
                        return rows
                    if old_ids is None and ("暂无数据" in text or re.search(r"共\s*0\s*条记录", text)):
                        return []
            if self.stop_event.wait(0.2):
                self.check_stop()
        raise RuntimeError("素材列表加载超时（20秒）")

    def select_all_pages(self):
        rows = self.wait_rows()
        seen = set()
        matched = {}
        rejected = set()
        duplicate = set()
        disabled = []
        all_ids = set()
        page_number = 1
        while True:
            self.check_stop()
            signature = tuple(row['id'] for row in rows)
            if signature and signature in seen:
                raise RuntimeError("分页重复，已停止以防漏选")
            seen.add(signature)
            for item in rows:
                self.check_stop()
                all_ids.add(item['id'])
                reasons = problem_reasons(item['status'], item['diagnosis'])
                if not reasons:
                    continue
                if '重复投放' in reasons:
                    duplicate.add(item['id'])
                if '审核不通过' in reasons:
                    rejected.add(item['id'])
                if item['disabled']:
                    disabled.append(item['id'])
                    continue
                row = self.drawer().locator('tbody tr').filter(
                    has_text=re.compile(r"素材ID\s*[:：]\s*" + re.escape(item['id']) + r"(?!\d)")
                )
                if row.count() != 1:
                    raise RuntimeError(f"素材行定位不唯一：{item['id']}")
                checkbox = row.locator('td').first.locator('input[type="checkbox"]')
                if not checkbox.is_checked():
                    self.check_stop()
                    row.locator('td').first.locator('label.ovui-checkbox').click(timeout=3000)
                    if not checkbox.is_checked():
                        raise RuntimeError(f"素材勾选未生效：{item['id']}")
                matched[item['id']] = reasons
            self.log(f"第 {page_number} 页检查 {len(rows)} 条，累计勾选 {len(matched)} 条问题素材。")
            # 已观察的分页结构：下一页图标位于最后一个 li 内。
            next_page = self.drawer().locator('li.ovui-page-turner__item').filter(
                has=self.page.locator('.ovui-page-turner__next-icon')
            )
            if not next_page.count() or 'disabled' in (next_page.get_attribute('class') or ''):
                break
            old_ids = [item['id'] for item in rows]
            self.check_stop()
            next_page.click(timeout=3000)
            rows = self.wait_rows(old_ids)
            page_number += 1
        if disabled:
            raise RuntimeError(f"有 {len(disabled)} 条问题素材选择框不可用：{', '.join(disabled[:5])}")
        selected_text = self.drawer().inner_text()
        selected_count = re.search(r"已选\s*(\d+)\s*个", selected_text)
        if matched and (not selected_count or int(selected_count.group(1)) < len(matched)):
            raise RuntimeError("跨页勾选数量校验失败，页面可能未保留前页选择")
        return {"selected": len(matched), "duplicate": len(duplicate),
                "rejected": len(rejected), "pages": page_number, "materials": matched,
                "all_ids": sorted(all_ids)}

    def scan_all_pages(self):
        self.check_stop()
        drawer = self.drawer()
        active = drawer.locator('.ovui-page-turner__item--active')
        if active.count() and active.inner_text().strip() != '1':
            old_ids = [row['id'] for row in self.read_rows()]
            drawer.locator('li.ovui-page-turner__item').filter(has_text=re.compile(r'^1$')).click(timeout=3000)
            self.wait_rows(old_ids)
        rows = self.wait_rows()
        result = {}
        seen = set()
        while True:
            self.check_stop()
            signature = tuple(row['id'] for row in rows)
            if signature and signature in seen:
                raise RuntimeError('素材核验时分页重复，未继续删除')
            seen.add(signature)
            for row in rows:
                result[row['id']] = row
            next_page = self.drawer().locator('li.ovui-page-turner__item').filter(
                has=self.page.locator('.ovui-page-turner__next-icon')
            )
            if not next_page.count() or 'disabled' in (next_page.get_attribute('class') or ''):
                return result
            next_page.click(timeout=3000)
            rows = self.wait_rows([row['id'] for row in rows])

    @staticmethod
    def validate_delete_selection(expected_ids, rows):
        expected_ids = set(expected_ids)
        selected = {key for key, row in rows.items() if row['checked']}
        if selected != expected_ids:
            raise RuntimeError('删除已阻止：所选素材与本次问题素材名单不一致'
                               f'（缺少目标 {len(expected_ids - selected)} 条，额外选中 {len(selected - expected_ids)} 条）')
        for key in selected:
            row = rows[key]
            if row['disabled'] or not problem_reasons(row['status'], row['diagnosis']):
                raise RuntimeError(f'删除已阻止：素材状态变化或不可删除：{key}')

    def delete_selected(self, selection, confirmed=False):
        if not confirmed:
            self.log('未勾选确认删除，仅保留素材选择。')
            return 0
        self.check_stop()
        expected = set(selection['materials'])
        if not expected:
            self.log('没有问题素材，不点击删除。')
            return 0
        self.log(f'删除前跨页核验 {len(expected)} 条问题素材，排除额外勾选。')
        before = self.scan_all_pages()
        self.validate_delete_selection(expected, before)
        original_ids = set(selection['all_ids'])
        current_ids = set(before)
        if current_ids != original_ids:
            self.log('列表中的非目标素材有变化，目标 ID、勾选及问题状态已核验一致，继续提交。'
                     f'（列表新增 {len(current_ids - original_ids)} 条、移除 {len(original_ids - current_ids)} 条）')
        drawer = self.drawer()
        count = re.search(r'已选\s*(\d+)\s*个', drawer.inner_text())
        if not count or int(count.group(1)) != len(expected):
            raise RuntimeError('删除已阻止：页面选择总数不一致')
        self.check_stop()
        drawer.get_by_text('删除', exact=True).click(timeout=3000)
        dialog = self.page.locator('.ovui-modal:visible').filter(has_text='确定要删除吗')
        dialog.wait_for(state='visible', timeout=8000)
        text = dialog.inner_text()
        count = re.search(r'所选的\s*(\d+)\s*个素材', text)
        if not count or int(count.group(1)) != len(expected):
            dialog.get_by_role('button', name='取消', exact=True).click(timeout=3000)
            raise RuntimeError('删除已阻止：确认弹窗的素材数量不一致')
        self.check_stop()
        # 最终确认只点击一次；超时也不自动重试提交。
        if self.guard:
            self.guard()
        self.check_stop()
        from src.features.project.project_ops import submitted
        with submitted("删除素材"):
            dialog.get_by_role('button', name='确定', exact=True).click(timeout=3000)
        self.log(f'已点击确定提交 {len(expected)} 条素材删除，按任务完成处理；不等待后台结果。')
        return len(expected)
