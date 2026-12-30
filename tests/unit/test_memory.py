import unittest

from app.memory.session_state import observe, prepare


# 直接操作会话状态，重放推荐与查单后的序号追问，检查去重顺序、预算和过期订单指代。
class MemoryTests(unittest.TestCase):
    def test_variant_order_and_budget(self):
        state = {}
        prepare("500元以内推荐耳机", state)
        a = {"product_id": "A", "name": "甲"}
        b = {"product_id": "B", "name": "乙"}
        self.assertEqual(observe(state, "search_products", {}, [a, a, b]), ("products", [a, b]))
        self.assertIn("product_id=B", prepare("第二款呢", state))
        self.assertIn("500", prepare("这款呢", state))
        self.assertIsNone(prepare("第三款", state))

    def test_choose_order(self):
        state = {}
        observe(state, "get_orders", {}, [{"order_id": "A1"}, {"order_id": "A2"}])
        self.assertIn("选择订单 A2", prepare("第二笔", state))
        self.assertIsNone(prepare("第0笔", state))
        observe(state, "get_logistics", {"order_id": "A2"}, {"packages": []})
        self.assertNotIn("pending", state)
        self.assertIn("A2", prepare("这单呢", state))
        self.assertNotIn("A2", prepare("昨天买的发货了吗", state))
        observe(state, "get_orders", {}, [])
        self.assertIsNone(state["order_id"])
