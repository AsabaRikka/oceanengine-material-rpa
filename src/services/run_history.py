"""本地轮次记录；先记预留再点确定。仅记录任务标识，不存浏览器资料。"""
from dataclasses import asdict
from datetime import datetime, date
from decimal import Decimal
import json
import os
from pathlib import Path
from threading import RLock
import uuid

from src.models.task import PendingSubmission
from src.features.boost.boost_result import TaskKey, lookup

LIMITS = {"account": "每户任务数", "project": "每项目任务数", "budget": "每轮预算合计(元)",
          "daily": "每日任务数", "failures": "连续失败暂停", "rounds": "循环轮数"}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf8") as handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def entries(root):
    return sorted((root / "history").glob("*.json"), reverse=True)


class Round:
    def __init__(self, root, ids, settings, limits, kind, mode, path=None):
        self.root = Path(root)
        self.lock = RLock()
        self.limits = limits
        self.failures = 0
        self.mode = mode
        self.path = path or self.root / "history" / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8] + ".json")
        self.data = read(path) if path else dict(ids=ids, settings=settings, kind=kind, mode=mode,
                states={}, batches=[], scans={}, projects={}, closed=False, rounds=[])
        self.resumed = bool(path)
        self.legacy_single = False
        if path and "all_videos" in self.data["settings"] and "strict_rank" in settings:
            previous = self.data["settings"]
            if not {"strict_rank", "rank_count"}.intersection(previous):
                self.legacy_single = not previous["all_videos"]
                if not settings["strict_rank"] and settings.get("rank_count") == "100":
                    settings = {k:v for k,v in settings.items() if k not in ("strict_rank","rank_count")}
        if path and (self.data["closed"] or self.data["mode"] != mode or self.data["settings"] != settings):
            raise ValueError("该轮已结束或参数与原任务不一致")
        self.data["rounds"].append(datetime.now().isoformat(timespec="seconds"))
        self.persist()
        self.day = None
        self.today = 0

    def persist(self):
        save(self.path, self.data)

    def end(self, states):
        with self.lock:
            self.data["states"].update(states)
            self.data["closed"] = (self.mode != "提交" or self.data["kind"] != "material" or
                all(self.data["states"].get(i) in ("已完成","已跳过") for i in self.data["ids"]))
            self.persist()

    def outcome(self, account, state, pause, log):
        with self.lock:
            self.data["states"][account] = state
            self.persist()
            self.failures = self.failures + 1 if state in ("失败","待核实","部分完成") else 0
            limit = self.limits["failures"]
            if limit and self.failures >= limit:
                pause.set()
                self.failures = 0
                log(f"连续 {limit} 户异常，已自动暂停，请检查后继续或停止")

    def freeze(self, account, projects):
        with self.lock:
            original = self.data["projects"].setdefault(account, list(projects))
            missing = set(original) - projects.keys()
            if missing:
                raise PendingSubmission("原项目已不在列表，请人工检查")
            self.persist()
            return {p: projects[p] for p in original}

    def scan(self, account, project, groups, budget):
        with self.lock:
            key = f"{account}/{project}"
            videos = sum(len(v) for group in groups for v in group.values())
            self.data["scans"][key] = [len(groups), videos, str(Decimal(budget)*len(groups))]
            self.persist()

    def has_batches(self, account, project):
        with self.lock:
            return any(b["key"]["account"] == account and b["key"]["project"] == project
                       for b in self.data["batches"])

    def recover(self, page, account, project):
        # 不在持锁期间等待浏览器。回查失败始终阻止重发。
        with self.lock:
            records = [b for b in self.data["batches"] if b["key"]["account"] == account
                       and b["key"]["project"] == project]
        used = set()
        for record in records:
            if record["result"] == "未确认":
                task_id, _ = lookup(page, TaskKey(**record["key"]), record["amounts"])
                if not task_id:
                    raise PendingSubmission("上次提交状态不明，未重新发送该项目")
                self.complete(record, f"后台核实 {task_id}")
            used.update(record["videos"])
        return used

    def remaining(self, account, project, pages, used):
        with self.lock:
            key = f"{account}/{project}"
            now = {k for page in pages for k,v in page.items() if v}
            wanted = set(self.data.setdefault("targets", {}).setdefault(key,
                         [i for page in pages for i,v in page.items() if v])) - used
            self.persist()
            if not wanted.issubset(now):
                raise PendingSubmission("剩余目标已消失或禁选，请检查原任务，未替换素材")
            return [{k: k in wanted for k in page} for page in pages]

    def reserve(self, key, videos, amount):
        with self.lock:
            rows = self.data["batches"]
            acc = [b for b in rows if b["key"]["account"] == key.account]
            proj = [b for b in acc if b["key"]["project"] == key.project]
            if any(set(b["videos"]).intersection(videos) for b in proj):
                raise PendingSubmission("同轮重复素材，已阻止")
            today = date.today().isoformat()
            if self.limits["daily"] and today != self.day:
                self.today = sum(b["day"] == today for p in entries(self.root)
                                 for b in read(p)["batches"])
                self.day = today
            values = dict(account=len(acc)+1, project=len(proj)+1, daily=self.today+1,
                          budget=sum(Decimal(b["amounts"][-1]) for b in rows)+Decimal(amount))
            for name, value in values.items():
                cap = self.limits[name]
                if cap and value > cap:
                    raise RuntimeError(f"已阻止新增任务，{LIMITS[name]}上限 {cap}")
            record = dict(key=asdict(key), videos=sorted(videos), amounts=[str(amount)],
                          day=today, result="未确认")
            rows.append(record)
            self.persist()
            self.today += 1
            return record

    def lower(self, record, amount):
        with self.lock:
            if Decimal(amount) >= Decimal(record["amounts"][-1]):
                raise PendingSubmission("补交预算未下调")
            record["amounts"].append(str(amount))
            self.persist()

    def complete(self, record, result):
        with self.lock:
            record["result"] = result
            try:
                self.persist()
            except OSError as exc:
                raise PendingSubmission("写入批次结果失败，停止该项目") from exc

    def metrics(self):
        with self.lock:
            if self.mode == "提交":
                done = [b for b in self.data["batches"] if b["result"] != "未确认"]
                return len(done), sum(len(b["videos"]) for b in done), sum(Decimal(b["amounts"][-1]) for b in done)
            scans = list(self.data["scans"].values())
            return sum(x[0] for x in scans), sum(x[1] for x in scans), sum(Decimal(x[2]) for x in scans)


def attach(flow, runner, key, selected):
    """仅在最终校验通过后，紧贴点击写入本轮预留。"""
    session = getattr(runner, "session", None)
    if not isinstance(session, Round):
        return
    record = None

    def before(amount):
        nonlocal record
        if record is None:
            record = session.reserve(key, selected, amount)
        else:
            session.lower(record, amount)

    def after(result):
        if record is not None:
            session.complete(record, result)

    flow.expected_task = key
    flow.before_submit = before
    return after
