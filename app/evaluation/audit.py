"""对保存的排名做等长敏感性分析。保留完整结果，避免把短列表误算成完整十条。"""

import json
import re
from statistics import mean

from app.config import ROOT


def template(text):
    # 去掉型号、数字和标点后检查重复模板，避免简单换型号污染开发集。
    return re.sub(r"air[\s-]*(?:s|lite)|听澜|[\W\d_]+", "", text.casefold())


# 先排查开发题与留出题的模板重合，再按题目和目标块对齐各检索方式，以同一批完整候选比较排名。
def main():
    fixtures = ROOT / "tests/fixtures"
    dev, test = (json.loads((fixtures / filename).read_text(encoding="utf-8"))
                 for filename in ("knowledge_dev.json", "heldout.json"))
    templates = [template(t["query"]) for t in test]
    assert len(set(templates)) == len(templates) == 70
    assert not set(templates).intersection(template(d["query"]) for d in dev)
    groups = json.loads((ROOT/"reports/retrieval.json").read_text(encoding="utf-8"))["groups"]
    aligned = list(zip(*(g["rows"] for g in groups.values()), strict=True))
    for records in aligned:
        assert len({(r["query"], r["target"]) for r in records}) == 1
    # 只在共同返回十个不同主键的查询上比较。该子集偏向词项覆盖好的题，不能外推。
    same = [records for records in aligned if all(len(set(r["top10"])) == 10 for r in records)]
    data = {"templates": len(templates), "all": len(aligned), "complete": len(same),
            "queries": [row[0]["query"] for row in same], "groups": {}}
    for i, name in enumerate(groups):
        ranks = [row[i]["rank"] for row in same]
        data["groups"][name] = {"hits": sum((rank or 11) <= 5 for rank in ranks),
                                "mrr10": round(mean(1/rank if rank else 0 for rank in ranks), 4)}
    print(len(same), data["groups"])
    (ROOT/"reports/length_audit.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
