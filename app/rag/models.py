from dataclasses import dataclass
from heapq import nlargest


# 源文件的一个可独立检索片段。chunk_id 用于写库去重，source 保留可展示的文件与章节位置。
@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    content: str
    knowledge_type: str
    product_id: str | None = None
    title: str = ""
    source: str = ""
    is_active: bool = True


# 同一查询的精排结果由知识块和一个分数组成；上层据此选择引用并检查证据。
@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
