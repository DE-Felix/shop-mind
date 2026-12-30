"""商品序号按前端收到的卡片顺序解析。业务事实以本轮工具结果为准。"""

import re
from datetime import datetime, timedelta, timezone

ORDER_NUMBER = re.compile(r"\b([a-zA-Z]\d{4,})\b", re.ASCII)
ORDER_CHOICE = re.compile(r"第([一二三四五六七八九十]|\d+)[笔单个]")
TOPICS = {"product": "商品咨询", "order": "订单与物流", "return": "退货售后",
          "policy": "售后政策", "support": "人工服务"}


# 优先识别退货规则和流程，再匹配宽泛的“退货”。否则询问政策就可能进入办理分支，误弹商品选择表单。
def topic_for(question):
    if re.search(r"退货(?:政策|规则|条件|期限|要求|流程|怎么|如何)|[七7]天无理由|几天内能退|"
                 r"(?:怎么|如何|怎样)(?:申请|办理)?退货|(?:咨询|了解)(?:一下)?退货", question):
        return "policy"
    if re.search(r"物流|快递|包裹|发货", question):
        return "order"
    if re.search(r"退货|退了|能退|可以退|退款|售后", question):
        return "return"
    if ORDER_NUMBER.search(question) or re.search(r"订单|这单|这笔|第[一二三四五六七八九十\d]+[笔单]", question):
        return "order"
    if re.search(r"耳机|air[ -]?(?:lite|s)|推荐|续航|降噪|库存|有货|蓝牙|充电|多少钱|第.+款|这款|对比", question, re.I):
        return "product"
    return None


def switch_topic(state, topic):
    if not topic:
        return
    if topic != state.get("topic"):
        # 后续用轮数截取同话题的最近消息。转入新话题时从零开始，旧摘要仍可单独查看。
        state["topic_turns"] = 0
    state["topic"] = topic
    # 订单选择和商品候选各属于一个话题。离开话题时清掉这些指代，防止下一轮把“这单”或“第二款”关联到旧结果。
    if topic != "order":
        state.pop("pending", None)
        state.pop("order_id", None)
    if topic != "product":
        for key in ("product", "products", "budget"):
            state.pop(key, None)


def summarize(state, events):
    """有限字段滚动摘要，按主题覆盖，避免把原话、实时库存或物流状态当成新事实。"""
    topic = state.get("topic")
    if topic not in TOPICS:
        return
    state["topic_turns"] = state.get("topic_turns", 0) + 1
    summary = state.setdefault("summary", {})
    details = []
    if topic == "product":
        if "budget" in state:
            details.append(f"预算 {state['budget']} 元")
        if state.get("products"):
            details.append("候选 " + "、".join(p["name"] for p in state["products"][:5]))
        if state.get("product"):
            details.append("关注 " + state["product"]["name"])
    for kind, data in events:
        if kind == "source":
            details.append("查阅 " + data["title"][:60])
        elif kind == "orders":
            details.append(f"查询过 {len(data)} 笔订单")
        elif kind == "logistics":
            details.append(f"查看过订单 {data['order_id']} 的物流")
        elif kind == "return_options":
            details.append(f"核对过 {len(data)} 件商品的退货资格")
        elif kind == "confirmation":
            details.append("生成过退货预览" if data["kind"] == "return" else "生成过工单预览")
        elif kind == "receipt":
            details.append("回执 " + data["status"])
    summary[topic] = TOPICS[topic] + ("：" + "，".join(details)[:180] if details else "")


def position(value):
    return int(value) if value.isdigit() else "一二三四五六七八九十".index(value) + 1


# 将本轮的预算、序号和相对日期转成模型可用的提示，并更新当前话题。序号超出候选范围时返回 None，交由调用方澄清。
def prepare(question, state):
    switch_topic(state, topic_for(question))
    today = datetime.now(timezone(timedelta(hours=8))).date()
    hints = []
    budget = re.search(r"(\d+)\s*(?:元|块)?\s*以[内下]", question)
    if budget:
        state["budget"] = int(budget[1])
    if "budget" in state:
        hints.append(f"推荐预算上限 {state['budget']} 元")
    candidates = state.get("products", [])
    ordinal = re.search(r"第([一二三四五六七八九十]|\d+)款", question)
    if ordinal:
        index = position(ordinal[1])
        if not 1 <= index <= len(candidates):
            return None
        state["product"] = candidates[index - 1]
    if state.get("product") and (ordinal or re.search("这款|这个|它|该款", question)):
        item = state["product"]
        hints.append(f"本轮指代 {item['name']}，product_id={item['product_id']}")
    if "昨天" in question:
        hints.append(f"昨天为 {today - timedelta(days=1)}。查订单请调用 get_orders 并传 day")
    elif "今天" in question:
        hints.append(f"今天为 {today}")
    elif state.get("order_id") and re.search("这单|这笔|这个订单|快递呢|物流呢", question):
        hints.append(f"上一笔已查到的订单 {state['order_id']}")
    if "取消选择" in question:
        state.pop("pending", None)
    elif state.get("pending") and state["pending"]["action"] == "choose_order":
        ids = state["pending"]["ids"]
        choice = ORDER_CHOICE.search(question)
        if choice:
            n = position(choice[1])
            if not 1 <= n <= len(ids):
                return None
            hints.append(f"本轮选择订单 {ids[n - 1]}，请重新查询该订单")
        else:
            hints.append(f"待选择订单 {ids}")
    # 历史消息窗口有限；同一话题已有三轮后，把该话题的摘要附在问题后面，让更早的选择仍可作为背景。
    if state.get("topic_turns", 0) >= 3:
        summary = state.get("summary", {}).get(state.get("topic"))
        if summary:
            hints.append("本话题摘要（仅作背景）" + summary)
    if not hints:
        return question
    return question + "\n【会话上下文】" + "；".join(hints)


def observe(state, name, args, data):
    if name in ("search_products", "compare_products"):
        # 一个型号可有多个颜色。保留每个型号首次出现的顺序，使“第二款”和页面卡片对得上。
        unique = {}
        for row in data:
            unique.setdefault(row["product_id"], row)
        state["products"] = [{"product_id": key, "name": row["name"]}
                             for key, row in unique.items()]
        state["product"] = state["products"][0] if len(unique) == 1 else None
        if args.get("max_price_yuan") is not None:
            state["budget"] = args["max_price_yuan"]
        return "products", list(unique.values())
    if name == "search_knowledge" and data:
        if args.get("product_id") and args.get("knowledge_type") == "product":
            state["product"] = {"product_id": args["product_id"],
                                "name": data[0]["title"].split(" · ")[0]}
        return "source", {"source": data[0]["source"], "title": data[0]["title"]}
    if name == "get_orders":
        ids = [order["order_id"] for order in data]
        state.pop("pending", None)
        state["order_id"] = ids[0] if len(ids) == 1 else None
        if len(ids) > 1:
            state["pending"] = {"action": "choose_order", "ids": ids}
        return "orders", data
    if name == "get_logistics" and "error" in data:
        state.pop("order_id", None)
        state.pop("pending", None)
    if name == "get_logistics" and "error" not in data:
        state["order_id"] = args["order_id"]
        state.pop("pending", None)
        return "logistics", {"order_id": args["order_id"], **data}
    return None
