from dataclasses import dataclass, replace
from datetime import datetime
import re
from src.models.task import RANGES, validate_values


def rank_limit(all_videos, strict_rank, rank_count):
    """None 为全量，0 为可选前 100，正数为固定排名范围。"""
    if all_videos and strict_rank:
        raise ValueError("起量方式冲突，请重新选择")
    if strict_rank:
        if not re.fullmatch(r"[0-9]{1,9}", rank_count.strip()) or int(rank_count) < 1:
            raise ValueError("消耗排名请填正整数，最多 9 位")
        return int(rank_count)
    return None if all_videos else 0


def scope_label(limit):
    if limit is None:
        return "项目全素材起量"
    return f"前 {limit} · 不补位" if limit else "前 100 · 自动补位"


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
    strict_rank: bool = False
    rank_count: str = "100"

    @property
    def scope(self):
        try:
            return scope_label(rank_limit(self.all_videos, self.strict_rank, self.rank_count))
        except ValueError:
            return "请检查排名"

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
                    strict_rank=self.strict_rank, rank_count=self.rank_count,
                    enable_boost_strength=self.enable_boost_strength, verify_history=self.verify_history)

    def describe(self):
        scope = self.scope if self.all_videos else f"{self.spend_range}消耗{self.scope}"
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
            rank_limit(group.all_videos, group.strict_rank, group.rank_count)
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
