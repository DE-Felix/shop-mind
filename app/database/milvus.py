"""ShopMind 的 Milvus 连接及索引定义。"""

from pymilvus import DataType, Function, FunctionType, MilvusClient
from pymilvus.exceptions import MilvusException

from app.config import MILVUS_TOKEN, MILVUS_URI

COLLECTION = "shop_knowledge"
FIELDS = {
    "chunk_id": 256, "title": 1024, "content": 60000, "source": 2048,
    "knowledge_type": 128, "product_id": 256,
}


def connect():
    try:
        return MilvusClient(uri=MILVUS_URI, token=MILVUS_TOKEN, timeout=15)
    except MilvusException as exc:
        raise ConnectionError("Milvus 连接失败，请检查虚拟机、服务地址和认证配置") from exc


# search_text 保存标题和正文，由服务端分词产生稀疏向量；dense_vector 则由客户端 BGE 编码后写入。
def build_schema():
    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
    for name, size in FIELDS.items():
        schema.add_field(name, DataType.VARCHAR, max_length=size, is_primary=name == "chunk_id")
    schema.add_field("is_active", DataType.BOOL)
    schema.add_field(
        "search_text", DataType.VARCHAR, max_length=65535,
        enable_analyzer=True, analyzer_params={"type": "chinese"},
    )
    schema.add_field("dense_vector", DataType.FLOAT_VECTOR, dim=1024)
    schema.add_field("sparse_vector", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_function(Function(
        name="shop_bm25", function_type=FunctionType.BM25,
        input_field_names=["search_text"], output_field_names=["sparse_vector"],
    ))
    return schema


# 新集合同时建立稠密与稀疏索引。已有集合进入加载流程，供后续检索或写入复用。
def ensure_collection(client, name=COLLECTION):
    if not client.has_collection(collection_name=name):
        indexes = client.prepare_index_params()
        indexes.add_index(
            field_name="dense_vector", index_type="HNSW", metric_type="COSINE",
            params={"M": 16, "efConstruction": 200},
        )
        indexes.add_index(
            field_name="sparse_vector", index_type="SPARSE_INVERTED_INDEX",
            metric_type="BM25", params={"bm25_k1": 1.5, "bm25_b": 0.75},
        )
        client.create_collection(collection_name=name, schema=build_schema(), index_params=indexes)
    client.load_collection(collection_name=name)
