from datetime import date

from langchain_core.tools import tool

from app.services.order_service import order_rows


# user_id 来自认证流程。返回的工具只对模型暴露订单号和下单日期，两个条件都可省略。
def order_tool(engine, user_id):
    @tool
    def get_orders(order_id: str | None = None, day: date | None = None) -> list:
        """查询本人订单，day 用北京时间下单日 YYYY-MM-DD。金额为分，多笔匹配时请用户选择。"""
        with engine.connect() as conn:
            return order_rows(conn, user_id, order_id, day=day)

    return get_orders
