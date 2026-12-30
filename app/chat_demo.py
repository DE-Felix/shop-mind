"""本地三轮 SSE 演示。只连接本机，不打印令牌。"""

import json
from uuid import uuid4

import httpx

from app.config import CHAT_TOKENS


# 按推荐、商品序号追问、订单查询的顺序复用一个会话；最后读取历史消息，检查完整轮次是否落库。
def main():
    token = CHAT_TOKENS["demo-a"]
    if not token:
        raise SystemExit("请先配置 SHOP_TOKEN_A")
    with httpx.Client(base_url="http://127.0.0.1:8010", timeout=240, trust_env=False,
                      headers={"Authorization": f"Bearer {token}"}) as client:
        cid = client.post("/conversations").raise_for_status().json()["conversation_id"]
        print("会话", cid)
        for question in ["500元以内推荐耳机", "第二款续航多久", "昨天买的发货了吗"]:
            print("\n顾客：", question)
            body = {"message": question, "request_id": str(uuid4())}
            status = None
            with client.stream("POST", f"/conversations/{cid}/chat", json=body) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: "):
                        data = json.loads(line[6:])
                        if event == "delta":
                            print(data["text"], end="", flush=True)
                        elif event == "done":
                            status = data["status"]
                            print("\n结束状态", status)
                        elif event != "start":
                            print(f"[{event}]", data)
            if status != "ok":
                raise SystemExit("该轮未成功，请检查服务或历史记录。")
        history = client.get(f"/conversations/{cid}/messages").raise_for_status().json()
        print("已保存消息数", len(history["messages"]))


if __name__ == "__main__":
    main()
