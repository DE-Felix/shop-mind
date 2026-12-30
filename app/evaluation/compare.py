"""固定发布快照。四组都只筛选生效文档，不给模型提供标准答案中的型号。"""

import json
import math
import platform
from time import perf_counter

from app.config import CATALOG, ROOT
from app.database.milvus import connect
from app.rag.hybrid_search import candidates
from app.rag.ingest import build_chunks
from app.rag.retriever import Retriever


# 每种方法对同一个问题返回按排名排列的块 ID；评分阶段才使用标注来源，无需把答案型号交给检索器。
def top10(reader, mode, query):
    if mode == "rerank":
        return [h.chunk.chunk_id for h in reader.search(query, top_k=10)]
    if mode == "bm25":
        field, data, metric = "sparse_vector", query, {"metric_type": "BM25"}
    else:
        data = reader.encoder([query])[0]
        if mode == "rrf":
            rows = candidates(reader.client, reader.collection, query, data, None, None, 10)
            return [r["chunk_id"] for r in rows]
        field, metric = "dense_vector", {"metric_type": "COSINE", "params": {"ef": 64}}
    result = reader.client.search(collection_name=reader.collection, data=[data],
                                  anns_field=field, search_params=metric, limit=10,
                                  filter="is_active == true", consistency_level="Strong", timeout=15)
    return [r.get("chunk_id") or r["id"] for r in result[0]]


# 固定集合快照和有标注的测试题。目标在前五名计一次命中，倒数排名统计到第十名，未召回的题贡献零分。
def benchmark():
    fixtures = ROOT / "tests/fixtures"
    tests = json.loads((fixtures / "heldout.json").read_text(encoding="utf-8"))
    sources = {c.source: c.chunk_id for c in build_chunks()}
    scored = [t for t in tests if "source" in t]
    assert len(scored) == 60 and len(tests) == len({t["query"] for t in tests}) == 70
    assert not {t["query"] for t in tests}.intersection(
        t["query"] for t in json.loads((fixtures / "knowledge_dev.json").read_text(encoding="utf-8")))
    client = connect()
    try:
        snapshot = client.describe_alias(CATALOG)["collection_name"]
        reader = Retriever(client, snapshot)
        start = perf_counter()
        reader.search("耳机降噪", top_k=10)
        report = dict(collection=snapshot, cpu=platform.processor(),
                      cold_ms=round((perf_counter()-start)*1000, 1), groups={})
        for mode in ("bm25", "dense", "rrf", "rerank"):
            rows = []
            for case in scored:
                query = case["query"]
                target = sources[case["source"]]
                start = perf_counter()
                ids = top10(reader, mode, query)
                ms = round((perf_counter()-start)*1000, 1)
                # 原生 BM25 无匹配词项时返回不足 10 条，空位按未命中计，不补造候选。
                if len(ids) > 10 or set(ids) - set(sources.values()):
                    raise ValueError("请先检查快照和本地资料版本")
                rows.append(dict(query=query, target=target, top10=ids, ms=ms,
                                 rank=ids.index(target)+1 if target in ids else None))
            n = len(rows)
            times = sorted(r["ms"] for r in rows)
            summary = dict(n=n, short=sum(len(r["top10"]) < 10 for r in rows),
                           hits=sum((r["rank"] or 11) <= 5 for r in rows),
                           mrr10=round(sum(1/r["rank"] for r in rows if r["rank"])/n, 4),
                           p95_ms=times[math.ceil(n*.95)-1], median_ms=(times[29]+times[30])/2)
            print(mode, summary, flush=True)
            report["groups"][mode] = dict(summary=summary, rows=rows)
        out = ROOT / "reports/retrieval.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        client.close()
