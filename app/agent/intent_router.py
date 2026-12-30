"""需确认的操作由服务端产生卡片。模型只得到只读工具，不能代替用户确认。"""

import re

from app.agent.quick_queries import order_query, reply
from app.memory import long_term
from app.memory.session_state import ORDER_NUMBER, switch_topic, topic_for
from app.services.return_service import return_options
from app.services.ticket_service import preview


# 将待核对的工单摘要写入本轮会话状态，并生成与之对应的确认卡；提交仍需携带卡上的 action_id。
def handoff(state, question, steps):
    card = preview("ticket", {"summary": question[:400], "steps": steps})
    state["confirmation"] = card
    return [("confirmation", card),
            ("delta", {"text": "如需人工跟进，请核对下方工单内容后确认提交。"})]


# 返回事件列表表示本轮已处理，返回 None 才继续知识检索或 Agent。即使后续切换路径，旧确认卡也会从本轮状态中移除。
def route(engine, user, context, question):
    state = context.state
    # 任意新问题都会使旧确认失效，防止换单、换话题后仍可执行历史按钮。
    previous = state.pop("confirmation", None)
    choices = state.pop("return_choices", [])
    q = question.strip(" 。！？?")
    if q in ("会话摘要", "查看会话摘要", "总结本次对话"):
        # 摘要会同时展示多个话题，不把这条回答回填到后续模型消息。
        state["topic"] = "summary"
        state["topic_turns"] = 0
        summary = state.get("summary", {})
        return reply("本次会话摘要：\n" + "\n".join(summary.values()) if summary else "本次会话还没有可总结的业务记录。")
    if q in ("你好", "您好", "你好呀", "在吗"):
        switch_topic(state, "greeting")
        return reply("你好，我可以帮你选耳机、查物流或办理售后。")
    result = long_term.command(engine, user, context, question)
    if result:
        switch_topic(state, "memory")
        return reply(result)
    if q in ("取消", "取消申请", "取消选择", "取消退货") or re.search(
            r"(?:不|别|不用|不想|不要|不打算|不需要|放弃|取消)(?:申请|办理)?退货|不退了", q):
        state.pop("pending", None)
        if not re.search("物流|快递|发货", q):
            return reply("已退出当前选择或预览，不会提交新申请。已提交的申请不受影响。")
        # 例如“不退了，查物流”同时包含取消和新问题。清除选择后取最后一个分句继续识别，保留用户要查物流的意图。
        q = re.split(r"[,，。]", q)[-1]
    if re.search(r"^(?:请|帮我|我要|我想)?(?:转|联系|找)?人工", question):
        switch_topic(state, "support")
        if previous and previous["kind"] == "ticket":
            details = previous["details"]
            return handoff(state, details["summary"], details["steps"])
        last = next((m["content"] for m in reversed(context.history) if m["role"] == "user"), "")
        return handoff(state, question if len(question) > 6 else last or question, ["顾客主动要求人工协助"])
    number = ORDER_NUMBER.search(q)
    # 展示过可退商品后，单独回复订单号表示继续办理；带“物流”等意图的完整问句重新路由。
    choosing = choices and re.fullmatch(r"(?:我选|选择|订单)?\s*[A-Za-z]\d{4,}", q)
    topic = "return" if choosing else topic_for(q)
    if not topic and state.get("pending") and re.search("第.+个", q):
        topic = "order"
    switch_topic(state, topic)
    if topic == "order":
        return order_query(engine, user, state, q)
    if topic == "policy" and re.search("流程|怎样|怎么|如何", q):
        return reply("发送“退货”查询可申请的商品，选择商品并填写原因，核对摘要后点击确认提交。")
    applying = re.fullmatch(r"(?:请|麻烦)?(?:我要|帮我|我想|想|给我)?(?:申请|办理)?退货(?:申请)?(?:\s*[a-zA-Z]\d{4,})?", q)
    eligibility = re.search(r"(?:能|可以)退(?:货)?吗", q)
    if topic != "return" or not (choosing or applying or eligibility or
                                 (number and re.search("能退|可以退|退货$", q))):
        return None
    order_id = number[1].upper() if number else None
    with engine.connect() as conn:
        options = return_options(conn, user, order_id)
    result = [("return_options", options or [])]
    # 无匹配订单时请用户核对订单号；已找到订单但没有明细时，给出人工核查入口。两种结果在界面上需要不同提示。
    if options is None:
        return result + [("delta", {"text": "当前账号未找到对应订单，请核对订单号。"})]
    if not options:
        reason = "当前订单缺少商品明细，暂时无法自助退货。"
        return result + [("delta", {"text": reason})] + handoff(state, question, [reason])
    state["return_choices"] = [o for o in options if "blocked" not in o]
    if not state["return_choices"]:
        return result + [("delta", {"text": options[0]["blocked"]})] + handoff(
            state, question, ["已核对本人订单、签收状态及售后资格", options[0]["blocked"]])
    return result + [("delta", {"text": "请选择要退的商品，填写原因并确认商品和配件状态。核对摘要后才能提交。"})]
