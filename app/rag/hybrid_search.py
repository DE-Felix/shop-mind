import json

from pymilvus import AnnSearchRequest, RRFRanker

from app.database.milvus import FIELDS


def candidates(client, collection, query, vector, product_id, knowledge_type, limit):
    filters = ["is_active == true"]
    for field, value in (("product_id", product_id), ("knowledge_type", knowledge_type)):
        if value is not None:
            filters.append(f"{field} == {json.dumps(value, ensure_ascii=False)}")
    expr = " and ".join(filters)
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
