from functools import lru_cache
from typing import Literal

from langchain_core.tools import tool

from app.config import CATALOG
from app.database.milvus import connect
from app.rag.retriever import Retriever


@lru_cache(maxsize=1)
def catalog():
    client = connect()
    try:
        client.describe_alias(CATALOG)
        return Retriever(client, CATALOG)
    except Exception:
        client.close()
        raise


@tool
def search_knowledge(query: str, knowledge_type: Literal["product", "policy", "faq"],
                     product_id: str | None = None) -> list:
    """查商品说明 product、退货政策 policy、常见问题 faq。仅商品说明可指定商品 ID。"""
    selected = product_id if knowledge_type == "product" else None
    hits = catalog().search(query, product_id=selected, knowledge_type=knowledge_type, top_k=3)
    return [{"title": h.chunk.title, "text": h.chunk.content, "source": h.chunk.source,
             "score": round(h.score, 5)}
            for h in hits]
