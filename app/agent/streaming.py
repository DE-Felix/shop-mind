"""把 LangChain 的模型增量与工具结果拆成可展示事件。"""

import asyncio
import json
from uuid import uuid4

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from app.agent.customer_agent import build_agent
from app.agent.tools.knowledge_tools import search_knowledge
from app.memory.session_state import observe, prepare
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
    if question == "取消选择":
        yield "delta", {"text": "已退出选择，订单状态未变。"}
        return
    agent = build_agent(engine, authenticated_user_id=user)
    messages = [*context.history, {"role": "user", "content": resolved}]
    # 历史推荐里可能已有普通续航数字，参数追问仍需拿到该型号的原文。
    product_id = product_for(question, context.state)
    retried = False
    if needs_evidence(question, product_id):
        args = {"query": question, "product_id": product_id, "knowledge_type": "product"}
        yield "status", {"tool": "search_knowledge"}
        hits = await search_knowledge.ainvoke(args)
        hits, retried = await verify(args, question, hits)
        if not hits:
            for event in insufficient(context, question):
                yield event
            return
        yield observe(context.state, "search_knowledge", args, hits)
        call_id = str(uuid4())
        messages.extend([
            AIMessage(content="", tool_calls=[{"id": call_id, "name": "search_knowledge", "args": args}]),
            ToolMessage(content=json.dumps(hits, ensure_ascii=False), tool_call_id=call_id,
                        name="search_knowledge"),
        ])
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
