"""Build a signed release from a clean PyInstaller output directory."""
from pathlib import Path
import hashlib
import json
import re
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lan_update import EXE, PARTS, PUBLIC, files, fingerprint, version


def build(root, number, output, key):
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
            with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=5) as z:
                for name in names:
                    z.write(root / name, name)
            with archive.open("rb") as f:
                sha = hashlib.file_digest(f, "sha256").hexdigest()
            parts[part] = dict(sha256=sha, size=archive.stat().st_size, tree=fingerprint(root, names))
            archive.replace(output / (sha + ".zip"))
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
    build(root, number, Path("dist") / ("release-" + number), key)
