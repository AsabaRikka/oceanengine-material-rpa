"""线程内持有 Playwright 实例；线程间只传普通数据和事件。"""
from collections import deque
from threading import Lock, Thread
import time
import traceback
import psutil


class Work:
    def __init__(self, accounts, stop, auto=False, workers=1):
        self.queue = deque(enumerate(accounts, 1))
        self.stop, self.auto = stop, auto
        self.lock = Lock()
        self.limit = self.workers = workers
        self.slow = self.busy = self.good = 0
        self.sample_at = 0

    def feedback(self, error):
        with self.lock:
            self.slow = self.slow + 1 if "超时" in error or "Timeout" in error else 0
            if self.auto and self.slow >= 2:
                self.limit = max(1, self.limit - 1)
                self.good = self.slow = 0

    def allowed(self, slot):
        if not self.auto:
            return True
        if time.monotonic() >= self.sample_at:
            self.sample_at = time.monotonic() + 2
            mem, cpu = psutil.virtual_memory(), psutil.cpu_percent()
            self.busy = self.busy + 1 if cpu > 90 else 0
            if mem.available < 700 * 1024**2 or mem.percent > 95:
                self.limit = 0
                self.good = 0
            elif self.busy >= 2 or mem.percent > 88:
                self.limit = max(1, self.limit - 1)
                self.good = 0
            else:
                self.good += 1
                if self.good >= 2:
                    self.limit = min(self.workers, self.limit + 1)
                    self.good = 0
        return slot < self.limit

    def take(self, rpa, slot):
        announced = False
        while not self.stop.is_set():
            if self.stop.is_set():
                return
            with self.lock:
                if not self.queue:
                    return
                item = self.queue.popleft() if self.allowed(slot) and not rpa.pause.is_set() else None
            if item:
                announced = False
                yield item
            else:
                if not announced and not rpa.pause.is_set():
                    rpa.log("资源保护：等待内存或 CPU 恢复后继续领取账户")
                    announced = True
                self.stop.wait(.5)


class Stream:
    def __init__(self, work, rpa, slot, count):
        self.work, self.rpa, self.slot, self.count = work, rpa, slot, count

    def __len__(self):
        # 保持最后一个标签直到线程释放上下文，避免持久化实例提前退出。
        return self.count + 1

    def __iter__(self):
        for i, (seq, account) in enumerate(self.work.take(self.rpa, self.slot), 1):
            self.rpa.sequence_offset = seq - i
            yield account


def parallel(kind, ids, args, concurrency, chrome, factory, *, stop, events, template, workers):
    count = min(concurrency, len(ids))
    work = Work(ids, stop, getattr(template, 'adaptive', False), count)
    master = factory(events, stop, total_accounts=len(ids))
    master.close_boost_pages = True
    workers.append(master)
    results, threads = [], []
    def worker(rpa, slot):
        try:
            stream = Stream(work, rpa, slot, len(ids))
            results.append(rpa.run_worker(kind, stream, args, chrome))
        except Exception:
            events.put(("log", "并发执行中断 " + traceback.format_exc()))
            stop.set()
        finally:
            rpa.cleanup_browser()
    try:
        master.open_browser(chrome)
        if stop.is_set():
            raise RuntimeError("用户已停止")
        master.page.goto(f"https://ad.oceanengine.com/ad/web/std/manage?aadvid={ids[0]}",
                         wait_until="domcontentloaded", timeout=60000)
        master.open_and_wait_for_interactive_manage_page(ids[0])
        state = master.context.storage_state()
        master.cleanup_browser()
        for slot in range(count):
            if stop.is_set():
                break
            rpa = factory(events, stop, storage_state_path=state, total_accounts=len(ids))
            rpa.login_channel = getattr(master, "login_channel", None)
            if template:
                rpa.rank_limit = getattr(template, "rank_limit", None)
                for name in ("spend_range", "all_videos", "auto_close", "close_materials", "session", "pause", "emergency"):
                    setattr(rpa, name, getattr(template, name))
            rpa.feedback = work.feedback
            workers.append(rpa)
            thread = Thread(target=worker, args=(rpa, slot), daemon=True)
            thread.start()
            threads.append(thread)
    except Exception:
        cancelled = stop.is_set()
        events.put(("log", "已取消并发启动" if cancelled else "并发启动失败 " + traceback.format_exc()))
        if threads:
            stop.set()
        else:
            for seq, account in enumerate(ids, 1):
                master.active_seq = seq
                master.status(account, "已停止" if cancelled else "失败", "用户停止" if cancelled else "并发登录或启动失败")
            results.append(dict(stopped=len(ids)) if cancelled else dict(fail=len(ids), failed_accounts=list(ids)))
    finally:
        master.cleanup_browser()
        for thread in threads:
            thread.join()
        if stop.is_set() and threads:
            for seq,account in work.queue:
                master.active_seq=seq
                master.status(account,"已取消","尚未领取")
            results.append({"stopped":len(work.queue)})
        summary = {k: sum(r.get(k, 0) for r in results) for k in ("success","skip","fail","stopped","pending")}
        for key in ("failed_accounts","skipped_accounts"):
            summary[key] = [a for result in results for a in result.get(key, [])]
        events.put(("summary", summary))
    return summary
