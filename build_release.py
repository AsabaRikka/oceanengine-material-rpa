"""Build a signed release from a clean PyInstaller output directory."""
from pathlib import Path
import hashlib
import json
import re
import tempfile
from zipfile import ZipFile
from package_local import put
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lan_update import EXE, PARTS, PUBLIC, files, fingerprint, version


def previous_build(root, number):
    candidates = []
    for path in root.parent.glob("OceanEngineMaterialRPA-v*"):
        label = path.name.removeprefix("OceanEngineMaterialRPA-v")
        if (re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", label)
                and version(label) < version(number) and (path / EXE).is_file()
                and (path / "_internal").is_dir()):
            candidates.append((version(label), path))
    return max(candidates, default=(None, None))[1]


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def runtime_delta(previous, root, output, meta):
    old = files(previous, "runtime")
    base = fingerprint(previous, old)
    if not old or base == meta["tree"]:
        return
    names = files(root, "runtime")
    old_set = set(old)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        archive = Path(tmp) / "runtime.zip"
        with ZipFile(archive, "x") as z:
            put(z, "files.json", json.dumps(names, separators=(",", ":")).encode())
            for name in names:
                if name not in old_set or digest(previous/name) != digest(root/name):
                    put(z, name, (root/name).read_bytes())
        size = archive.stat().st_size
        if size < meta["size"]:
            sha = digest(archive)
            archive.replace(output / (sha + ".zip"))
            meta["delta"] = dict(base=base, sha256=sha, size=size)


def build(root, number, output, key, previous=None):
    version(number)
    if key.public_key().public_bytes_raw() != PUBLIC:
        raise ValueError("签名密钥与客户端不匹配")
    output.mkdir(parents=True, exist_ok=True)
    parts = {}
    for part in PARTS:
        names = files(root, part)
        if not names or any({".env", ".auth", "Cookies", "Local State", "logs"}.intersection(Path(n).parts)
                            for n in names):
            raise ValueError(part)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            archive = Path(tmp) / "part.zip"
            with ZipFile(archive, "x") as z:
                for name in names:
                    put(z,name,(root/name).read_bytes())
            with archive.open("rb") as f:
                sha = hashlib.file_digest(f, "sha256").hexdigest()
            parts[part] = dict(sha256=sha, size=archive.stat().st_size, tree=fingerprint(root, names))
            archive.replace(output / (sha + ".zip"))
    if previous is not None:
        runtime_delta(previous, root, output, parts["runtime"])
    payload = json.dumps(dict(product=EXE, version=number, parts=parts), sort_keys=True)
    data = dict(payload=payload, signature=key.sign(payload.encode()).hex())
    temporary = output / "latest.tmp"
    temporary.write_text(json.dumps(data), encoding="utf8")
    temporary.replace(output / "latest.json")


if __name__ == "__main__":
    source = Path("oceanengine_rpa_desktop.py").read_text(encoding="utf-8-sig")
    number = re.search(r'^APP_VERSION = "V([\d.]+)"', source, re.M)[1]
    root = Path("dist") / f"OceanEngineMaterialRPA-v{number}"
    key = Ed25519PrivateKey.from_private_bytes(Path(".auth/juliang-release.key").read_bytes())
    build(root, number, Path("dist") / ("release-" + number), key, previous_build(root, number))
