"""真实 MySQL 和 FastAPI，替换模型以稳定验证 SSE 与失败分支。"""

import json
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from app import config
from app.database.mysql import conversations, messages, turns
from app.main import app
from app.memory import short_term as memory


# 按 LangChain 的消息与更新两种格式产生工具调用、卡片和文本片段，使流式接口能在真实数据库上稳定复测。
class StubAgent:
    async def astream(self, payload, **options):
        name = "search_products"
        call = {"id": "t1", "name": name, "args": {"max_price_yuan": 500}}
        rows = [{"name": "甲", "product_id": "A"}, {"name": "乙", "product_id": "B"}]
        if len(payload["messages"]) == 1:
            for node, msg in [
                ("model", AIMessage(content="", tool_calls=[call])),
                ("tools", ToolMessage(content=json.dumps(rows), name=name, tool_call_id="t1")),
            ]:
                yield {"type": "updates", "data": {node: {"messages": [msg]}}}
        for word in ["回复", "\n完成"]:
            yield {"type": "messages", "data": (AIMessageChunk(content=word), {})}
        if payload["messages"][0]["content"] == "fail":
            raise RuntimeError("private")


@unittest.skipUnless(config.DB_PASSWORD and config.DB_NAME.endswith("_dev"), "需要开发库")
class ChatTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, "WARMUP", False))
        self.enterContext(patch.object(config, "CHAT_TOKENS", {"demo-a": "a", "demo-b": "b"}))
        self.agent = self.enterContext(patch("app.agent.streaming.build_agent", return_value=StubAgent()))
        self.client = self.enterContext(TestClient(app))
        self.client.headers["Authorization"] = "Bearer a"
        self.cid = self.client.post("/conversations").json()["conversation_id"]
        self.path = "/conversations/" + self.cid
        self.addCleanup(self.cleanup_conversation)

    def cleanup_conversation(self):
        with app.state.engine.begin() as conn:
            for table in [turns, messages, conversations]:
                conn.execute(table.delete().where(table.c.conversation_id == self.cid))

    def send(self, message, rid=None):
        body = {"message": message, "request_id": rid or str(uuid4())}
        res = self.client.post(self.path + "/chat", json=body)
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/event-stream", res.headers["content-type"])
        return [(pair[0][7:], json.loads(pair[1][6:]))
                for pair in (block.splitlines() for block in res.text.strip().split("\n\n"))]

    def test_memory_source_and_paging(self):
        events = self.send("推荐耳机")
        self.assertEqual([e for e, _ in events], ["start", "status", "products", "delta", "delta", "done"])
        self.agent.assert_called_once_with(app.state.engine, authenticated_user_id="demo-a")
        hits = [{"source": "B.md", "title": "乙", "text": "续航8小时", "score": 0.91}]
        with patch("app.agent.streaming.search_knowledge") as tool:
            tool.ainvoke = AsyncMock(return_value=hits)
            events = self.send("第二款续航多久")
            self.assertEqual(tool.ainvoke.await_args.args[0]["product_id"], "B")
            self.assertIn(("source", {"source": "B.md", "title": "乙"}), events)
        page = self.client.get(self.path + "/messages?limit=2").json()
        self.assertEqual(page["messages"][1]["content"], "回复\n完成")
        page = self.client.get(self.path + "/messages", params={"after": page["next_after"]}).json()
        self.assertEqual(len(page["messages"]), 2)
        self.assertEqual(page["messages"][0]["content"], "第二款续航多久")

    def test_isolation_and_validation(self):
        self.assertIn(self.cid, [x["id"] for x in self.client.get("/conversations").json()])
        self.assertEqual(self.client.post(self.path + "/chat", json={"message": " "}).status_code, 422)
        self.assertEqual(self.client.post(self.path + "/chat",
                         json={"message": "hi", "user_id": "demo-b"}).status_code, 422)
        self.client.headers["Authorization"] = "Bearer b"
        self.assertNotIn(self.cid, [x["id"] for x in self.client.get("/conversations").json()])
        self.assertEqual(self.client.get(self.path + "/messages").status_code, 404)
        self.assertEqual(self.client.post(self.path + "/chat", json={"message": "hi"}).status_code, 404)
        self.client.headers.clear()
        self.assertEqual(self.client.post("/conversations").status_code, 401)
        self.agent.assert_not_called()

    def test_cors(self):
        for port, expected in [(5173, 200), (8888, 400)]:
            headers = {"Origin": f"http://localhost:{port}", "Access-Control-Request-Method": "POST",
                       "Access-Control-Request-Headers": "authorization,content-type"}
            r = self.client.options(self.path + "/chat", headers=headers)
            self.assertEqual(r.status_code, expected)
            self.assertEqual("access-control-allow-origin" in r.headers, expected == 200)

    # 覆盖三种时序：同号同题回放，同号异题拒绝，读取后会话被更新则旧轮次不能写入。
    def test_replay_conflict_and_stale_save(self):
        rid = str(uuid4())
        ctx = memory.load_context(app.state.engine, "demo-a", self.cid, rid, "hi")
        self.send("hi", rid)
        self.assertTrue(self.send("hi", rid)[0][1]["replay"])
        self.assertEqual(self.agent.call_count, 1)
        res = self.client.post(self.path + "/chat", json={"message": "other", "request_id": rid})
        self.assertEqual(res.status_code, 409)
        with self.assertRaises(memory.TurnConflict):
            memory.save_turn(app.state.engine, "demo-a", self.cid, str(uuid4()), ctx, "x", "y", [])
        self.assertEqual(len(self.client.get(self.path + "/messages").json()["messages"]), 2)

    def test_partial_failure(self):
        events = self.send("fail")
        self.assertEqual(events[-1], ("done", {"status": "error"}))
        self.assertNotIn("private", str(events))
        self.assertFalse(self.client.get(self.path + "/messages").json()["messages"])
