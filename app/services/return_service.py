"""只处理模拟店铺两款耳机的整行退货。数据库时间为 UTC，政策按北京时间自然日计算。"""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from app.database.mysql import cases, items, orders, products, skus

BEIJING = timezone(timedelta(hours=8))


class Ineligible(ValueError):
    """可直接展示给顾客的拒绝原因，不包含其他人的订单信息。"""


def check_window(delivered, now):
    if not delivered:
        raise Ineligible("尚未签收，暂时无法办理无理由退货。")
    day = delivered.replace(tzinfo=UTC).astimezone(BEIJING).date()
    elapsed = (now.astimezone(BEIJING).date() - day).days
    # 半开区间 [次日零时, 第八天零时)，包含第七天最后一秒的所有微秒。
    if elapsed < 1:
        raise Ineligible("签收次日零点起可申请。")
    if elapsed > 7:
        raise Ineligible("已超过七天申请期限，可转人工核查。")
    return (day + timedelta(days=7)).isoformat()


def inspect_item(conn, user, order_id, sku_id, *, lock=False, now=None):
    """预览与提交共用规则。提交时按固定顺序锁订单行再查处理中申请。"""
    query = (select(orders.c.status, orders.c.delivered_at, products.c.product_id,
                    products.c.name, products.c.category, skus.c.color, items.c.quantity)
             .select_from(orders.join(items).join(skus).join(products))
             .where(orders.c.user_id == user, orders.c.order_id == order_id,
                    items.c.sku_id == sku_id))
    row = conn.execute(query.with_for_update() if lock else query).first()
    if not row:
        raise Ineligible("未找到该订单商品，请检查账号和订单号。")
    if row.status != "已签收":
        raise Ineligible("订单未处于已签收状态，无法办理无理由退货。")
    if row.category != "蓝牙耳机" or row.product_id not in ("AIR-S", "AIR-LITE"):
        raise Ineligible("该品类需要人工核查。")
    active = select(cases.c.case_id).where(cases.c.active_item == f"{order_id}:{sku_id}")
    if conn.scalar(active.with_for_update() if lock else active):
        raise Ineligible("该商品已有处理中申请，请查看原申请。")
    deadline = check_window(row.delivered_at, now or datetime.now(UTC))
    return dict(order_id=order_id, sku_id=sku_id, name=row.name, color=row.color,
                quantity=row.quantity, deadline=deadline)


def validate(conn, user, data, *, lock=False):
    item = inspect_item(conn, user, data["order_id"], data["sku_id"], lock=lock)
    if data.get("intact") is not True or data.get("complete") is not True:
        raise Ineligible("请确认商品完好且配件齐全。缺件或疑似质量问题请转人工。")
    reason = data.get("reason", "").strip()
    if not reason:
        raise Ineligible("请填写退货原因。")
    return dict(item, reason=reason, intact=True, complete=True)
