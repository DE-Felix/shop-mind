"""在指定 Milvus 服务器创建独立临时集合，验证中文 BM25 与混合检索。"""

import os
import unittest
import uuid

from app.database.milvus import connect
from app.rag.retriever import Chunk, Retriever


@unittest.skipUnless(os.getenv("MILVUS_URI"), "请先设置虚拟机 MILVUS_URI")
class MilvusTests(unittest.TestCase):
    # 临时集合使用固定编码器和精排器，验证真实 Milvus 的建表、混合检索与过滤，避免结果受本机模型速度影响。
    def test_search(self):
        client = connect()
        self.addCleanup(client.close)
        name = "shop_test_" + uuid.uuid4().hex
        if client.has_collection(collection_name=name):
            self.fail("测试集合名称冲突")
        self.addCleanup(client.drop_collection, collection_name=name)
        # 用固定向量隔离数据库验证，无需下载两个模型。
        retriever = Retriever(
            client, name, encoder=lambda texts: [[0.5] * 1024 for _ in texts],
            scorer=lambda query, texts: [1.0] * len(texts),
        )
        retriever.upsert([
            Chunk("a", "耳机支持主动降噪", "product", "A"),
            Chunk("b", "耳机支持主动降噪", "product", "B"),
            Chunk("old", "降噪", "product", "A", is_active=False),
            Chunk("c", "售后服务退货流程", "policy"),
        ])
        sparse = client.search(
            collection_name=name, anns_field="sparse_vector", data=["退货"],
            search_params={"metric_type": "BM25"}, limit=1, consistency_level="Strong",
        )
        self.assertEqual(sparse[0][0].id, "c")
        hits = retriever.search("降噪", product_id="A")
        self.assertEqual([hit.chunk.chunk_id for hit in hits], ["a"])
