"""只保存账户和单批参数。授权、循环和执行状态不进入草稿。"""
import json
from dataclasses import asdict, fields
from uuid import uuid4

from src.models.batch import Batch
from src.models.task import RANGES


def load(path):
    if not path.exists():
        return []
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, list) or not values:
        raise ValueError("批次列表格式错误")
    result = []
    for row in values:
        if isinstance(row, dict) and not {"strict_rank", "rank_count"}.intersection(row):
            row.update(strict_rank=False, rank_count="100")
        if not isinstance(row, dict) or set(row) != {f.name for f in fields(Batch)}:
            raise ValueError("批次字段不匹配")
        for field in fields(Batch):
            if type(row[field.name]) is not field.type:
                raise ValueError(f"批次字段类型错误 {field.name}")
        if row["spend_range"] not in RANGES:
            raise ValueError("消耗范围无效")
        result.append(Batch(**row))
    return result


def save(path, groups):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps([asdict(g) for g in groups], ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
