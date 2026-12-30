import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from app.rag.chunker import chunk_document
from app.rag.document_loader import load_documents, parse_markdown, read_document
from app.rag.ingest import build_chunks


# 用实际资料校验来源标注，再构造临时文件测试重复章节、文档版本和切分边界；这些检查发生在发布前。
class KnowledgeTests(unittest.TestCase):
    def test_dev_labels(self):
        cases = Path(__file__).resolve().parents[1] / "fixtures" / "knowledge_dev.json"
        questions = json.loads(cases.read_text(encoding="utf-8"))
        self.assertEqual(len(questions), 10)
        chunks = build_chunks()
        self.assertEqual(len(chunks), 18)
        self.assertEqual(chunks, build_chunks())
        for case in questions:
            if "clarify" in case:
                self.assertTrue(case["clarify"])
                continue
            matches = [c for c in chunks if c.source == case["source"]]
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0].product_id, case.get("product_id"))
            self.assertIn(case["expected"], matches[0].content)
        self.assertFalse(any("returns-v1" in c.source for c in chunks))

    def test_stable_when_reordered(self):
        for doc in load_documents():
            before = chunk_document(doc)
            after = chunk_document(replace(doc, sections=doc.sections[::-1]))
            self.assertCountEqual(before, after)
            if doc.knowledge_type != "product":
                self.assertEqual(before, chunk_document(doc, max_chars=3))

    def test_long_section(self):
        doc = next(d for d in load_documents() if d.knowledge_type == "product")
        text = "适用于通勤。支持两台设备同时连接。" * 10
        parts = chunk_document(replace(doc, sections=(("连接", text),)), max_chars=12)
        self.assertTrue(all(0 < len(c.content) <= 12 for c in parts))
        self.assertEqual("".join(c.content for c in parts), text)

    # 用不重复的字符定位重叠区间，直接比较切片边界，确保下一章节的正文不会混入上一个知识块。
    def test_product_overlap_stays_inside_section(self):
        doc = next(d for d in load_documents() if d.knowledge_type == "product")
        text = "".join(chr(0x4e00 + n) for n in range(600))
        doc = replace(doc, sections=(("使用", text), ("电池", "续航十小时。")))
        first, second, last = chunk_document(doc)
        self.assertEqual(first.content, text[:360])
        self.assertEqual(second.content, text[310:])
        self.assertEqual(last.content, "续航十小时。")
        self.assertEqual(len({first.chunk_id, second.chunk_id, last.chunk_id}), 3)

    def test_complete_markdown_policies_and_faq(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "test.md"
            content = "申请条件。" * 100
            path.write_text(
                '---\n{"doc_id":"demo","version":2,"active":true}\n---\n'
                f'# 说明\n## 如何申请？\n{content}\n\n### 补充\n请提交凭证。\n'
                '## 如何撤销？\n在详情页撤销。', encoding="utf-8-sig"
            )
            for kind in ("policy", "faq"):
                first, second = chunk_document(read_document(path, root, kind))
                self.assertEqual(first.source, "test.md#如何申请？")
                self.assertIn(content, first.content)
                self.assertIn("### 补充", first.content)
                self.assertTrue(first.content.endswith("请提交凭证。"))
                self.assertEqual(second.content, "在详情页撤销。")

    def test_reject_missing_or_repeated_section(self):
        for body in ("## 空\n## 标题\n新", "## 重复\n旧\n## 重复\n新", "无标题正文"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse_markdown("---\n{}\n---\n# 商品\n" + body)

    def test_versions_and_invalid_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("products", "policies", "faq"):
                (root / name).mkdir()
            path = root / "policies" / "one.json"
            record = dict(doc_id="demo", title="政策", active=True, version=1,
                          items=[dict(heading="条款", content="旧版")])
            path.write_text(json.dumps(record), encoding="utf-8")
            second = path.with_name("two.json")
            second.write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "版本重复"):
                load_documents(root)
            record.update(version=2, active=False)
            second.write_text(json.dumps(record), encoding="utf-8")
            self.assertEqual(load_documents(root), [])
            with self.assertRaisesRegex(ValueError, "没有有效资料"):
                build_chunks(root)
            second.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "two.json"):
                build_chunks(root)
