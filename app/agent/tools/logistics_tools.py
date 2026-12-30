from langchain_core.tools import tool

from app.services.logistics_service import shipment_rows


# 已找到订单但还没有包裹时返回空 packages；查不到本人订单时返回 error，供会话清除旧订单指代。
def logistics_tool(engine, user_id):
    @tool
    def get_logistics(order_id: str) -> dict:
        """查询本人订单状态及全部包裹。packages 为空代表暂时没有物流记录。"""
        with engine.connect() as conn:
            result = shipment_rows(conn, user_id, order_id)
            return result or {"error": "未找到该订单"}

    return get_logistics
