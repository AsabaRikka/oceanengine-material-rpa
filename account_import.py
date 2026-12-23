"""文本、CSV 和 Excel 导入。数字列必须显式匹配，拒绝 Excel 精度丢失。"""
import csv
import io
import re
from pathlib import Path
from tkinter import simpledialog, messagebox


def parse_file(path, choose):
    path = Path(path)
    excel = path.suffix.lower() == ".xlsx"
    if excel:
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            rows = list(book.active.values)
        finally:
            book.close()
    else:
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raw = path.read_text(encoding="gbk")
        if path.suffix.lower() == ".txt" and "\t" not in raw:
            rows = [[x] for x in re.split(r"[\s,，;；]+", raw) if x]
        else:
            delim = next((d for d in ("\t",";","，",",") if d in raw.split("\n")[0]), ",")
            rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
    rows = [r for r in rows if any(x is not None and str(x).strip() for x in r)]
    if not rows:
        raise ValueError("文件中没有账户")
    headers = [re.sub(r"\s+", "", str(v)).lower() for v in rows[0]]
    names = {"账户id","账号id","广告主id","账户","账号","aadvid","advertiser_id","id"}
    matches = [i for i,x in enumerate(headers) if x in names]
    multi = len(headers)>1 or (not matches and any(len(row)>1 for row in rows))
    if multi:
        index = choose(headers, matches)
        if index is None:
            return [],[],True
    else:
        index = 0
    header = bool(matches) or (multi and not any(x.isdigit() for x in headers))
    ids, warnings, seen = [], [], set()
    for n,row in enumerate(rows,1):
        if n == 1 and header:
            continue
        values = [row[index] if index < len(row) else None] if multi else row
        for v in values:
            text = str(v or "").strip()
            if excel and not isinstance(v,str) and (isinstance(v,float) or len(text)>15):
                warnings.append(f"第 {n} 行可能丢失精度，请用文本格式重新导出")
            elif not re.fullmatch("[0-9]+",text):
                warnings.append(f"第 {n} 行账户 ID 无效")
            elif text in seen:
                warnings.append(f"第 {n} 行重复")
            else:
                seen.add(text)
                ids.append(text)
    return ids,warnings,multi or excel or bool(warnings)


def load_accounts(path):
    def choose(labels,matches):
        title = "  ".join(f"{i+1}. {name[:24]}" for i,name in enumerate(labels[:20]))
        number = simpledialog.askinteger("指定账户列",title+"\n请输入账户 ID 所在列序号",
            minvalue=1,maxvalue=len(labels),initialvalue=matches[0]+1 if len(matches)==1 else None)
        return number-1 if number else None
    ids,notes,preview = parse_file(path,choose)
    if not ids and notes:
        raise ValueError("\n".join(notes[:8]))
    if ids and preview and not messagebox.askyesno("导入预览",f"有效 {len(ids)} 户，忽略 {len(notes)} 项\n"
            +"\n".join(ids[:6]+notes[:6])+"\n是否替换当前账户列表？", default="no"):
        return []
    return ids
