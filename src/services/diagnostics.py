"""只保存脱敏日志和遮罩后的结构截图。"""
from datetime import date
from pathlib import Path
from threading import Lock
from zipfile import ZipFile, ZIP_DEFLATED
import time
import psutil
from src.services.error_log import redact, diagnostic

LOCK = Lock()
MAX_BYTES = 100*1024**2


def clean(root):
    files = sorted((p for p in root.glob("????-??-??/*") if p.is_file() and not p.is_symlink()
                    and (p.name in ("run.log","error.log","summary.csv") or p.match("error-*.png"))
                    and p.resolve().is_relative_to(root.resolve())), key=lambda p:p.stat().st_mtime, reverse=True)
    size = 0
    for p in files:
        st = p.stat()
        size += st.st_size
        if time.time()-st.st_mtime > 7*86400 or size > MAX_BYTES:
            p.unlink()


class Diagnostics:
    def __init__(self, root, version):
        self.root = root / "logs" / "rpa"
        self.version = version
        self.count = 0

    def folder(self):
        p = self.root / date.today().isoformat()
        p.mkdir(exist_ok=True,parents=True)
        return p

    def log(self, msg, error=False):
        with LOCK:
            self.count += 1
            if self.count % 500 == 1 or error:
                clean(self.root)
            line = time.strftime("%H:%M:%S ") + self.version + " " + redact(str(msg))[:12000] + "\n"
            for name in (("run.log","error.log") if error else ("run.log",)):
                with (self.folder()/name).open("a",encoding="utf8") as out:
                    out.write(line)

    def summary(self, run, states):
        with LOCK:
            path = self.folder()/"summary.csv"
            with path.open("a",encoding="utf-8-sig") as out:
                if not path.stat().st_size:
                    out.write("时间,轮次,账户尾号,状态\n")
                for account,state in states.items():
                    out.write(f"{time.strftime('%H:%M:%S')},{run},***{account[-4:]},{state}\n")

    def capture(self, page, account, exc, stage):
        self.log(diagnostic(exc, account, stage, details=f"CPU={psutil.cpu_percent()}% RAM={psutil.virtual_memory().percent}%"),True)
        if not page or page.is_closed() or not page.url.startswith("https://ad.oceanengine.com/ad/web/std/manage?"):
            return
        # 不保存原始页面像素：只按可见元素的几何位置绘制结构图。
        rects = page.evaluate("""() => Array.from(document.querySelectorAll(
            'table, tr, button, input, textarea, .ovui-modal, .ovui-drawer, [role=alert]')).slice(0,800)
            .map(el=>{const r=el.getBoundingClientRect();return [el.tagName,r.left,r.top,r.width,r.height]})""")
        from PIL import Image, ImageDraw
        image = Image.new("RGB",(1366,820),"white")
        pen = ImageDraw.Draw(image)
        for tag,x,y,w,h in rects:
            if w>0 and h>0 and x<1366 and y<820:
                pen.rectangle((x,y,x+w,y+h),outline="#2764d5" if tag in ("INPUT","BUTTON") else "#94a3b8")
        image.save(self.folder()/f"error-{time.time_ns()}.png")

    def export(self, path):
        with LOCK, ZipFile(path,"w",ZIP_DEFLATED) as z:
            for p in self.folder().iterdir():
                if p.is_file() and not p.is_symlink() and (p.name in ("run.log","error.log","summary.csv") or p.match("error-*.png")):
                    z.write(p,p.name)
