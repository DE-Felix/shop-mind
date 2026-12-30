import asyncio
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy import create_engine

from app.agent.streaming import generate
from app.database.mysql import inventory, metadata, orders, products, skus, users
from app.memory import short_term as memory
from app.memory.session_state import prepare


class Dialogue(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine("sqlite:///" + str(Path(directory) / "chat.db"))
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        with self.engine.begin() as db:
            for user in ("a", "b"):
                db.execute(users.insert().values(user_id=user, nickname=user))
            now = datetime.now(UTC).replace(tzinfo=None)
            for oid, user, days in [("A1001", "a", 0), ("A1002", "a", 1), ("B2001", "b", 1)]:
                db.execute(orders.insert().values(order_id=oid, user_id=user, status="运输中",
                                                 created_at=now-timedelta(days=days)))
            for pid, price, color in [("AIR-LITE", 23900, "白色"), ("AIR-S", 39900, "黑色")]:
                db.execute(products.insert().values(product_id=pid, name=pid, category="蓝牙耳机",
                                                    noise_mode="通话降噪", battery_hours=8))
                db.execute(skus.insert().values(sku_id=pid, product_id=pid, color=color, price_fen=price))
                db.execute(inventory.insert().values(sku_id=pid, available=5))
        self.cid = memory.create_conversation(self.engine, "a")
        self.enterContext(patch("app.agent.streaming.build_agent", side_effect=AssertionError("意外调用模型")))
        tool = self.enterContext(patch("app.agent.streaming.search_knowledge"))
        tool.ainvoke = AsyncMock(side_effect=AssertionError("意外调用向量检索"))

    # 在测试库中按线上顺序读取上下文、收集事件和提交轮次；传入既有请求编号时可检验偏好是否被重复写入。
    def ask(self, question, *, user="a", cid=None, rid=None):
        cid, rid = cid or self.cid, rid or str(uuid4())
        ctx = memory.load_context(self.engine, user, cid, rid, question)
        async def collect():
            return [item async for item in generate(self.engine, user, ctx, question)]
        events = ctx.replay or asyncio.run(collect())
        answer = "".join(data["text"] for kind, data in events if kind == "delta")
        if ctx.replay is None:
            memory.save_turn(self.engine, user, cid, rid, ctx, question, answer, events)
        return dict(events), answer

    def test_negation_and_policy_never_open_return(self):
        for question in ("我不想退货", "我不退货", "不用退货", "不退了", "取消退货"):
            with self.subTest(question=question):
                events, _ = self.ask(question)
                self.assertNotIn("return_options", events)
                self.assertNotIn("confirmation", events)
        with patch("app.agent.streaming.exact_sections", create=True, return_value=[
            dict(title="规则 · 申请期限", source="policies/current.md#期限", text="签收后七天")]):
            events, answer = self.ask("退货政策是什么？")
            self.assertNotIn("return_options", events)
            self.assertIn("七天", answer)
            self.assertIn("source", events)

    def test_explicit_logistics_wins_over_return_choices(self):
        ctx = memory.Context(0, [], {"return_choices": [{"order_id": "A1002"}]})
        memory.save_turn(self.engine, "a", self.cid, str(uuid4()), ctx, "退货", "请选择", [])
        events, _ = self.ask("我先看看 A1002 的物流")
        self.assertEqual(events["logistics"]["order_id"], "A1002")
        self.assertNotIn("return_options", events)
        self.assertNotIn("logistics", self.ask("查订单 B2001 的物流")[0])

    def test_order_followup_and_switch(self):
        self.assertEqual(len(self.ask("帮我查一下我的全部订单")[0]["orders"]), 2)
        self.assertEqual(self.ask("第二笔的物流")[0]["logistics"]["order_id"], "A1002")
        self.assertEqual(self.ask("昨天买的发货了吗")[0]["orders"][0]["order_id"], "A1002")
        state = {"pending": {"action": "choose_order", "ids": ["A1002"]}, "order_id": "A1002"}
        self.assertNotIn("A1002", prepare("Air S 续航多久", state))
        self.assertNotIn("pending", state)
        self.assertNotIn("order_id", state)

    def test_after_policy_switch_does_not_replay_policy(self):
        with patch("app.agent.streaming.exact_sections", return_value=[
                dict(title="退货规则 · 申请期限", source="policies/a", text="七天")]):
            self.ask("退货政策是什么")
            events, text = self.ask("你好")
            self.assertNotIn("source", events)
            self.assertNotIn("七天", text)

    def test_recommendation_with_saved_budget_and_explicit_override(self):
        self.ask("请记住我的预算为300元")
        cid = memory.create_conversation(self.engine, "a")
        self.assertEqual(len(self.ask("帮我推荐一款耳机", cid=cid)[0]["products"]), 1)
        self.assertEqual(len(self.ask("500元以内推荐耳机", cid=cid)[0]["products"]), 2)
        self.assertIn("300", self.ask("查看我的偏好", cid=cid)[1])

    # 制造两个基于同一版本的轮次，先提交后一个；前一个发生冲突时，其暂存偏好也必须随写入失败。
    def test_memory_writes_follow_turn_commit(self):
        ctx = memory.load_context(self.engine, "a", self.cid, "r", "记住我喜欢白色")
        async def pending():
            return [event async for event in generate(self.engine, "a", ctx, "记住我喜欢白色")]
        events = asyncio.run(pending())
        self.ask("记住我喜欢黑色")
        with self.assertRaises(memory.TurnConflict):
            memory.save_turn(self.engine, "a", self.cid, "r", ctx, "记住我喜欢白色", "好", events)
        self.assertIn("黑色", self.ask("查看我的偏好")[1])

    def test_scoped_summary_does_not_inject_other_topics_into_agent(self):
        self.ask("500元以内推荐耳机")
        self.ask("我的订单")
        self.ask("会话摘要")
        payloads = []
        class Capture:
            async def astream(self, payload, **kwargs):
                payloads.append(payload["messages"])
                yield {"type": "updates", "data": {}}
        with patch("app.agent.streaming.build_agent", return_value=Capture()):
            self.ask("订单为什么还没发货，能催一下吗")
        self.assertNotIn("500", str(payloads))
        self.assertNotIn("AIR-LITE", str(payloads))

    def test_recommendation_and_exact_section_no_model(self):
        events, _ = self.ask("500元以内推荐耳机")
        self.assertEqual([p["product_id"] for p in events["products"]], ["AIR-LITE", "AIR-S"])
        with patch("app.agent.streaming.exact_sections", create=True, return_value=[
            dict(title="Air S · 续航与充电", source="products/s.md#续航", text="约八小时")]):
            events, answer = self.ask("第二款续航多久")
        self.assertIn("八小时", answer)
        self.assertIn("source", events)
        self.assertIn("5", self.ask("Air S 还有库存吗")[1])

    def test_preferences_are_opt_in_user_scoped_and_replay_safe(self):
        self.ask("500元以内推荐耳机")
        other = memory.create_conversation(self.engine, "a")
        self.assertNotIn("500", self.ask("查看我的偏好", cid=other)[1])
        rid = str(uuid4())
        command = "记住我的预算是300元，喜欢白色，地铁通勤，电话13812345678"
        self.ask(command, rid=rid)
        saved = self.ask("查看我的偏好", cid=other)[1]
        for value in ("300", "白色", "通勤"):
            self.assertIn(value, saved)
        self.assertNotIn("13812345678", saved)
        self.assertNotIn("300", self.ask("查看我的偏好", user="b",
                         cid=memory.create_conversation(self.engine, "b"))[1])
        self.assertEqual(len(self.ask("按我的偏好推荐耳机", cid=other)[0]["products"]), 1)
        self.ask("清除我的偏好", cid=other)
        self.ask(command, rid=rid)
        self.assertNotIn("300", self.ask("查看我的偏好")[1])

    def test_session_summary_survives_window_without_crossing_sessions(self):
        self.ask("500元以内推荐耳机")
        for _ in range(6):
            self.ask("查订单 A1002 的物流")
        summary = self.ask("会话摘要")[1]
        self.assertIn("500", summary)
        self.assertIn("物流", summary)
        self.assertIn("A1002", summary)
        self.assertNotIn("运输中", summary)
        self.assertNotIn("500", self.ask("会话摘要", cid=memory.create_conversation(self.engine, "a"))[1])

    def test_after_topic_switch_unresolved_ordinal_requests_clarification(self):
        self.ask("500元以内推荐耳机")
        self.ask("我的订单")
        events, answer = self.ask("第二款续航多久")
        self.assertIn("序号", answer)
        self.assertNotIn("source", events)
        self.assertNotIn("A1002", answer)

    def test_no_long_term_budget_without_explicit_command_or_on_negation(self):
        self.ask("记住我不喜欢白色")
        self.assertNotIn("白色", self.ask("查看我的偏好")[1])
        self.ask("记住我的预算500元")
        self.ask("更新我的偏好，喜欢黑色")
        saved = self.ask("查看我的偏好")[1]
        self.assertIn("500", saved)
        self.assertIn("黑色", saved)

    def test_return_process_question_is_not_an_application(self):
        events, text = self.ask("我想了解怎么申请退货")
        self.assertNotIn("return_options", events)
        self.assertIn("确认提交", text)

    def test_changing_to_another_order_clears_pending_after_missing_shipment(self):
        self.ask("我的订单")
        self.ask("查订单 B2001 的物流")
        self.assertNotIn("logistics", self.ask("第二笔的物流")[0])
