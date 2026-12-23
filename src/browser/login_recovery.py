"""通过巨量引擎官方登录页恢复当前账户导航，不读取或复制登录凭据。"""
from urllib.parse import urlsplit


LOGIN = "https://business.oceanengine.com/login?appKey=51"
BUSINESS = "business.oceanengine.com"
TRANSFER = "/bp/api/common/transfer"


def business_path(url):
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname == BUSINESS:
        return parts.path.rstrip("/")
    return None


class LoginRecovery:
    def __init__(self, page, target, log):
        self.page = page
        self.target = target
        self.log = log
        self.waiting = False
        self.opened_login = False
        self.returned = False
        self.initial_tabs = set(page.context.pages)

    def poll(self):
        """返回 True 时暂缓识别投放管理页，下一轮继续检查。"""
        path = business_path(self.page.url)
        if path == TRANSFER:
            if self.page.get_by_text("未解析出user", exact=False).count() == 0:
                return True
            if self.opened_login or self.returned:
                raise RuntimeError("登录后仍未识别到用户，请检查巨量工作台登录状态后重试")
            self.log("登录中转页未识别到用户，正在打开官方登录页，请在浏览器内完成登录。")
            self.waiting = self.opened_login = True
            self.page.goto(LOGIN, wait_until="domcontentloaded", timeout=60000)
            return True

        if path in ("/login", "/ebp/home"):
            if self.returned:
                raise RuntimeError("返回目标账户后仍需登录，请检查账户访问权限")
            self.waiting = True
        if not self.waiting or path is None:
            return False

        # 仅识别本页或本轮登录新开的工作台，忽略原先打开的其他账户标签。
        pages = [self.page] + [p for p in self.page.context.pages if p not in self.initial_tabs]
        if any((business_path(p.url) or "").startswith("/ebp/") for p in pages):
            self.log("已进入工作台，正在返回原目标账户。")
            self.waiting = False
            self.returned = True
            self.page.goto(self.target, wait_until="domcontentloaded", timeout=60000)
            return True
        return True
