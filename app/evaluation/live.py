"""对正在运行的本地 API 检查真实工具参数、引用、拒答和时延。会留下演示会话，不提交申请。"""

import json
import math
from time import perf_counter

import httpx

from app.config import CHAT_TOKENS, ROOT


def main():
    questions = json.loads((ROOT/"tests/fixtures/heldout.json").read_text(encoding="utf-8"))
    rows = []
    with httpx.Client(base_url="http://127.0.0.1:8010", timeout=300, trust_env=False,
                      headers={"Authorization": "Bearer " + CHAT_TOKENS["demo-a"]}) as client:
        def new():
            return "/conversations/"+client.post("/conversations").raise_for_status().json()["conversation_id"]

        # 通过真实聊天接口收集整轮 SSE，分别记录业务事件和从发出请求到收到完整正文的耗时。
        def send(url, question):
            start = perf_counter()
            res = client.post(url+"/chat", json={"message": question}).raise_for_status()
            events = [(block.splitlines()[0][7:], json.loads(block.splitlines()[1][6:]))
                      for block in res.text.strip().split("\n\n")]
            data = dict(events)
            record = {"query": question, "ms": round(1000*(perf_counter()-start), 1),
                      "events": [e for e,d in events if e != "delta"],
                      "source": data.get("source", {}).get("source"),
                      "products": [p["product_id"] for p in data.get("products", [])],
                      "handoff": data.get("confirmation", {}).get("kind") == "ticket",
                      "status": data["done"]["status"]}
            print(record, flush=True)
            rows.append(record)
            return record

        url = new()
        first = send(url, "500元以内推荐耳机")
        second = send(url, "第二款续航多久")
        third = send(url, "昨天买的发货了吗")
        unknown = [send(new(), q["query"]) for q in questions if q.get("action") == "handoff"]
        checks = [first["products"] == ["AIR-LITE", "AIR-S"],
                  second["source"] == "products/air-s.md#续航与充电", "orders" in third["events"]]
    delays = sorted(r["ms"] for r in rows)
    report = dict(checks=checks, n=len(rows), p95_ms=delays[math.ceil(len(rows)*0.95)-1],
                  fallback=sum(r["handoff"] and r["status"]=="ok" for r in unknown), rows=rows)
    (ROOT/"reports/live.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if not all(checks) or report["fallback"] < 9 or any(r["status"]!="ok" for r in rows):
        raise SystemExit("检查 reports/live.json 中失败的用例")


if __name__ == "__main__":
    main()
