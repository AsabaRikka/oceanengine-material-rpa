"""只根据当前起量表单的金额上限下调预算。"""
import re
import time
from decimal import Decimal


HINT = re.compile(r"预算(?:的?上限|不得超过|不能超过|不可超过|最高为)")
LIMIT = re.compile(
    HINT.pattern + r"(?:为|是)?[:：]?[¥￥]?"
    r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)(?:元)?(?=$|[。！!，；;])"
)


MINIMUM = re.compile(r"预算\s*(?:不能低于|不得低于|不可低于|不低于|不能小于|不得小于|最低为|下限)")


def parse_limit(message):
    text = re.sub(r"\s+", "", message)
    # 行内提示和抽屉底部的按钮有时被浏览器读成同一行。
    text = re.sub(r"(?:取消)?确定$", "", text)
    if MINIMUM.search(text):
        raise RuntimeError(f"平台预算校验失败：{text[:160]}（未自动调高预算）")
    if not HINT.search(text):
        return None
    matches = LIMIT.findall(text)
    if len(matches) != 1 or len(HINT.findall(text)) != 1:
        raise RuntimeError("预算上限提示不明确，未修改金额，请人工核对")
    cap = Decimal(matches[0].replace(",", ""))
    if cap <= 0:
        raise RuntimeError("预算上限不可用，已停止填表")
    return cap


class BudgetGuard:
    def __init__(self, field, label, requested, log):
        self.input = field.element_handle()
        self.label = label
        self.amount = requested
        self.log = log
        self.applied_cap = None

    def message(self):
        # 固定原输入节点，切换账户或重新打开抽屉后不再操作新表单。
        return self.input.evaluate("""el => {
            if (!el.isConnected || !el.getClientRects().length) return null;
            const drawer = el.closest('.ovui-drawer');
            if (!drawer) return '';
            const regions = [el.closest('.oc-row'), drawer.querySelector('.oc-drawer-footer')];
            return regions.filter(node => node && node.getClientRects().length)
                .flatMap(node => node.innerText.split('\\n'))
                .filter(line => /预算\\s*(的?上限|不得超过|不能超过|不可超过|最高为|不能低于|不得低于|不可低于|不低于|不能小于|不得小于|最低为|下限)/.test(line))
                .join('\\n');
        }""")

    def poll(self, wait_ms=0):
        """返回 None 表示表单已关闭，True 表示本次已回填。"""
        deadline = time.monotonic() + wait_ms / 1000
        while True:
            message = self.message()
            if message is None:
                return None
            cap = parse_limit(message)
            if cap is not None:
                break
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)
        current = self.input.input_value().strip().replace(",", "")
        if not re.fullmatch(r"\d+(?:\.\d+)?", current):
            raise RuntimeError("预算输入值无法核对，未自动修改")
        if cap == self.applied_cap == Decimal(current) == Decimal(self.amount):
            return False
        if cap >= min(Decimal(current), Decimal(self.amount)):
            raise RuntimeError("当前金额未超过提示上限，但页面仍报错，请检查预算")
        value = format(cap, "f")
        self.input.fill(value, timeout=3000)
        self.input.evaluate("el => el.blur()")
        time.sleep(0.3)
        if Decimal(self.input.input_value().replace(",", "")) != cap:
            raise RuntimeError("预算上限回填后金额不一致")
        remaining = parse_limit(self.message() or "")
        if remaining is not None and remaining != cap:
            raise RuntimeError("回填后上限发生变化，请人工核对")
        self.applied_cap = cap
        self.amount = value
        self.log(f"{self.label}超过页面上限，已从 {current} 元下调至 {value} 元并回读。")
        return True
