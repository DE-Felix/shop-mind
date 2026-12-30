import unittest
from unittest.mock import Mock

from pymilvus import MilvusClient

from app.rag.retriever import Chunk, Retriever


# 注入固定向量、分数和模拟客户端，分别检查写入字段、两路共享的过滤条件，以及精排后截取前 K 项的顺序。
class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=MilvusClient)
        self.client.has_collection.return_value = False
        self.client.prepare_index_params = MilvusClient.prepare_index_params
        self.retriever = Retriever(
            self.client, encoder=lambda texts: [[0.5] * 1024 for _ in texts],
            scorer=lambda query, texts: [0.1, 0.8],
        )

    def test_schema_and_write(self):
        schema = self.client.create_collection.call_args.kwargs["schema"]
        schema.verify()
        self.retriever.upsert([Chunk("a", "降噪", "product", "A", title="XM5")])
        row = self.client.upsert.call_args.kwargs["data"][0]
        self.assertEqual(row["search_text"], "XM5\n降噪")
        self.assertNotIn("sparse_vector", row)
        self.assertEqual(len(row["dense_vector"]), 1024)

    def test_shared_filter_and_rerank(self):
        self.client.hybrid_search.return_value = [[
            {"chunk_id": key, "entity": {"title": "", "content": key, "source": "",
                                   "product_id": "A", "knowledge_type": "product"}}
            for key in ["a", "b"]
        ]]
        hits = self.retriever.search("降噪", product_id="A", knowledge_type="product", top_k=1)
        self.assertEqual([hit.chunk.chunk_id for hit in hits], ["b"])
        requests = self.client.hybrid_search.call_args.kwargs["reqs"]
        self.assertEqual([r.anns_field for r in requests], ["sparse_vector", "dense_vector"])
        for request in requests:
            self.assertEqual(request.expr, 'is_active == true and product_id == "A" and knowledge_type == "product"')

    def test_empty(self):
        self.client.hybrid_search.return_value = [[]]
        self.assertEqual(self.retriever.search(""), [])
        self.assertEqual(self.retriever.search("耳机"), [])
