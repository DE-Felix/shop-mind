"""商品序号按前端收到的卡片顺序解析。业务事实以本轮工具结果为准。"""

import re
from datetime import datetime, timedelta, timezone


def prepare(question, state):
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
        index = int(ordinal[1]) if ordinal[1].isdigit() else "一二三四五六七八九十".index(ordinal[1]) + 1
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
        choice = re.search(r"第([一二三四五六七八九十]|\d+)[笔单个]", question)
        if choice:
            n = int(choice[1]) if choice[1].isdigit() else "一二三四五六七八九十".index(choice[1]) + 1
            if not 1 <= n <= len(ids):
                return None
            hints.append(f"本轮选择订单 {ids[n - 1]}，请重新查询该订单")
        else:
            hints.append(f"待选择订单 {ids}")
    if not hints:
        return question
    return question + "\n【会话上下文】" + "；".join(hints)


def observe(state, name, args, data):
    if name in ("search_products", "compare_products"):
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
    if name == "get_logistics" and "error" not in data:
        state["order_id"] = args["order_id"]
        state.pop("pending", None)
        return "logistics", {"order_id": args["order_id"], **data}
    return None
