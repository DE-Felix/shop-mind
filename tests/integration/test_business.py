"""针对已初始化的独立开发库验证 B1 与 B2。"""

import unittest
from uuid import uuid4

from sqlalchemy import delete, func, select, update

from app import config
from app.agent.tools.readonly import read_tools
from app.database.mysql import create_db, inventory, orders, skus
from app.database.seed import seed


# 使用开发库验证工具实际返回的金额、库存及账号范围。涉及库存变化的用例使用临时 SKU 或未提交事务。
@unittest.skipUnless(config.DB_PASSWORD and config.DB_NAME.endswith("_dev"), "需要开发库")
class BusinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_db()
        cls.addClassCleanup(cls.engine.dispose)

    def tools(self, user):
        return {t.name: t for t in read_tools(self.engine, authenticated_user_id=user)}

    def test_repeated_seed_keeps_updates(self):
        with self.engine.connect() as conn:
            count = select(func.count()).select_from(orders)
            previous = conn.scalar(count)
            conn.execute(update(inventory).where(inventory.c.sku_id == "S-BLACK").values(available=7))
            seed(conn)
            seed(conn)
            self.assertEqual(previous, conn.scalar(count))
            self.assertEqual(conn.scalar(select(inventory.c.available)
                                         .where(inventory.c.sku_id == "S-BLACK")), 7)
            # 退出连接后回滚本次事务。

    def test_budget_and_comparison(self):
        tools = self.tools("demo-a")
        rows = tools["search_products"].invoke({"keyword": "耳机", "max_price_yuan": 300})
        self.assertEqual([row["product_id"] for row in rows], ["AIR-LITE"])
        rows = tools["compare_products"].invoke({"product_ids": ["AIR-S", "AIR-LITE"]})
        self.assertEqual({row["battery_hours"] for row in rows}, {8, 10})
        self.assertTrue(any(row["available"] == 0 for row in rows))

    # 同一订单分别以本人和另一账号查询，同时校验订单总额按分计算，以及模型工具参数不暴露 user_id。
    def test_order_isolation_and_prices(self):
        alice = self.tools("demo-a")
        bob = self.tools("demo-b")
        self.assertNotIn("user_id", alice["get_orders"].args)
        self.assertNotIn("user_id", alice["get_logistics"].args)
        self.assertEqual(self.tools("demo-empty")["get_orders"].invoke({}), [])
        self.assertEqual(len(alice["get_orders"].invoke({})), 3)
        self.assertEqual(alice["get_orders"].invoke({"order_id":"A1001"})[0]["total_fen"], 61800)
        self.assertEqual(bob["get_orders"].invoke({"order_id":"B2001"})[0]["status"], "已退货")
        for tools, other in [(alice, "B2001"), (bob, "A1001")]:
            self.assertEqual(tools["get_orders"].invoke({"order_id":other}), [])
            self.assertEqual(tools["get_logistics"].invoke({"order_id":other}),
                             tools["get_logistics"].invoke({"order_id":"missing"}))

    def test_packages(self):
        tool = self.tools("demo-a")["get_logistics"]
        self.assertEqual(len(tool.invoke({"order_id":"A1001"})["packages"]), 2)
        self.assertEqual(tool.invoke({"order_id":"A1003"}), {"status":"待发货", "packages":[]})

    def test_live_stock(self):
        sku = "test-" + uuid4().hex
        tool = self.tools("demo-a")["check_inventory"]

        def quantity():
            return next(row["available"] for row in tool.invoke({"product_id": "AIR-S"})
                        if row["sku_id"] == sku)

        with self.engine.begin() as conn:
            conn.execute(skus.insert().values(sku_id=sku, product_id="AIR-S",
                                              color="测试", price_fen=39900))
            conn.execute(inventory.insert().values(sku_id=sku, available=3))
        try:
            self.assertEqual(quantity(), 3)
            with self.engine.begin() as conn:
                conn.execute(update(inventory).where(inventory.c.sku_id == sku).values(available=0))
            self.assertEqual(quantity(), 0)
        finally:
            with self.engine.begin() as conn:
                conn.execute(delete(inventory).where(inventory.c.sku_id == sku))
                conn.execute(delete(skus).where(skus.c.sku_id == sku))
