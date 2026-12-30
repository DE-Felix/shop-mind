"""每次请求由服务端绑定已验证的用户身份，禁止跨账号复用工具实例。"""

from app.agent.tools.logistics_tools import logistics_tool
from app.agent.tools.order_tools import order_tool
from app.agent.tools.product_tools import product_tools


# 返回本次请求可调用的业务工具列表。订单和物流工具持有当前账号，跨账号缓存这个列表会用错查询身份。
def read_tools(engine, *, authenticated_user_id: str):
    if not isinstance(authenticated_user_id, str) or not authenticated_user_id.strip():
        raise ValueError("请先登录")
    return [
        *product_tools(engine),
        order_tool(engine, authenticated_user_id),
        logistics_tool(engine, authenticated_user_id),
    ]
