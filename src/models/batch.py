from dataclasses import dataclass, replace
from datetime import datetime
import re
from src.models.task import RANGES, validate_values


@dataclass(frozen=True)
class Batch:
    name: str
    raw: str
    budget: str
    duration: str
    start: str
    spend_range: str
    all_videos: bool
    enable_boost_strength: bool
    verify_history: bool

    def accounts(self):
        return list(dict.fromkeys(re.findall("[^\\s,，;；]+", self.raw)))

    def due(self, now):
        if not self.start:
            return None
        if not re.fullmatch(r"(?:\d{4}-\d\d-\d\d )?\d\d:\d\d", self.start):
            raise ValueError("开始时间请填 HH:MM 或 YYYY-MM-DD HH:MM")
        stamp = self.start if " " in self.start else f"{now:%Y-%m-%d} {self.start}"
        try:
            value = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("开始时间无效") from None
        if value < now.replace(second=0, microsecond=0):
            raise ValueError("开始时间已过，请改时间或留空顺延")
        return value

    def settings(self, shared):
        return dict(shared, budget=self.budget, duration=self.duration,
                    spend_range=self.spend_range, all_videos=self.all_videos,
                    enable_boost_strength=self.enable_boost_strength, verify_history=self.verify_history)

    def describe(self):
        scope = "全项目视频" if self.all_videos else self.spend_range
        return (f"{self.name} · {len(self.accounts())} 户 · {self.budget} 元/任务 · "
                f"{self.duration} 小时 · {scope} · {self.start or '顺序执行'}")


def validate(groups, now):
    seen, times = {}, []
    if not groups:
        raise ValueError("至少需要一个批次")
    for i, group in enumerate(groups, 1):
        try:
            if not group.name or len(group.name)>30:
                raise ValueError("名称请填 1 至 30 个字")
            validate_values(group.budget, group.duration)
            if group.spend_range not in RANGES:
                raise ValueError("消耗范围无效")
            times.append(group.due(now))
            ids = group.accounts()
            if not ids:
                raise ValueError("请填写账户 ID")
            for account in ids:
                if not re.fullmatch("[0-9]+", account):
                    raise ValueError(f"账户 ID 格式错误 {account[:30]}")
                if account in seen:
                    raise ValueError(f"账户 {account} 与第 {seen[account]} 批重复")
                seen[account] = i
        except ValueError as exc:
            raise ValueError(f"第 {i} 批 · {exc}") from exc
    return times


def retry_groups(groups, ids):
    wanted = set(ids)
    result = []
    for g in groups:
        raw = "\n".join(a for a in g.accounts() if a in wanted)
        if raw:
            result.append(replace(g, raw=raw, start=""))
    return result
