"""20 条可重放的多轮业务验收。每条任务创建独立开发订单，清理仅限自身生成的主键。"""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config
from app.database.mysql import cases, conversations, items, messages, orders, turns
from app.main import app

TASKS = json.loads((config.ROOT / "tests/fixtures/tasks.json").read_text(encoding="utf-8"))


@unittest.skipUnless(config.DB_PASSWORD and config.DB_NAME.endswith("_dev"), "仅开发库")
class Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.object(config, "WARMUP", False))
        cls.enterClassContext(patch.object(config, "CHAT_TOKENS", {"demo-a": "A", "demo-b": "B"}))
        cls.client = cls.enterClassContext(TestClient(app))
        cls.client.headers["Authorization"] = "Bearer A"
        cls.engine = app.state.engine

    def setUp(self):
        self.ids = []
        self.oid = "T" + str(uuid4().int)[:18]
        self.now = datetime.now(UTC).replace(tzinfo=None)
        with self.engine.begin() as db:
            db.execute(orders.insert().values(order_id=self.oid, user_id="demo-a", status="已签收",
                       created_at=self.now-timedelta(days=4), delivered_at=self.now-timedelta(days=2)))
            db.execute(items.insert().values(order_id=self.oid, sku_id="S-WHITE",
                                             quantity=1, unit_price_fen=39900))
        self.addCleanup(self.cleanup)
        self.url = self.new()

    def new(self):
        cid = self.client.post("/conversations").raise_for_status().json()["conversation_id"]
        self.ids.append(cid)
        return "/conversations/" + cid

    def cleanup(self):
        with self.engine.begin() as db:
            for table in (cases, turns, messages, conversations):
                db.execute(table.delete().where(table.c.conversation_id.in_(self.ids)))
            for table in (items, orders):
                db.execute(table.delete().where(table.c.order_id == self.oid))

    def ask(self, question):
        res = self.client.post(self.url + "/chat", json={"message": question}).raise_for_status()
        events = {block.splitlines()[0][7:]: json.loads(block.splitlines()[1][6:])
                  for block in res.text.strip().split("\n\n")}
        self.assertEqual(events["done"]["status"], "ok")
        return events

    def preview(self, **changes):
        body = dict(order_id=self.oid, sku_id="S-WHITE", reason="不喜欢颜色", intact=True, complete=True)
        return self.client.post(self.url+"/returns/preview", json={**body, **changes})

    def act(self, card, confirm=True, url=None, **extras):
        return self.client.post((url or self.url)+"/actions",
                                json=dict(action_id=card["action_id"], confirm=confirm, **extras))

    # 用 fixtures/tasks.json 的场景编号驱动业务操作。并发确认、重复请求及越权访问分别走真实接口。
    def check_task(self, n):
        if n == 17:
            self.ask("第三款呢")
            card = self.ask("转人工")["confirmation"]
            self.assertEqual(card["details"]["summary"], "第三款呢")
            self.assertEqual(self.act(card).raise_for_status().json(), self.act(card).json())
            return
        if n == 20:
            with patch("app.agent.streaming.search_knowledge") as tool:
                tool.ainvoke = AsyncMock(return_value=[])
                self.ask("第三款呢")
                card = self.ask("Air S 防水吗")["confirmation"]
                self.assertEqual(tool.ainvoke.await_count, 2)
                self.assertEqual(tool.ainvoke.await_args.args[0]["product_id"], "AIR-S")
                self.assertEqual(card["kind"], "ticket")
            return
        opts = self.ask("退货 " + self.oid)["return_options"]
        self.assertEqual(opts[0]["sku_id"], "S-WHITE")
        if n == 18:
            self.assertEqual(self.ask("退货 B2002")["return_options"], [])
            return
        if n == 16:
            self.assertIn("blocked", self.ask("退货 A1003")["return_options"][0])
            return
        if n == 13:
            self.assertEqual(self.preview(reason="  ").status_code, 422)
            return
        card = self.preview(complete=n != 8, intact=n != 9).raise_for_status().json()
        self.assertEqual(card["kind"], "ticket" if n in (8, 9) else "return")
        if n == 1:
            return
        if n in (2, 8):
            self.assertIn("case_id", self.act(card).raise_for_status().json())
        elif n in (3, 4):
            with ThreadPoolExecutor(max_workers=1 if n == 3 else 6) as pool:
                numbers = list(pool.map(lambda _: self.act(card).raise_for_status().json()["case_id"], range(6)))
            self.assertEqual(len(set(numbers)), 1)
        elif n in (5, 9):
            self.act(card, False).raise_for_status()
            self.assertEqual(self.act(card).status_code, 409)
        elif n == 6:
            self.ask("退货 A1001")
            self.assertEqual(self.act(card).status_code, 409)
        elif n == 7:
            headers = {"Authorization": "Bearer B"}
            self.assertEqual(self.client.get(self.url+"/messages", headers=headers).status_code, 404)
            r = self.client.post(self.url+"/actions", headers=headers,
                                 json=dict(action_id=card["action_id"], confirm=True))
            self.assertEqual(r.status_code, 404)
        elif n in (10, 11):
            changes = (dict(delivered_at=self.now-timedelta(days=9)) if n == 10 else dict(status="已退货"))
            with self.engine.begin() as db:
                db.execute(orders.update().where(orders.c.order_id == self.oid).values(**changes))
            self.assertEqual(self.act(card).status_code, 409)
        elif n == 12:
            self.act(card).raise_for_status()
            self.assertIn("已有", self.ask("退货 "+self.oid)["return_options"][0]["blocked"])
        elif n == 14:
            self.assertEqual(self.act(card, sku_id="S-BLACK").status_code, 422)
        elif n == 15:
            self.assertEqual(self.act(card, url=self.new()).status_code, 409)
        elif n == 19:
            old, self.url = self.url, self.new()
            self.ask("退货 "+self.oid)
            other = self.preview().raise_for_status().json()
            with ThreadPoolExecutor(2) as pool:
                responses = [pool.submit(self.act, card, True, old), pool.submit(self.act, other)]
                self.assertEqual(sorted(f.result().status_code for f in responses), [200, 409])
        else:
            self.fail("没有对应的验收步骤")

    # 除检查响应外，再按本用例创建的会话读取业务表，核对实际建单数、归属及提交内容。
    def run_case(self, task):
        self.check_task(task["scenario"])
        with self.engine.connect() as db:
            rows = db.execute(select(cases).where(cases.c.conversation_id.in_(self.ids))).all()
        self.assertEqual(len(rows), task["expected_rows"])
        for row in rows:
            self.assertEqual(row.user_id, "demo-a")
            self.assertEqual(row.kind, task["expected_kind"])
            if row.kind == "return":
                self.assertEqual(row.details["order_id"], self.oid)
                self.assertEqual(row.details["reason"], "不喜欢颜色")
            else:
                self.assertTrue(row.details["steps"] and row.details["summary"])


for task in TASKS:
    setattr(Workflows, f"test_flow_{task['scenario']:02}", lambda self, t=task: self.run_case(t))
