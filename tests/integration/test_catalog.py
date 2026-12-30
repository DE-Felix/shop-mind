import os
import unittest
import uuid
from dataclasses import replace

from app.database.milvus import connect
from app.rag.ingest import build_chunks, publish
from app.rag.retriever import Retriever


@unittest.skipUnless(os.getenv("MILVUS_URI"), "需要 MILVUS_URI")
class CatalogTest(unittest.TestCase):
    # 在随机命名的测试别名上连续发布，检查相同快照复用、失败重试，以及新版生效后旧内容退出查询结果。
    def test_publish_and_replace(self):
        client = connect()
        self.addCleanup(client.close)
        alias = "shop_test_" + uuid.uuid4().hex

        def cleanup():
            names = client.list_collections()
            for name in names:
                if name.startswith(alias + "_m3_"):
                    aliases = client.list_aliases(collection_name=name)
                    if isinstance(aliases, dict):
                        aliases = aliases["aliases"]
                    if alias in aliases:
                        client.drop_alias(alias)
                    client.drop_collection(collection_name=name)

        self.addCleanup(cleanup)

        def encode(texts):
            return [[0.5] * 1024 for _ in texts]

        chunks = build_chunks()
        old = replace(chunks[0], chunk_id="policy:returns:v1:old:0",
                      title="旧政策", content="纸质退货码", knowledge_type="policy")
        removed = replace(chunks[1], chunk_id="faq:help:v1:removed:0", content="旧渠道")
        first = publish(client, [old, removed], alias=alias, encoder=encode)
        self.assertEqual(first, publish(client, [old, removed], alias=alias, encoder=encode))
        reader = Retriever(client, alias, encoder=encode, scorer=lambda q, docs: [1] * len(docs))
        self.assertEqual(len(reader.search("退货")), 2)

        def fail(texts):
            raise RuntimeError("encoder offline")

        with self.assertRaisesRegex(RuntimeError, "encoder offline"):
            publish(client, chunks, alias=alias, encoder=fail)
        self.assertEqual(client.describe_alias(alias)["collection_name"], first)
        current = publish(client, chunks, alias=alias, encoder=encode)
        self.assertNotEqual(first, current)
        self.assertEqual(current, publish(client, chunks, alias=alias, encoder=encode))
        hits = reader.search("退货", top_k=25)
        self.assertEqual({h.chunk.chunk_id for h in hits}, {c.chunk_id for c in chunks})
        results = client.search(collection_name=alias, anns_field="sparse_vector",
                                data=["退货"], filter='knowledge_type == "policy"',
                                search_params={"metric_type": "BM25"}, limit=5,
                                consistency_level="Strong")
        self.assertTrue(results[0])
        self.assertTrue(all(hit.id.startswith("policy:returns:v2:") for hit in results[0]))
