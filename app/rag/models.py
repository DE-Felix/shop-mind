from dataclasses import dataclass
from heapq import nlargest


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    content: str
    knowledge_type: str
    product_id: str | None = None
    title: str = ""
    source: str = ""
    is_active: bool = True


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
