"""需确认的操作由服务端产生卡片。模型只得到只读工具，不能代替用户确认。"""

import re

from app.services.order_service import order_rows
from app.services.return_service import Ineligible, inspect_item
from app.services.ticket_service import preview


def handoff(state, question, steps):
    card = preview("ticket", {"summary": question[:400], "steps": steps})
    state["confirmation"] = card
    return [("confirmation", card),
            ("delta", {"text": "如需人工跟进，请核对下方工单内容后确认提交。"})]


def route(engine, user, context, question):
    state = context.state
    # 任意新问题都会使旧确认失效，防止换单、换话题后仍可执行历史按钮。
    previous = state.pop("confirmation", None)
    choices = state.pop("return_choices", [])
    if question in ("取消", "取消申请", "取消退货") and (previous or choices):
        return [("delta", {"text": "已取消本次操作，没有提交申请。"})]
    if re.search(r"^(?:请|帮我|我要|我想)?(?:转|联系|找)?人工", question):
        if previous and previous["kind"] == "ticket":
            details = previous["details"]
            return handoff(state, details["summary"], details["steps"])
        last = next((m["content"] for m in reversed(context.history) if m["role"] == "user"), "")
        return handoff(state, question if len(question) > 6 else last or question, ["顾客主动要求人工协助"])
    number = re.search(r"\b([a-zA-Z]\d{4,})\b", question, re.ASCII)
    if not (re.search(r"耳机能退吗|能退货吗|可以退吗|还能退吗|^(?:申请|我要|办理|帮我|我想|想)?(?:申请)?退货|退货申请$|退货$",
                      question) or (number and (choices or "退" in question))):
        return None
    order_id = number[1].upper() if number else None
    with engine.connect() as conn:
        rows = order_rows(conn, user, order_id)
        options = []
        for order in rows:
            for item in order["items"]:
                oid, sku = order["order_id"], item["sku_id"]
                try:
                    option = inspect_item(conn, user, oid, sku)
                except Ineligible as exc:
                    option = dict(order_id=oid, sku_id=sku, name=item["name"],
                                  color=item["color"], blocked=str(exc))
                options.append(option)
    state["return_choices"] = [o for o in options if "blocked" not in o]
    result = [("return_options", options)]
    if not rows:
        return result + [("delta", {"text": "当前账号未找到对应订单，请核对订单号。"})]
    if not state["return_choices"]:
        return result + [("delta", {"text": options[0]["blocked"]})] + handoff(
            state, question, ["已核对本人订单、签收状态及售后资格", options[0]["blocked"]])
    return result + [("delta", {"text": "请选择要退的商品，填写原因并确认商品和配件状态。核对摘要后才能提交。"})]
