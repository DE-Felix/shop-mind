"""从项目根目录运行 python -m app.rag.ingest 预览，增加 --publish 发布。"""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from app.rag.chunker import chunk_document
from app.rag.document_loader import DATA, load_documents


# 加载各类型资料的生效版本并排序。发布前检查空集合和重复主键，保证相同输入生成稳定的快照。
def build_chunks(root=DATA):
    chunks = [chunk for doc in load_documents(root) for chunk in chunk_document(doc)]
    if not chunks:
        raise ValueError("没有有效资料，已取消发布")
    if len({chunk.chunk_id for chunk in chunks}) != len(chunks):
        raise ValueError("知识块 ID 重复")
    return sorted(chunks, key=lambda chunk: chunk.chunk_id)


# 新集合名由整批分块内容确定。写入并核对数量后才切换读取别名，发布失败时读者仍可访问原快照。
def publish(client, chunks, *, alias="shop_catalog", encoder=None):
    """整库发布。只有写入、校验成功后才将读取别名指向新集合。"""
    from app.rag.retriever import Retriever

    if not chunks:
        raise ValueError("禁止发布空知识库")
    payload = json.dumps([asdict(chunk) for chunk in chunks], sort_keys=True, ensure_ascii=False)
    digest = sha256(payload.encode()).hexdigest()[:24]
    target = f"{alias}_m3_{digest}"
    aliases = client.list_aliases()
    if isinstance(aliases, dict):
        aliases = aliases["aliases"]
    current = client.describe_alias(alias)["collection_name"] if alias in aliases else None
    if current and not current.startswith(f"{alias}_m3_"):
        raise ValueError(f"{alias} 已指向其他来源的集合，停止发布")
    if not current and client.has_collection(collection_name=alias):
        raise ValueError(f"{alias} 已是实体集合，停止发布")
    if current == target:
        return target
    options = {"encoder": encoder} if encoder is not None else {}
    writer = Retriever(client, target, **options)
    writer.upsert(chunks)
    count = client.query(collection_name=target, filter="", output_fields=["count(*)"],
                         consistency_level="Strong")[0]["count(*)"]
    if count != len(chunks):
        raise RuntimeError(f"集合 {target} 预期 {len(chunks)} 块，实际 {count} 块")
    switch = client.alter_alias if current else client.create_alias
    switch(collection_name=target, alias=alias)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    chunks = build_chunks(args.data)
    print(len(chunks), dict(Counter(chunk.knowledge_type for chunk in chunks)))
    for chunk in chunks:
        print(chunk.chunk_id, chunk.source)
    if args.publish:
        from app.config import CATALOG
        from app.database.milvus import connect

        client = connect()
        try:
            print(CATALOG, "->", publish(client, chunks, alias=CATALOG))
        finally:
            client.close()


if __name__ == "__main__":
    main()
