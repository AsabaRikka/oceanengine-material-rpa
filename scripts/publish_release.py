"""Publish one explicitly requested signed Windows release to the LAN host."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from src.services.lan_update import EXE, PUBLIC, PARTS, version

HOST = "win10-57"
DIR = "D:/Harness/JuliangUpdates/public"
OPTIONS = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "LogLevel=ERROR"]


def remote(command):
    script = "$ErrorActionPreference='Stop'\nSet-Location '" + DIR + "'\n" + command
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return subprocess.check_output(["ssh.exe", *OPTIONS, HOST,
        "powershell.exe -NoProfile -NonInteractive -EncodedCommand " + encoded]).decode().strip()


def publish(number):
    version(number)
    folder = Path("dist") / ("release-" + number)
    latest = folder / "latest.json"
    data = json.loads(latest.read_bytes())
    Ed25519PublicKey.from_public_bytes(PUBLIC).verify(bytes.fromhex(data["signature"]), data["payload"].encode())
    meta = json.loads(data["payload"])
    if meta["version"] != number or meta["product"] != EXE or set(meta["parts"]) != set(PARTS):
        raise ValueError("发布版本或产品不符")
    old = remote("if(Test-Path latest.json){((Get-Content latest.json -Raw | ConvertFrom-Json).payload | ConvertFrom-Json).version}")
    if old and version(old) >= version(number):
        raise ValueError("仅允许发布更高版本")
    packages = dict(meta["parts"])
    if "delta" in packages["runtime"]:
        packages["runtime-delta"] = packages["runtime"]["delta"]
    for name in [*packages, "latest"]:
        sha = hashlib.sha256(latest.read_bytes()).hexdigest() if name == "latest" else packages[name]["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError(name)
        path = latest if name == "latest" else folder / (sha + ".zip")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                raise ValueError("文件校验失败")
        tmp = sha + ".upload"
        if name != "latest" and remote(f"if(Test-Path {path.name}){{(Get-FileHash {path.name}).Hash}}").lower() == sha:
            continue
        subprocess.run(["scp.exe", *OPTIONS, str(path), f"{HOST}:{DIR}/{tmp}"], check=True)
        remote(f"""if((Get-FileHash {tmp}).Hash -ne '{sha}'){{throw 'Checksum failed'}}
$dst=Join-Path (Get-Location).Path '{path.name}'
$src=Join-Path (Get-Location).Path '{tmp}'
if(Test-Path $dst){{[IO.File]::Replace($src,$dst,($src+'.old'))}}else{{[IO.File]::Move($src,$dst)}}""")
        print(name, "verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", required=True)
    publish(parser.parse_args().publish)
