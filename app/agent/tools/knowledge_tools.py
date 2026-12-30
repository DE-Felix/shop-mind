import json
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


@lru_cache(maxsize=64)
def _sections(snapshot, product_id, headings):
    # 发布器按内容创建不可变集合，缓存不跨集合版本复用。
    if product_id:
        condition = 'knowledge_type == "product" and product_id == ' + json.dumps(product_id)
    else:
        condition = 'knowledge_type == "policy" and title like "%退货规则 · %"'
    rows = catalog().client.query(collection_name=snapshot, filter="is_active == true and " + condition,
                                  output_fields=["title", "source", "content"], limit=64,
                                  consistency_level="Strong", timeout=5)
    result = []
    for heading in headings:
        matches = [r for r in rows if r["title"].endswith(" · " + heading)]
        # 直接引用要求每个标题都能唯一定位到一段正文；缺段或分成多块时交回常规检索。
        if len(matches) != 1:
            return ()
        row = matches[0]
        result.append(dict(title=row["title"], source=row["source"], text=row["content"]))
    return tuple(result)


# 先解析当前别名指向的实体集合，再按快照取缓存；发布切换后相同型号和标题也会读到新内容。
def exact_sections(product_id, headings):
    snapshot = catalog().client.describe_alias(CATALOG)["collection_name"]
    return _sections(snapshot, product_id, headings)


@tool
def search_knowledge(query: str, knowledge_type: Literal["product", "policy", "faq"],
                     product_id: str | None = None) -> list:
    """查商品说明 product、退货政策 policy、常见问题 faq。仅商品说明可指定商品 ID。"""
    selected = product_id if knowledge_type == "product" else None
    hits = catalog().search(query, product_id=selected, knowledge_type=knowledge_type, top_k=3)
    return [{"title": h.chunk.title, "text": h.chunk.content, "source": h.chunk.source,
             "score": round(h.score, 5)}
            for h in hits]
