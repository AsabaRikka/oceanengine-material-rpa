"""Signed LAN releases for the Windows portable build."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SERVER = "http://192.168.110.57:8797"
PUBLIC = bytes.fromhex("e4c02b848c4bd8849bc4ccb9cc0a5304f835c2f69c97569ec4445a8fd1aa8f6b")
EXE = "OceanEngineMaterialRPA.exe"
PARTS = ("app", "runtime", "browser")
BROWSER = "_internal/ms-playwright/"


def version(value):
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", value):
        raise ValueError("版本格式错误")
    return tuple(map(int, value.split(".")))


def files(root, part):
    if part == "app":
        return [EXE]
    return sorted(p.relative_to(root).as_posix() for p in (root / "_internal").rglob("*")
                  if p.is_file() and p.relative_to(root).as_posix().startswith(BROWSER) == (part == "browser"))


def fingerprint(root, names):
    h = hashlib.sha256()
    for name in names:
        h.update(name.encode() + b"\0")
        with (root / name).open("rb") as f:
            h.update(hashlib.file_digest(f, "sha256").digest())
    return h.hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(name, output=None, size=None):
    client = build_opener(ProxyHandler({}), NoRedirect())
    with client.open(SERVER + "/" + name, timeout=10 if output else 1.5) as response:
        if output is None:
            return response.read(16384)
        if not 0 < size <= 1024**3 or int(response.headers["Content-Length"]) != size:
            raise ValueError("更新包大小异常")
        h = hashlib.sha256()
        with output.open("xb") as f:
            while block := response.read(1024**2):
                f.write(block)
                h.update(block)
        if output.stat().st_size != size or h.hexdigest() + ".zip" != name:
            raise ValueError("更新包校验失败")


def manifest():
    data = json.loads(fetch("latest.json"))
    payload = data["payload"].encode()
    Ed25519PublicKey.from_public_bytes(PUBLIC).verify(bytes.fromhex(data["signature"]), payload)
    release = json.loads(payload)
    if release["product"] != EXE or set(release["parts"]) != set(PARTS):
        raise ValueError("更新包不匹配")
    version(release["version"])
    return release


def apply_delta(current, stage, names, delta, log):
    archive = stage.parent / "runtime-delta.zip"
    fetch(delta["sha256"] + ".zip", archive, delta["size"])
    original = set(names)
    with ZipFile(archive) as z:
        targets = json.loads(z.read("files.json"))
        changed = set(z.namelist()) - {"files.json"}
        if not isinstance(targets, list) or not changed.issubset(targets):
            raise ValueError("运行库差分清单错误")
        for name in targets:
            dest = stage / name
            if (not name.startswith("_internal/") or name.startswith(BROWSER)
                    or ":" in name or "\\" in name or ".." in Path(name).parts
                    or not dest.resolve().is_relative_to((stage / "_internal").resolve())):
                raise ValueError("运行库文件路径无效")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if name in changed:
                with z.open(name) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
            elif name in original:
                shutil.copyfile(current / name, dest)
            else:
                raise ValueError("运行库缺少源文件")
    log(f"运行库差分 {delta['size']} 字节，更新 {len(changed)} 个，复用 {len(targets)-len(changed)} 个")


def install(current, target, release, log):
    # Only a fully verified directory is ever eligible for activation.
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir()
        for part in PARTS:
            meta = release["parts"][part]
            names = files(current, part)
            local_tree = fingerprint(current, names) if names else None
            delta = meta.get("delta") if part == "runtime" else None
            if local_tree and local_tree == meta["tree"]:
                for name in names:
                    dst = stage / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(current / name, dst)
                    except OSError:
                        shutil.copyfile(current / name, dst)
                log(f"复用 {part}")
            elif local_tree and delta and local_tree == delta["base"] and delta["size"] < meta["size"]:
                apply_delta(current, stage, names, delta, log)
            else:
                archive = Path(tmp) / (part + ".zip")
                log(f"下载 {part}，{meta['size']} 字节")
                fetch(meta["sha256"] + ".zip", archive, meta["size"])
                with ZipFile(archive) as z:
                    z.extractall(stage)
        for part in PARTS:
            names = files(stage, part)
            if not names or fingerprint(stage, names) != release["parts"][part]["tree"]:
                raise ValueError(f"{part} 内容校验失败")
        (stage/".managed").write_text(json.dumps({p:release["parts"][p]["tree"] for p in PARTS}),encoding="ascii")
        stage.rename(target)


def launch(folder, number):
    token = uuid.uuid4().hex
    ready = folder / (token + ".ready")
    child = subprocess.Popen([str(folder / EXE), "--lan-child", token],
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
    started = False
    try:
        for _ in range(300):
            if child.poll() is not None:
                return False
            if ready.exists() and ready.read_text(encoding="ascii") == number:
                started = True
                return True
            time.sleep(.1)
        return False
    finally:
        if not started and child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
        try:
            ready.unlink(missing_ok=True)
        except OSError:
            pass  # Unique handshake files are never reused.


def child_mode():
    return len(sys.argv) == 3 and sys.argv[1] == "--lan-child" and re.fullmatch("[a-f0-9]{32}", sys.argv[2])


def ready(folder, number):
    if child_mode():
        tmp = folder / (sys.argv[2] + ".tmp")
        tmp.write_text(number, encoding="ascii")
        tmp.replace(tmp.with_suffix(".ready"))


def prune(cache, keep, log):
    # 只处理安装器自己生成且文件完整的旧版本。用户新增文件和旧版无标记目录均保留。
    for path in cache.iterdir():
        if (not re.fullmatch(r"\d+\.\d+\.\d+",path.name) or path.name in keep
                or not path.is_dir() or path.is_symlink() or path.resolve().parent != cache.resolve()):
            continue
        try:
            marker = path/".managed"
            if not marker.is_file() or set(p.name for p in path.iterdir()) != {EXE,"_internal",".managed"}:
                continue
            if any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in path.rglob("*")):
                continue
            import psutil
            if any(p.info["exe"] and Path(p.info["exe"]) == path / EXE
                   for p in psutil.process_iter(["exe"])):
                continue
            trees=json.loads(marker.read_text(encoding="ascii"))
            if all(fingerprint(path,files(path,part)) == trees[part] for part in PARTS):
                shutil.rmtree(path)
                log("已清理过期安装缓存 "+path.name)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            log("跳过旧版缓存 "+path.name+" "+type(exc).__name__)


def switch(root, base, log):
    cache = root / ".updates"
    cache.mkdir(exist_ok=True)
    pointer = cache / "active"
    current, number = root, base
    if pointer.exists():
        try:
            active = pointer.read_text(encoding="ascii").strip()
            if version(active) > version(base) and (cache / active / EXE).is_file():
                current, number = cache / active, active
        except (OSError, ValueError):
            log("本地版本指针不可用")
    try:
        release = manifest()
        new = release["version"]
        if version(new) > version(number):
            target = cache / new
            if target.exists():
                for part in PARTS:
                    if fingerprint(target, files(target, part)) != release["parts"][part]["tree"]:
                        raise ValueError("已有缓存校验失败")
            else:
                install(current, target, release, log)
            if launch(target, new):
                try:
                    candidate = cache / "next"
                    candidate.write_text(new, encoding="ascii")
                    candidate.replace(pointer)
                    prune(cache,{number,new},log)
                except OSError:
                    log("无法记录新版本，下次启动重新检查")
                log("已切换至 " + new)
                return True
            log("新版本启动失败，回退 " + number)
    except Exception as exc:
        log(f"更新不可用，使用 {number}，{type(exc).__name__}")
    if current != root:
        return launch(current, number)
    return False


def check(root, base):
    import msvcrt
    def log(msg):
        try:
            with (root / "update.log").open("a", encoding="utf8") as f:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, file=f)
        except OSError:
            pass
    try:
        with (root / ".update.lock").open("a+b") as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            return switch(root, base, log)
    except Exception as exc:
        log(f"启动本地版本，{type(exc).__name__}")
        return False
