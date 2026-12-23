from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re


SCHEDULE_MODE_INTERVAL = "interval"
SCHEDULE_MODE_DAILY_TIMES = "daily_times"


def parse_positive_int(raw, field_name, minimum=1, maximum=1440):
    text = str(raw if raw is not None else "").strip()
    if not text or not re.fullmatch(r"\d+", text):
        raise ValueError(f"{field_name}请输入 {minimum} 到 {maximum} 之间的整数。")
    value = int(text)
    if value < minimum or value > maximum:
        raise ValueError(f"{field_name}必须在 {minimum} 到 {maximum} 之间。")
    return value


def parse_schedule_times(raw):
    text = (raw or "").strip()
    if not text:
        raise ValueError("请输入至少一个定时时间点，例如：09:00, 12:00, 18:00")
    tokens = [item for item in re.split(r"[\s,，;；]+", text) if item]
    if not tokens:
        raise ValueError("请输入至少一个定时时间点，例如：09:00, 12:00, 18:00")
    parsed = []
    seen = set()
    for token in tokens:
        normalized = token.replace("：", ":")
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", normalized)
        if not match:
            raise ValueError(f"时间点格式不正确：{token}（请使用 HH:MM，例如 09:30）")
        hour = int(match.group(1))
        minute = int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"时间点超出范围：{token}（小时 00-23，分钟 00-59）")
        key = (hour, minute)
        if key not in seen:
            seen.add(key)
            parsed.append(key)
    parsed.sort()
    return parsed


def format_schedule_times(times):
    return ", ".join(f"{hour:02d}:{minute:02d}" for hour, minute in times)


def compute_next_run_time(mode, interval_minutes=60, schedule_times=None, now=None):
    current = now if now is not None else datetime.now()
    if mode == SCHEDULE_MODE_INTERVAL:
        minutes = parse_positive_int(interval_minutes, "循环间隔（分钟）", minimum=1, maximum=1440)
        return current + timedelta(minutes=minutes)
    if mode == SCHEDULE_MODE_DAILY_TIMES:
        slots = list(schedule_times or [])
        if not slots:
            raise ValueError("定点定时模式下必须至少配置一个时间点。")
        slots.sort()
        for hour, minute in slots:
            candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate > current:
                return candidate
        next_day = (current + timedelta(days=1)).replace(
            hour=slots[0][0], minute=slots[0][1], second=0, microsecond=0
        )
        return next_day
    raise ValueError(f"不支持的定时模式：{mode}")


def format_countdown(seconds):
    remaining = max(0, int(round(seconds)))
    hours, rem = divmod(remaining, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass
class ScheduleConfig:
    repeat_enabled: bool = False
    mode: str = SCHEDULE_MODE_INTERVAL
    interval_minutes: int = 60
    schedule_times: list[tuple[int, int]] = field(default_factory=lambda: [(9, 0), (12, 0), (15, 0), (18, 0), (21, 0)])
    run_immediately: bool = True
    auto_retry_count: int = 0
    retry_delay_seconds: int = 5

    def describe(self):
        if not self.repeat_enabled:
            retry_note = f"失败/跳过自动重试 {self.auto_retry_count} 次" if self.auto_retry_count > 0 else "不自动重试"
            return f"单次执行（{retry_note}）"
        if self.mode == SCHEDULE_MODE_DAILY_TIMES:
            timing = f"每天定点 {format_schedule_times(self.schedule_times)}"
        else:
            timing = f"每 {self.interval_minutes} 分钟循环"
        retry_note = f"每轮失败/跳过自动重试 {self.auto_retry_count} 次" if self.auto_retry_count > 0 else "不自动重试"
        return f"{timing} · {retry_note}"
