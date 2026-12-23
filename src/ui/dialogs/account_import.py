from tkinter import simpledialog, messagebox
from src.services.account_import import parse_file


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
