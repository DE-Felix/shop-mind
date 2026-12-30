import unittest
from datetime import datetime, timedelta

from app.services.return_service import BEIJING, check_window, Ineligible
from app.rag.query_rewrite import supported, product_for


class ReturnBoundary(unittest.TestCase):
    def test_do_not_infer_from_model_name(self):
        hit = {"title": "听澜 Air S · 续航", "text": "充电盒续航32小时", "score": 0.98}
        self.assertFalse(supported("Air S 支持无线充电吗", [hit]))
        self.assertFalse(supported("Air S 有语音助手吗", [hit]))
        self.assertTrue(supported("第二款续航多久", [hit]))
        self.assertEqual(product_for("Air Lite 续航多久", {"product":{"product_id":"AIR-S"}}), "AIR-LITE")

    # 测试时间取在北京时间申请窗口两端，覆盖次日零点前一瞬和第八天零点，检验半开区间是否正确。
    def test_beijing_calendar(self):
        delivered = datetime(2026, 12, 25, 16, 1)  # 北京时间 26 日 00:01
        start = datetime(2026, 12, 27, tzinfo=BEIJING)
        for valid in [start, start+timedelta(days=7, microseconds=-1)]:
            self.assertEqual(check_window(delivered, valid), "2027-01-02")
        for invalid in [start-timedelta(seconds=1), start+timedelta(days=7)]:
            with self.assertRaises(Ineligible):
                check_window(delivered, invalid)
