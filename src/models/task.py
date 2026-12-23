"""跨任务共享的参数、标识、进度事件和校验。"""
from dataclasses import dataclass, asdict
from decimal import Decimal
import re
from urllib.parse import parse_qs, urlsplit

PAST_DAYS = {"过去7天（不含今天）": 7, "最近30天（不含今天）": 30}
RANGES = ("今天", *PAST_DAYS, "本月")


class SkipAccount(Exception):
    pass

class PendingSubmission(RuntimeError):
    """点击后没有可靠结论，禁止进入批量重试。"""


class PageSizeError(RuntimeError):
    """未选材前的分页初始化失败，允许重新打开一次空表单。"""


def validate_values(budget, hours):
    for name, value in (("起量预算", budget), ("调控时长", hours)):
        if not re.fullmatch(r"\d+(?:\.\d+)?", value) or Decimal(value) <= 0:
            raise ValueError(f"{name}须为正数")
    if not Decimal("0.5") <= Decimal(hours) <= 24:
        raise ValueError("调控时长须在 0.5 至 24 小时之间")


def verify_account(url, account):
    loc = urlsplit(url)
    if loc.hostname != "ad.oceanengine.com" or parse_qs(loc.query).get("aadvid") != [str(account)]:
        raise RuntimeError("当前页面与目标账户不一致")

@dataclass(frozen=True)
class TaskKey:
    account: str
    project: str
    name: str
    count: int
    started: float

@dataclass(frozen=True)
class Progress:
    account_id: str
    seq: int | None
    total: int
    status: str
    step: str
    elapsed: str
    note: str
    event_time: float

    def payload(self):
        return asdict(self)


@dataclass(frozen=True)
class BoostOptions:
    budget: str
    duration: str
    allow_submit: bool
    strength: bool
    verify_history: bool

    def worker_args(self):
        return self.budget, self.duration, self.allow_submit, self.strength, self.verify_history

    def launch_args(self, accounts, chrome):
        return (accounts, self.budget, self.duration, chrome, self.allow_submit,
                self.strength, self.verify_history)
