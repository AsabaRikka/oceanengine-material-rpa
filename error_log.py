"""生成用于排障的本地文本，过滤浏览器凭据和本机用户名。"""
import re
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
             "序号\t账户尾号\t状态\t步骤\t本步耗时\t全步骤耗时\t备注"]
    lines.extend("\t".join(map(str, row)) for row in rows)
    lines.extend(["", "执行日志", messages])
    Path(path).write_text(redact("\n".join(lines)), encoding="utf-8-sig")
