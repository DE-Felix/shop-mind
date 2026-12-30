"""Windows 本地 BGE 重排序。固定常见输入形状，避免按每个序列长度重复编译。"""

import json
from pathlib import Path

from app import config

BATCH = 10
MAX_LENGTH = 512


# 记录来源权重、模型配置和分词器的修改时间；与导出时的清单不同就需要重新生成加速文件。
def signature():
    folder = Path(config.RERANKER_MODEL)
    files = ("model.safetensors", "config.json", "tokenizer.json")
    return {name: (folder / name).stat().st_mtime_ns for name in files}


class DirectML:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        folder = config.DML_DIR
        if json.loads((folder / "source.json").read_text(encoding="utf-8")) != signature():
            raise RuntimeError("精排模型有更新，请重新运行 python -m app.rag.export_dml")
        if "DmlExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("未安装 onnxruntime-directml")
        opts = ort.SessionOptions()
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.intra_op_num_threads = 2
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(folder / "reranker.onnx"), sess_options=opts,
            providers=[("DmlExecutionProvider", {"device_id": config.DML_DEVICE_ID})])
        self.session.disable_fallback()
        if "DmlExecutionProvider" not in self.session.get_providers():
            raise RuntimeError("DirectML 初始化失败")
        self.tokenizer = Tokenizer.from_file(str(Path(config.RERANKER_MODEL) / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=MAX_LENGTH)
        self.pad = self.tokenizer.token_to_id("<pad>")

    # 先把问题和每段候选正文共同分词，再按最长序列选定长度档位。最终分数与输入文本保持相同顺序。
    def __call__(self, query, texts):
        import numpy as np

        scores = []
        for start in range(0, len(texts), BATCH):
            pairs = [(query, text) for text in texts[start:start + BATCH]]
            tokens = self.tokenizer.encode_batch(pairs)
            longest = max(len(row.ids) for row in tokens)
            # 把输入长度向上归到 128、256、512 三档，同一档可以复用计算形状。分词器已把超长输入截到 512。
            length = next(n for n in (128, 256, MAX_LENGTH) if longest <= n)
            ids = np.full((BATCH, length), self.pad, dtype=np.int64)
            mask = np.zeros_like(ids)
            for i, row in enumerate(tokens):
                ids[i, :len(row.ids)] = row.ids
                mask[i, :len(row.ids)] = row.attention_mask
            # 填满末批，避免全掩码行产生无效的注意力结果。只返回真实条目。
            ids[len(tokens):] = ids[0]
            mask[len(tokens):] = mask[0]
            result = self.session.run(["scores"], {"input_ids": ids, "attention_mask": mask})[0]
            scores.extend(result[:len(tokens)].reshape(-1).tolist())
        return scores
