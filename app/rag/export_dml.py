"""一次性导出本地 BGE-Reranker-v2-M3，不修改原始模型。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import onnx
import torch
from transformers import AutoModelForSequenceClassification

from app import config
from app.rag.directml import signature


class Scorer(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.model = AutoModelForSequenceClassification.from_pretrained(
            config.RERANKER_MODEL, local_files_only=True, dtype=torch.float16, attn_implementation="eager")
        if self.model.config.model_type != "xlm-roberta" or self.model.config.num_labels != 1:
            raise ValueError("仅支持单分数 XLM-RoBERTa 重排序模型")

    # 导出的图包含 sigmoid，输出可与线上精排阈值比较的单个分数；每一行对应一个问题与候选文本对。
    def forward(self, input_ids, attention_mask):
        logits = self.model(input_ids=input_ids, attention_mask=attention_mask, return_dict=False)[0]
        return logits.float().sigmoid()


# 先导出含参数输入的计算图，再将命名参数写入外部权重文件，用偏移和长度关联张量，最后校验整张图。
def export(folder):
    source = signature()
    net = Scorer().eval()
    ids = torch.full((2, 12), 4, dtype=torch.long)
    names = ["input_ids", "attention_mask"]
    path = folder / "reranker.onnx"
    # 单独流式写权重，避免序列化时在内存中保留多份 GB 级张量。
    torch.onnx.export(net, (ids, torch.ones_like(ids)), str(path), input_names=names,
                      output_names=["scores"], opset_version=17, dynamo=False,
                      export_params=False, do_constant_folding=False,
                      dynamic_axes={**{k: {0: "batch", 1: "length"} for k in names}, "scores": {0: "batch"}})
    graph = onnx.load(path)
    params = dict(net.named_parameters())
    with (folder / "weights.bin").open("wb") as file:
        for value in graph.graph.input[2:]:
            data = params[value.name].detach().numpy()
            tensor = onnx.TensorProto(name=value.name, data_type=onnx.TensorProto.FLOAT16,
                                      dims=data.shape, raw_data=b"")
            onnx.external_data_helper.set_external_data(
                tensor, location="weights.bin", offset=file.tell(), length=data.nbytes)
            tensor.ClearField("raw_data")
            data.tofile(file)
            graph.graph.initializer.append(tensor)
    del graph.graph.input[2:]
    onnx.save(graph, path)
    onnx.checker.check_model(str(path))
    (folder / "source.json").write_text(json.dumps(source), encoding="utf-8")


if __name__ == "__main__":
    target = config.DML_DIR
    target.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target) as tmp:
        export(Path(tmp))
        for name in ("weights.bin", "reranker.onnx", "source.json"):
            (Path(tmp) / name).replace(target / name)
    print(f"DirectML 模型已生成：{target}")
