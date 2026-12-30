"""把 LangChain 的模型增量与工具结果拆成可展示事件。"""

import asyncio
import json
import re
from uuid import uuid4

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from app.agent.customer_agent import build_agent
from app.agent.tools.knowledge_tools import exact_sections, search_knowledge
from app.agent.quick_queries import product_query
from app.memory import long_term
from app.memory.session_state import observe, prepare, topic_for
from app.agent.intent_router import handoff, route
from app.rag.query_rewrite import needs_evidence, product_for, rewrite, supported


async def verify(args, question, hits):
    """只向同一知识类型、同一商品补检一次，不把其他型号的资料用作兜底。"""
    if supported(question, hits):
        return hits, False
    retry = dict(args, query=rewrite(question, args.get("product_id")))
    hits = await search_knowledge.ainvoke(retry)
    return (hits if supported(question, hits) else []), True


def insufficient(context, question):
    yield "delta", {"text": "两次检索都缺少可靠依据。"}
    yield from handoff(context.state, question, ["查询店铺知识库", "补全问题后再次检索，证据仍不足"])


# 把可精确回答的问法映射成已发布文档的章节标题。空元组让调用方继续走常规检索或模型决策。
def section_names(question, product_id, topic):
    if topic == "policy":
        return ("第一条 申请期限", "第二条 商品状态")
    if product_id not in ("AIR-S", "AIR-LITE"):
        return ()
    q = re.sub(r"\s+", "", question.strip(" 。！？?"))
    match = re.fullmatch(r"(?:请问)?(?:听澜)?(?:air-?(?:lite|s)|这款|它|该款|第[一二三四五六七八九十\d]+款)"
                         r"(?:耳机)?的?(续航|降噪模式|随盒配件)(?:时间)?(?:多久|多长|多少小时|有哪些|怎么样|呢)?", q, re.I)
    if not match:
        return ()
    return ("续航与充电" if match[1] == "续航" else match[1],)


def read_preferences(engine, user):
    with engine.connect() as conn:
        return long_term.load(conn, user)


# 此异步生成器依次产出工具进度、业务卡片和正文片段。消费方 api.chat.stream 负责把完整结果作为一轮提交。
async def generate(engine, user, context, question):
    # 阻塞式数据库查询放到工作线程，避免一个会话占住整个异步事件循环。
    direct = await asyncio.to_thread(route, engine, user, context, question)
    if direct is not None:
        for event in direct:
            yield event
        return
    resolved = prepare(question, context.state)
    if resolved is None:
        yield "delta", {"text": "没有找到对应序号，请提供商品型号或订单号。"}
        return
    product_id = product_for(question, context.state)
    topic = topic_for(question)
    if topic == "product":
        direct = await asyncio.to_thread(product_query, engine, user, context.state, question, product_id)
        if direct is not None:
            for event in direct:
                yield event
            return
        if "推荐" in question:
            prefs = await asyncio.to_thread(read_preferences, engine, user)
            if "budget" in context.state or "预算" in question:
                prefs.pop("budget", None)
            if prefs:
                resolved += "\n已保存偏好（本轮明确要求优先）：" + long_term.describe(prefs)
    headings = section_names(question, product_id, topic)
    if headings:
        yield "status", {"tool": "search_knowledge"}
        pid = None if topic == "policy" else product_id
        # 先按标题精确取已发布的章节。命中时直接发来源和原文，可省去向量编码、重排和聊天模型生成。
        sections = await asyncio.to_thread(exact_sections, pid, headings)
        if sections:
            args = {"knowledge_type": "product" if pid else "policy", "product_id": pid}
            for section in sections:
                yield observe(context.state, "search_knowledge", args, [section])
            prefix = sections[0]["title"].split(" · ")[0] + "：\n"
            yield "delta", {"text": prefix + "\n".join(s["text"] for s in sections)}
            return
    # 只给模型同一话题最近三轮，之前的有效约束来自摘要和结构化状态。
    count = min(context.state.get("topic_turns", 0), 3) * 2
    history = context.history[-count:] if count else []
    messages = [*history, {"role": "user", "content": resolved}]
    retried = False
    if topic == "policy" or needs_evidence(question, product_id):
        args = {"query": question, "product_id": None if topic == "policy" else product_id,
                "knowledge_type": "policy" if topic == "policy" else "product"}
        yield "status", {"tool": "search_knowledge"}
        hits = await search_knowledge.ainvoke(args)
        hits, retried = await verify(args, question, hits)
        if not hits:
            for event in insufficient(context, question):
                yield event
            return
        yield observe(context.state, "search_knowledge", args, hits)
        # 把提前查到的证据作为一次已完成的工具调用交给 Agent。两条消息用同一 ID 配对。
        call_id = str(uuid4())
        messages.extend([
            AIMessage(content="", tool_calls=[{"id": call_id, "name": "search_knowledge", "args": args}]),
            ToolMessage(content=json.dumps(hits, ensure_ascii=False), tool_call_id=call_id,
                        name="search_knowledge"),
        ])
    agent = build_agent(engine, authenticated_user_id=user)
    calls = {}
    streamed = False
    async for part in agent.astream({"messages": messages},
                                    stream_mode=["messages", "updates"], version="v2"):
        if part["type"] == "messages":
            chunk, _ = part["data"]
            if isinstance(chunk, AIMessageChunk) and isinstance(chunk.content, str) and chunk.content:
                streamed = True
                yield "delta", {"text": chunk.content}
            continue
        for update in part["data"].values():
            if not isinstance(update, dict):
                continue
            for msg in update.get("messages", []):
                if msg.type == "ai":
                    for call in msg.tool_calls:
                        calls[call["id"]] = call["args"]
                        yield "status", {"tool": call["name"]}
                    # updates 也可能带同一条完整回答；已经从 messages 发过增量时，跳过这份正文。
                    if not streamed and not msg.tool_calls and isinstance(msg.content, str) and msg.content:
                        yield "delta", {"text": msg.content}
                    streamed = False
                elif msg.type == "tool":
                    if msg.status == "error":
                        raise RuntimeError("tool error")
                    args = calls.get(msg.tool_call_id, {})
                    data = json.loads(msg.content)
                    if msg.name == "search_knowledge" and not supported(question, data):
                        if not retried:
                            data, retried = await verify(args, question, data)
                        else:
                            data = []
                        if not data:
                            for entry in insufficient(context, question):
                                yield entry
                            return
                        # 原模型上下文里是低相关结果，直接回传补检证据，防止混用两份材料。
                        yield observe(context.state, msg.name, args, data)
                        yield "delta", {"text": data[0]["text"]}
                        return
                    event = observe(context.state, msg.name, args, data)
                    if event:
                        yield event
                        if event[0] == "orders" and len(event[1]) > 1:
                            ids = "、".join(row["order_id"] for row in event[1])
                            yield "delta", {"text": f"查到多笔订单（{ids}），请告诉我想查看第几笔或提供订单号。"}
                            return
