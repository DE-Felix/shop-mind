"""客服知识库的默认写入和检索入口。"""

from dataclasses import asdict
from time import perf_counter

from app.database.milvus import COLLECTION, ensure_collection
from app.rag.models import Chunk, Hit
from app.rag.embedding import encode
from app.rag.hybrid_search import candidates
from app.rag.reranker import rerank


class Retriever:
    # 检索器绑定集合及编码、打分函数。集成测试可注入固定向量和分数，单独验证 Milvus 读写。
    def __init__(self, client, collection=COLLECTION, *, encoder=encode, scorer=rerank):
        self.client = client
        self.collection = collection
        self.encoder = encoder
        self.scorer = scorer
        ensure_collection(client, collection)

    # 把标题和正文组成同一份检索文本，分批计算稠密向量。主键来自分块步骤，重复导入同一块会更新该记录。
    def upsert(self, chunks: list[Chunk]):
        if not chunks:
            return
        rows = []
        ids = set()
        for chunk in chunks:
            if not chunk.chunk_id.strip() or chunk.chunk_id in ids or not chunk.content.strip():
                raise ValueError("知识块需要非空正文和批次内唯一的非空 ID")
            ids.add(chunk.chunk_id)
            row = asdict(chunk)
            row["product_id"] = chunk.product_id or ""
            row["search_text"] = f"{chunk.title}\n{chunk.content}".strip()
            rows.append(row)
        for start in range(0, len(rows), 64):
            batch = rows[start:start + 64]
            vectors = self.encoder([row["search_text"] for row in batch])
            for row, vector in zip(batch, vectors, strict=True):
                row["dense_vector"] = vector
            self.client.upsert(collection_name=self.collection, data=batch)

    # 先编码查询并混合召回，再按重排序分数截取 top_k。传入 trace 时还会记录各阶段耗时及候选主键。
    def search(self, query: str, *, top_k=5, product_id=None, knowledge_type=None,
               trace=None) -> list[Hit]:
        start = perf_counter()
        if trace is not None:
            trace.clear()
        query = query.strip()
        if not query or top_k <= 0:
            return []
        vector = self.encoder([query])[0]
        encoded = perf_counter()
        rows = candidates(
            self.client, self.collection, query, vector,
            product_id, knowledge_type, max(10, top_k),
        )
        recalled = perf_counter()
        if trace is not None:
            trace.update(encode_ms=round((encoded - start) * 1000, 2),
                         hybrid_rrf_ms=round((recalled - encoded) * 1000, 2),
                         candidates=[row["chunk_id"] for row in rows], rerank_ms=0)
        if not rows:
            return []
        texts = [f"{row['title']}\n{row['content']}".strip() for row in rows]
        # 精排只给召回的候选打分，下一步按返回位置对应到原始行；数量不一致时严格配对会报错，防止分数与来源错位。
        scores = self.scorer(query, texts)
        hits = []
        for row, score in zip(rows, scores, strict=True):
            row["product_id"] = row["product_id"] or None
            hits.append(Hit(Chunk(**row), float(score)))
        result = sorted(hits, key=lambda hit: hit.score, reverse=True)[:top_k]
        if trace is not None:
            trace["rerank_ms"] = round((perf_counter() - recalled) * 1000, 2)
        return result
