"""只处理模拟店铺两款耳机的整行退货。数据库时间为 UTC，政策按北京时间自然日计算。"""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from app.database.mysql import cases, items, orders, products, skus
from app.services.order_service import recent_orders

BEIJING = timezone(timedelta(hours=8))


class Ineligible(ValueError):
    """可直接展示给顾客的拒绝原因，不包含其他人的订单信息。"""


def check_window(delivered, now):
    if not delivered:
        raise Ineligible("尚未签收，暂时无法办理无理由退货。")
    # 库内签收时间按 UTC 解释，先换算成北京时间的日期再比较。即使深夜签收，次日零点也算窗口的第一天。
    day = delivered.replace(tzinfo=UTC).astimezone(BEIJING).date()
    elapsed = (now.astimezone(BEIJING).date() - day).days
    # 半开区间 [次日零时, 第八天零时)，包含第七天最后一秒的所有微秒。
    if elapsed < 1:
        raise Ineligible("签收次日零点起可申请。")
    if elapsed > 7:
        raise Ineligible("已超过七天申请期限，可转人工核查。")
    return (day + timedelta(days=7)).isoformat()


# 列表和提交复核共用同一套资格判断。通过时返回订单行、数量与截止日，失败时抛出可展示的原因。
def _option(row, active, now):
    if row.status != "已签收":
        raise Ineligible("订单未处于已签收状态，无法办理无理由退货。")
    if row.category != "蓝牙耳机" or row.product_id not in ("AIR-S", "AIR-LITE"):
        raise Ineligible("该品类需要人工核查。")
    if active:
        raise Ineligible("该商品已有处理中申请，请查看原申请。")
    deadline = check_window(row.delivered_at, now or datetime.now(UTC))
    return dict(order_id=row.order_id, sku_id=row.sku_id, name=row.name, color=row.color,
                quantity=row.quantity, deadline=deadline)


def _item_query(user):
    return (select(orders.c.order_id, items.c.sku_id, orders.c.status, orders.c.delivered_at,
                   products.c.product_id, products.c.name, products.c.category,
                   skus.c.color, items.c.quantity)
            .select_from(orders.join(items).join(skus).join(products))
            .where(orders.c.user_id == user))


def return_options(conn, user, order_id=None):
    """按订单限量后批量读取明细和申请。None 表示无订单，空列表表示缺少明细。"""
    ids = conn.scalars(recent_orders(user, order_id).with_only_columns(orders.c.order_id)).all()
    if not ids:
        return None
    rows = conn.execute(_item_query(user).where(orders.c.order_id.in_(ids))
                        .order_by(orders.c.created_at.desc(), orders.c.order_id, items.c.sku_id)).all()
    if not rows:
        return []
    # 退货按订单中的整行商品办理。批量查同一批订单行的申请，再逐行给出可退或受阻原因。
    keys = [f"{row.order_id}:{row.sku_id}" for row in rows]
    active = set(conn.scalars(select(cases.c.active_item).where(cases.c.active_item.in_(keys))))
    now = datetime.now(UTC)
    options = []
    for row, key in zip(rows, keys):
        try:
            options.append(_option(row, key in active, now))
        except Ineligible as exc:
            options.append(dict(order_id=row.order_id, sku_id=row.sku_id, name=row.name,
                                color=row.color, blocked=str(exc)))
    return options


def inspect_item(conn, user, order_id, sku_id, *, lock=False, now=None):
    """预览与提交共用规则。提交时按固定顺序锁订单行再查处理中申请。"""
    query = _item_query(user).where(orders.c.order_id == order_id, items.c.sku_id == sku_id)
    row = conn.execute(query.with_for_update() if lock else query).first()
    if not row:
        raise Ineligible("未找到该订单商品，请检查账号和订单号。")
    active = select(cases.c.case_id).where(cases.c.active_item == f"{order_id}:{sku_id}")
    return _option(row, conn.scalar(active.with_for_update() if lock else active), now)


# 重新读取订单行生成申请摘要。客户端仅提供订单、SKU、原因和确认项，数量与截止日取自业务数据。
def validate(conn, user, data, *, lock=False):
    item = inspect_item(conn, user, data["order_id"], data["sku_id"], lock=lock)
    if data.get("intact") is not True or data.get("complete") is not True:
        raise Ineligible("请确认商品完好且配件齐全。缺件或疑似质量问题请转人工。")
    reason = data.get("reason", "").strip()
    if not reason:
        raise Ineligible("请填写退货原因。")
    return dict(item, reason=reason, intact=True, complete=True)
