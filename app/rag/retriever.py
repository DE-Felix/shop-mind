"""客服知识库的默认写入和检索入口。"""

from dataclasses import asdict
from time import perf_counter

from app.database.milvus import COLLECTION, ensure_collection
from app.rag.models import Chunk, Hit
from app.rag.embedding import encode
from app.rag.hybrid_search import candidates
from app.rag.reranker import rerank


class Retriever:
    def __init__(self, client, collection=COLLECTION, *, encoder=encode, scorer=rerank):
        self.client = client
        self.collection = collection
        self.encoder = encoder
        self.scorer = scorer
        ensure_collection(client, collection)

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
        scores = self.scorer(query, texts)
        hits = []
        for row, score in zip(rows, scores, strict=True):
            row["product_id"] = row["product_id"] or None
            hits.append(Hit(Chunk(**row), float(score)))
        result = sorted(hits, key=lambda hit: hit.score, reverse=True)[:top_k]
        if trace is not None:
            trace["rerank_ms"] = round((perf_counter() - recalled) * 1000, 2)
        return result
