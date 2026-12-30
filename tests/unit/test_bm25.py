import json
import unittest
from unittest.mock import Mock

from pymilvus import FunctionType

from app.database.milvus import build_schema
from app.rag.hybrid_search import candidates


# 检查中文分析器与 BM25 函数的输入输出字段，再拦截混合检索请求，核对稀疏查询使用原文且过滤条件一致。
class MilvusBM25Tests(unittest.TestCase):
    def test_chinese_analyzer(self):
        fields = {field["name"]: field for field in build_schema().to_dict()["fields"]}
        params = fields["search_text"]["params"]
        self.assertTrue(params["enable_analyzer"])
        self.assertEqual(json.loads(params["analyzer_params"])["type"], "chinese")

    def test_server_generates_sparse_vector(self):
        function, = build_schema().to_dict()["functions"]
        self.assertEqual(function["type"], FunctionType.BM25)
        self.assertEqual(function["input_field_names"], ["search_text"])
        self.assertEqual(function["output_field_names"], ["sparse_vector"])

    def test_raw_query(self):
        client = Mock()
        client.hybrid_search.return_value = [[]]
        query = "WH-1000XM5 支持降噪吗"
        candidates(client, "shop_knowledge", query, [0.5] * 1024, "A", None, 10)
        sparse, dense = client.hybrid_search.call_args.kwargs["reqs"]
        self.assertEqual(sparse.data, [query])
        self.assertEqual(sparse.param["metric_type"], "BM25")
        self.assertEqual(sparse.expr, dense.expr)
