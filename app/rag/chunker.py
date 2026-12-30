"""章节、条款、问答独立成块。版本和章节摘要写入主键，沿用现有 Milvus 字段。"""

from hashlib import sha256

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.rag.models import Chunk


# 商品章节允许在内部切成相邻片段，政策条款和 FAQ 各自保持完整。主键包含版本、标题摘要和片段序号，可追溯同一来源。
def chunk_document(doc, max_chars=360, *, overlap=50):
    if max_chars < 1:
        raise ValueError("分块长度必须为正数")
    if not doc.active:
        return []
    splitter = None
    if doc.knowledge_type == "product":
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=max_chars,
            chunk_overlap=overlap if overlap < max_chars else 0,
            separators=["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""],
            keep_separator="end",
        )
    chunks = []
    for heading, body in doc.sections:
        title = f"{doc.title} · {heading}"
        source = f"{doc.source}#{heading}"
        section_id = sha256(heading.encode()).hexdigest()[:20]
        prefix = f"{doc.knowledge_type}:{doc.doc_id}:v{doc.version}:{section_id}"
        # 只有商品说明允许在章节内部继续切分，政策和 FAQ 须保留完整语义。
        parts = splitter.split_text(body) if splitter else [body]
        for index, content in enumerate(parts):
            chunk = Chunk(f"{prefix}:{index}", content, doc.knowledge_type,
                          doc.product_id, title, source)
            for field, limit in (("content", 60000), ("title", 1024), ("source", 2048),
                                 ("product_id", 256), ("chunk_id", 256)):
                if len((getattr(chunk, field) or "").encode()) > limit:
                    raise ValueError(f"{source} 的 {field} 超过 {limit} 字节")
            chunks.append(chunk)
    return chunks
