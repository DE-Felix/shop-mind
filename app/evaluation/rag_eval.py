"""在已发布的知识库上运行 A5 开发集。"""

import json
from statistics import median
from time import perf_counter

from app.config import CATALOG, ROOT, EMBEDDING_MODEL, RERANKER_MODEL
from app.database.milvus import connect
from app.rag.ingest import build_chunks
from app.rag.retriever import Retriever


# 有来源标注的题同时校验源章节、商品 ID 和预期正文片段。澄清题保留检索明细，排名指标只使用有标注的题。
def evaluate(reader, cases, active_ids):
    rows = []
    for case in cases:
        trace = {}
        start = perf_counter()
        hits = reader.search(case["query"], product_id=case.get("product_id"), trace=trace)
        trace["total_ms"] = round((perf_counter() - start) * 1000, 2)
        trace["results"] = [
            dict(chunk_id=h.chunk.chunk_id, source=h.chunk.source, score=round(h.score, 6),
                 content=h.chunk.content) for h in hits
        ]
        trace["stale"] = sorted(set(trace["candidates"]) - active_ids)
        if "source" in case:
            trace["rank"] = next(
                (i for i, h in enumerate(hits, 1)
                 if h.chunk.source == case["source"]
                 and case["expected"] in h.chunk.content
                 and h.chunk.product_id == case.get("product_id")), None
            )
        rows.append({**case, **trace})
    return rows


def main():
    cases = json.loads((ROOT / "tests/fixtures/knowledge_dev.json").read_text(encoding="utf-8"))
    chunks = build_chunks()
    client = connect()
    try:
        snapshot = client.describe_alias(CATALOG)["collection_name"]
        reader = Retriever(client, snapshot)
        start = perf_counter()
        reader.search("耳机降噪")
        warmup = round((perf_counter() - start) * 1000, 2)
        rows = evaluate(reader, cases, {c.chunk_id for c in chunks})
        info = dict(server=client.get_server_version(), collection=snapshot,
                    embedding=EMBEDDING_MODEL, reranker=RERANKER_MODEL, warmup_ms=warmup)
    finally:
        client.close()
    scored = [row for row in rows if "source" in row]
    summary = dict(questions=len(scored), top1=sum(row["rank"] == 1 for row in scored),
                   top5=sum(row["rank"] is not None for row in scored),
                   clarify=len(rows) - len(scored), stale=sum(len(row["stale"]) for row in rows),
                   median_ms=round(median(row["total_ms"] for row in rows), 2))
    report = ROOT / "reports/knowledge_dev.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps(dict(info=info, summary=summary, rows=rows),
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary, report)
    if summary["stale"] or any(row.get("product_id") and not row["rank"] for row in scored):
        raise SystemExit("存在失效知识块或商品题漏召回，请查看报告")


if __name__ == "__main__":
    import sys

    if "--compare" in sys.argv:
        from app.evaluation.compare import benchmark
        benchmark()
    else:
        main()
