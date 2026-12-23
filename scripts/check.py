"""离线检查源码、模块边界和当前环境，不导入应用或执行浏览器操作。"""
import ast
import builtins
import symtable
import sys
import tomllib
from importlib.metadata import requires, version
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from scripts.package_local import ROOT, code_files


def references(table, known):
    for symbol in table.get_symbols():
        if symbol.is_global() and symbol.is_referenced() and symbol.get_name() not in known:
            yield symbol.get_name()
    for child in table.get_children():
        yield from references(child, known)


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""
            if node.module == "src":
                yield from ("src." + alias.name for alias in node.names)


def check_file(path, text):
    compile(text, str(path), "exec")
    table = symtable.symtable(text, str(path), "exec")
    known = set(dir(builtins)) | {"__file__", "__name__", "__package__"}
    known.update(s.get_name() for s in table.get_symbols()
                 if s.is_assigned() or s.is_imported() or s.is_namespace())
    for name in sorted(set(references(table, known))):
        yield f"{path} 未定义名称 {name}"
    limit = 99 if path.name.startswith("oceanengine_rpa_desktop") or path == Path("src/main.py") else 400
    if len(text.splitlines()) > limit:
        yield f"{path} 超过 {limit} 行，请检查职责"
    if path.parts[0] == "src" and path.parts[1] not in ("ui", "main.py"):
        for module in imports(ast.parse(text)):
            if module.startswith(("src.ui", "tkinter")):
                yield f"{path} 直接引用界面 {module}"


def check_dependencies():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    from packaging.specifiers import SpecifierSet
    if ".".join(map(str, sys.version_info[:3])) not in SpecifierSet(project["requires-python"]):
        yield "Python 版本不符"
    locked = {}
    for line in (ROOT / "requirements.lock").read_text().splitlines():
        name, pin = line.split("==")
        locked[canonicalize_name(name)] = pin
        if version(name) != pin:
            yield f"{name} 需要 {pin}，当前 {version(name)}"
    deps = project["dependencies"] + project["optional-dependencies"]["build"]
    for name in locked:
        deps.extend(requires(name) or [])
    for item in deps:
        req = Requirement(item)
        if req.marker and not req.marker.evaluate():
            continue
        pin = locked.get(canonicalize_name(req.name))
        if not pin or pin not in req.specifier:
            yield f"锁定版本不满足 {item}"


def main():
    errors = list(check_dependencies())
    files = [p for folder in ("src", "scripts", "tests") for p in code_files(folder)]
    for item in ROOT.iterdir():
        if item.suffix.lower() in {".py", ".spec", ".zip", ".exe"} or item.name in {"build", "__pycache__"}:
            errors.append(f"根目录存在散落文件或缓存，请归类存放 {item.name}")
    sizes = {}
    for path in files:
        text = (ROOT / path).read_text(encoding="utf-8-sig")
        errors.extend(check_file(path, text))
        sizes[path] = len(text.splitlines())
    print(f"共检查 {len(files)} 个 Python 文件")
    for path in sorted(sizes, key=sizes.get, reverse=True)[:6]:
        print(sizes[path], path)
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
