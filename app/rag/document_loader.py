"""读取店铺资料。Markdown 使用 JSON 元数据头，FAQ 使用 JSON 问答列表。"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from langchain_text_splitters import MarkdownHeaderTextSplitter

DATA = Path(__file__).resolve().parents[2] / "data"
FOLDERS = {"products": "product", "policies": "policy", "faq": "faq"}


@dataclass(frozen=True)
class Document:
    doc_id: str
    version: int
    title: str
    source: str
    knowledge_type: str
    product_id: str | None
    active: bool
    sections: tuple[tuple[str, str], ...]


def required(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必须是非空文本")
    return value.strip()


# Markdown 顶部的 JSON 头提供版本等元数据，一级标题是文档名，二级标题划定可引用的章节。
def parse_markdown(text):
    header = re.fullmatch(r"---\n(.+?)\n---\n+# ([^\n]+)\n(.*)", text, re.S)
    if not header:
        raise ValueError("需要 JSON 元数据头和一级标题")
    metadata, title, body = header.groups()
    # 三级及以下标题随正文保留，避免拆开单个政策条款或问答。
    splitter = MarkdownHeaderTextSplitter(headers_to_split_on=[("##", "section")])
    body = re.sub(r"^##[ \t]+", "## ", body, flags=re.M)
    sections = splitter.split_text(body)
    if any("section" not in part.metadata for part in sections):
        raise ValueError("正文必须放在二级标题下")
    # LangChain 会跳过空章节并合并相邻同名章节，发布前检查原始标题数。
    if len(sections) != len(re.findall(r"^##(?: |$)", body, re.M)):
        raise ValueError("二级标题为空、重名或缺少正文")
    pairs = [(part.metadata["section"], part.page_content) for part in sections]
    return json.loads(metadata), title, pairs


# 根据资料类型统一转换成 Document。source 使用相对于资料根目录的路径，因此同一个引用可用于不同电脑。
def read_document(path, root, kind):
    text = path.read_text(encoding="utf-8-sig").strip()
    if path.suffix.lower() == ".md":
        meta, title, pairs = parse_markdown(text)
    else:
        meta = json.loads(text)
        if not isinstance(meta, dict) or not isinstance(meta.get("items"), list):
            raise ValueError("JSON 需要 items 列表")
        title = meta.get("title")
        keys = ("question", "answer") if kind == "faq" else ("heading", "content")
        pairs = ((item[keys[0]], item[keys[1]]) for item in meta["items"])

    if not isinstance(meta, dict):
        raise ValueError("元数据必须为对象")
    doc_id = required(meta.get("doc_id"), "doc_id")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", doc_id):
        raise ValueError("doc_id 仅允许 1 至 64 位字母、数字、下划线或连字符")
    if type(meta.get("version")) is not int or meta["version"] < 1:
        raise ValueError("version 必须为正整数")
    if type(meta.get("active")) is not bool:
        raise ValueError("需要明确设置 active 为 true 或 false")
    product = meta.get("product_id")
    if kind == "product" or product is not None:
        product = required(product, "product_id")
    sections = tuple((required(h, "标题"), required(c, "正文")) for h, c in pairs)
    if not sections or len({h for h, _ in sections}) != len(sections):
        raise ValueError("章节或问题为空或重名")
    return Document(doc_id, meta["version"], required(title, "title"),
                    path.relative_to(root).as_posix(), kind, product, meta["active"], sections)


# 按资料类型和文档 ID 选最高版本，再看其 active 标记；撤下新版时旧政策不会重新进入索引。
def load_documents(root=DATA):
    """校验全部版本。对同一文档，仅发布最高版本，停用新版时禁止回退。"""
    root = Path(root)
    latest = {}
    seen = set()
    for folder, kind in FOLDERS.items():
        directory = root / folder
        if not directory.is_dir():
            raise ValueError(f"缺少资料目录 {directory}")
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".json"}:
                continue
            try:
                doc = read_document(path, root, kind)
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"{path}: {exc}") from exc
            key = kind, doc.doc_id
            if (key, doc.version) in seen:
                raise ValueError(f"{path}: 文档 ID 和版本重复")
            seen.add((key, doc.version))
            if key not in latest or doc.version > latest[key].version:
                latest[key] = doc
    return [doc for doc in latest.values() if doc.active]
