import json

from pymilvus import AnnSearchRequest, RRFRanker

from app.database.milvus import FIELDS


# 两路查询共用有效状态、型号和知识类型过滤条件，使融合的候选来自同一范围。返回的 chunk_id 供精排和评测对齐。
def candidates(client, collection, query, vector, product_id, knowledge_type, limit):
    filters = ["is_active == true"]
    for field, value in (("product_id", product_id), ("knowledge_type", knowledge_type)):
        if value is not None:
            filters.append(f"{field} == {json.dumps(value, ensure_ascii=False)}")
    expr = " and ".join(filters)
    # 关键词和向量两路各取至少 20 个候选；RRF 按两份名次融合，再截取 limit 条用于精排。
    recall = max(20, limit)
    requests = [
        AnnSearchRequest(
            data=[query], anns_field="sparse_vector", expr=expr, limit=recall,
            param={"metric_type": "BM25", "params": {}},
        ),
        AnnSearchRequest(
            data=[vector], anns_field="dense_vector", expr=expr, limit=recall,
            param={"metric_type": "COSINE", "params": {"ef": max(64, recall)}},
        ),
    ]
    result = client.hybrid_search(
        collection_name=collection, reqs=requests, ranker=RRFRanker(k=60),
        limit=limit, output_fields=list(FIELDS), consistency_level="Strong", timeout=15,
    )
    return [dict(hit["entity"], chunk_id=hit.get("chunk_id") or hit["id"]) for hit in result[0]]
