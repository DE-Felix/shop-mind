"""明确的只读业务直接查库，复用 Agent 的卡片事件和会话状态。"""

import re
from datetime import datetime, timedelta

from app.memory import long_term
from app.memory.session_state import ORDER_CHOICE, ORDER_NUMBER, observe, position
from app.services.logistics_service import shipment_rows
from app.services.order_service import order_rows
from app.services.product_service import product_rows
from app.services.return_service import BEIJING


def reply(text):
    return [("delta", {"text": text})]


# 明确的查单或查物流用本人账号直接查库。无匹配订单时仍给出回答；问法超出这一分支才返回 None。
def order_query(engine, user, state, question):
    q = re.sub(r"\s+", "", question.strip("。！？?"))
    # 只匹配查询，改地址、催单、多意图等继续交给 Agent。
    q = re.sub(r"^(?:请|我想|我要|我先|能否|可以)?(?:帮我)?(?:查询|查看|看看|查查|查)?(?:一下)?", "", q)
    match = re.fullmatch(
        r"(?P<day>昨天|今天)?(?:我|我的)?(?:买的|下的|购买的)?(?:所有|全部|最近)?"
        r"(?:订单)?(?P<id>[A-Za-z]\d{4,}|这单|这笔|第[一二三四五六七八九十\d]+[笔单个])?"
        r"(?:订单)?(?:的)?(?P<field>物流|快递|包裹|订单|状态|发货)?(?:进度|状态|到哪了|怎么样)?(?:了吗|呢|吗|有哪些)?", q)
    if not match or not re.search(r"订单|物流|快递|包裹|发货|这单|这笔|第.+[笔单个]|[a-zA-Z]\d{4,}", q):
        return None
    oid = match["id"]
    if oid and ORDER_CHOICE.fullmatch(oid):
        # “第二笔”指上一轮订单卡片的第二项；重新查列表可能因新增订单而改变顺序。
        ids = state.get("pending", {}).get("ids", [])
        n = position(ORDER_CHOICE.fullmatch(oid)[1])
        if not 1 <= n <= len(ids):
            return reply("没有对应的订单序号，请提供订单号或重新查询订单。")
        oid = ids[n - 1]
    elif oid and ORDER_NUMBER.fullmatch(oid):
        oid = oid.upper()
    elif oid or (match["field"] in ("物流", "快递", "包裹") and not match["day"]):
        oid = state.get("order_id")
    day = None
    if match["day"]:
        day = datetime.now(BEIJING).date() - timedelta(days=int(match["day"] == "昨天"))
    with engine.connect() as db:
        if oid and day is None and match["field"] in ("物流", "快递", "包裹"):
            shipment = shipment_rows(db, user, oid)
            event = observe(state, "get_logistics", {"order_id": oid}, shipment or {"error": "未找到"})
            if not event:
                return reply("未找到这笔订单，请核对订单号。")
            note = "包裹进度见下方。" if shipment["packages"] else "暂时没有包裹记录。"
            return [event] + reply(f"订单 {oid} 当前为{shipment['status']}。{note}")
        rows = order_rows(db, user, oid, day=day)
    event = observe(state, "get_orders", {}, rows)
    if not rows:
        text = "当前账号没有查到符合条件的订单。"
    elif len(rows) == 1:
        text = f"订单 {rows[0]['order_id']} 当前为{rows[0]['status']}。点击订单可查看物流。"
    else:
        text = f"查到 {len(rows)} 笔订单，请选择一笔或告诉我序号。"
    return [event] + reply(text)


# 按预算推荐返回商品卡片并保存候选顺序；精确库存或价格查询按颜色返回。两者都以当次数据库结果为准。
def product_query(engine, user, state, question, product_id):
    q = re.sub(r"\s+", "", question.strip("。！？?"))
    budget = re.fullmatch(r"(?:请|帮我)?(?:预算)?(\d{1,5})(?:元|块)?以[内下](?:的)?推荐(?:一款)?耳机", q)
    simple = re.fullmatch(r"(?:请)?(?:帮我|给我)?推荐(?:一下|一款|一副)?耳机", q)
    if budget or simple or q in ("按我的偏好推荐耳机", "根据我的偏好推荐耳机", "按偏好推荐耳机"):
        with engine.connect() as db:
            prefs = long_term.load(db, user)
            if simple and not prefs and "budget" not in state:
                return None
            # 预算依次取本条消息、当前会话和账号偏好。聊天里用元，商品表里用分。
            cap = int(budget[1]) if budget else state.get("budget", prefs.get("budget"))
            rows = product_rows(db, max_price_fen=cap * 100 if cap is not None else None)
        # Python 排序稳定：先排颜色，再排功能，同等功能的商品仍按颜色偏好排列。
        if prefs.get("color"):
            rows.sort(key=lambda item: item["color"] != prefs["color"])
        if prefs.get("feature") == "主动降噪" or (not prefs.get("feature") and prefs.get("usage") == "通勤"):
            rows.sort(key=lambda item: "主动降噪" not in item["noise_mode"])
        elif prefs.get("feature") == "长续航":
            rows.sort(key=lambda item: -item["battery_hours"])
        event = observe(state, "search_products", {"max_price_yuan": cap}, rows)
        if not rows:
            return reply("当前预算内没有现货，可以试试提高预算。")
        label = f"{cap} 元以内" if cap is not None else "当前"
        return [event] + reply(f"{label}有 {len(event[1])} 款耳机可选。可以按序号追问续航或库存。")
    if not product_id:
        return None
    match = re.fullmatch(r"(?:请问|查一下)?(?:听澜)?(?:air-?(?:lite|s)|这款|它|第[一二三四五六七八九十\d]+款)"
                         r"(?:耳机)?(?:的)?(黑色|白色)?(?:还有货|有货|还有库存|库存多少|库存|多少钱|价格|售价)(?:吗|呢)?",
                         q, re.I)
    if not match:
        return None
    with engine.connect() as db:
        rows = product_rows(db, product_ids=[product_id], in_stock=False)
    if match[1]:
        rows = [row for row in rows if row["color"] == match[1]]
    if not rows:
        return reply("未查到该型号或颜色，请核对后再试。")
    state["product"] = {"product_id": product_id, "name": rows[0]["name"]}
    lines = [f"{r['color']} ¥{r['price_fen']/100:g}，库存 {r['available']} 件" for r in rows]
    return reply(rows[0]["name"] + "：" + "；".join(lines) + "。")
