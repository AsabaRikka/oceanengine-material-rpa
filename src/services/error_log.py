"""生成用于排障的本地文本，过滤浏览器凭据和本机用户名。"""
import re
import traceback
import threading
from datetime import datetime
from pathlib import Path


def redact(text):
    text = re.sub(r"(?i)https?://[^\s<>\"']+", "[网址已隐藏]", text)
    text = re.sub(r"(?i)[A-Z]:\\Users\\[^\\\r\n]+", "[用户目录]", text)
    text = re.sub(r"(?im)^.*(?:cookie|authorization|bearer\s|storage_state|密码|验证码|"
                  r"token|sessionid|password|secret|api[_-]?key|签名).*?$", "[敏感行已隐藏]", text)
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号]", text)
    return re.sub(r"(?<!\d)\d{10,}(\d{4})(?!\d)", r"***\1", text)


def save_log(path, version, rows, messages):
    lines = [f"巨量引擎素材起量 RPA {version}  {datetime.now():%Y-%m-%d %H:%M:%S}",
             "序号\t账户尾号\t状态\t步骤\t本步耗时\t全步骤耗时\t备注\t所属批次"]
    lines.extend("\t".join(map(str, row)) for row in rows)
    lines.extend(["", "执行日志", messages])
    Path(path).write_text(redact("\n".join(lines)), encoding="utf-8-sig")


def diagnostic(exc, account, stage, *, project="", batch="", details=""):
    """保留异常链和调用位置，不采集局部变量、源代码、页面正文或登录资料。"""
    lines = [f"[诊断] 账户={account} 项目={project or '-'} 批次={batch or '-'} "
             f"阶段={stage} 线程={threading.current_thread().name} {details}"]
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        lines.append(f"{type(exc).__module__}.{type(exc).__name__}: {redact(str(exc))[:2200]}")
        for frame, number in traceback.walk_tb(exc.__traceback__):
            code = frame.f_code
            lines.append(f"  at {Path(code.co_filename).name}:{number} in {code.co_name}")
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return redact("\n".join(lines))
