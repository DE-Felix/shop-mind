from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from app.database.mysql import items, orders, products, skus


# 先按用户、订单号及北京时间下单日构建查询，再限制最近 20 笔；日期使用左闭右开的 UTC 区间。
def recent_orders(user_id, order_id=None, *, day=None):
    query = select(orders).where(orders.c.user_id == user_id)
    if order_id is not None:
        query = query.where(orders.c.order_id == order_id)
    if day is not None:
        start = datetime.combine(day, datetime.min.time(), timezone(timedelta(hours=8)))
        start = start.astimezone(UTC).replace(tzinfo=None)
        query = query.where(orders.c.created_at >= start,
                            orders.c.created_at < start + timedelta(days=1))
    return query.order_by(orders.c.created_at.desc(), orders.c.order_id).limit(20)


# 取得订单后批量读取明细，再按订单归组。总金额使用成交单价乘数量，以分累计。
def order_rows(conn, user_id, order_id=None, *, day=None):
    query = recent_orders(user_id, order_id, day=day)
    result = {}
    for order in conn.execute(query).mappings():
        result[order.order_id] = {
            "order_id": order.order_id,
            "status": order.status,
            "created_at": order.created_at.replace(tzinfo=UTC).isoformat(),
            "items": [],
            "total_fen": 0,
        }
    if not result:
        return []
    detail = (
        select(items, skus.c.product_id, skus.c.color, products.c.name)
        .select_from(items.join(skus).join(products))
        .where(items.c.order_id.in_(result.keys()))
        .order_by(items.c.sku_id)
    )
    for item in conn.execute(detail).mappings():
        order = result[item.order_id]
        order["items"].append(dict(item))
        order["total_fen"] += item.unit_price_fen * item.quantity
    return list(result.values())
