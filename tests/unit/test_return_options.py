import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine, event

from app.agent.intent_router import route
from app.database.mysql import cases, items, metadata, orders, products, skus
from app.services.return_service import inspect_item


class ReturnOptions(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.ctx = SimpleNamespace(state={})
        yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
        with self.engine.begin() as db:
            db.execute(orders.insert(), [
                dict(order_id=oid, user_id=user, status="已签收", created_at=yesterday,
                     delivered_at=yesterday)
                for oid, user in [("A1001", "a"), ("A1002", "a"), ("B1001", "b")]
            ])

    def test_missing_details_offer_manual_review_only_for_own_order(self):
        stream = route(self.engine, "a", self.ctx, "A1001退货")
        events = dict(stream)
        self.assertEqual(events["return_options"], [])
        self.assertEqual(events["confirmation"]["kind"], "ticket")
        self.assertIn("明细", "".join(data["text"] for kind, data in stream if kind == "delta"))
        other = dict(route(self.engine, "a", self.ctx, "B1001退货"))
        self.assertNotIn("confirmation", other)
        self.assertEqual(other["return_options"], [])

    # 在构造好数据后再监听 SQL 执行次数；同时检查他人订单隔离、已有申请拦截及可退列表，防止以漏查换取提速。
    def test_options_batch_queries_keep_active_case_and_ownership_checks(self):
        with self.engine.begin() as db:
            db.execute(products.insert().values(product_id="AIR-S", name="S", category="蓝牙耳机",
                                                noise_mode="ANC", battery_hours=8))
            db.execute(skus.insert(), [dict(sku_id=s, product_id="AIR-S", color=s, price_fen=100)
                                       for s in ("s1", "s2", "s3")])
            db.execute(items.insert(), [
                dict(order_id=o, sku_id=s, quantity=1, unit_price_fen=100)
                for o in ("A1001", "A1002", "B1001") for s in ("s1", "s2", "s3")
            ])
            db.execute(cases.insert().values(case_id="r", action_id="x", user_id="a",
                        conversation_id="c", kind="return", status="待审核",
                        active_item="A1001:s1", details={}))
            expected = inspect_item(db, "a", "A1002", "s1")
        queries = []
        event.listen(self.engine, "before_cursor_execute", lambda *args: queries.append(args[2]))
        options = dict(route(self.engine, "a", self.ctx, "退货"))["return_options"]
        self.assertEqual(len(options), 6)
        self.assertIn("处理中", options[0]["blocked"])
        self.assertEqual(options[3], expected)
        self.assertEqual(self.ctx.state["return_choices"], options[1:])
        self.assertLessEqual(len(queries), 3)
