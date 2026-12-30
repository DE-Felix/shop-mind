import asyncio
import json
import logging
from secrets import compare_digest
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import config
from app.agent.streaming import generate
from app.memory import short_term as memory
from app.services.return_service import Ineligible, validate
from app.services.ticket_service import preview, decide
from app.agent.intent_router import handoff
from app.database.mysql import conversations, messages as chat_messages

router = APIRouter(prefix="/conversations", tags=["会话"])
bearer = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)
GENERATION_TIMEOUT = 210  # 秒，给前端 240 秒的请求时限留出保存和传输时间


def authenticate(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """从服务端令牌表确定唯一用户。缺失和重复的令牌均拒绝访问。"""
    matches = [user for user, token in config.CHAT_TOKENS.items()
               if auth and token and compare_digest(token.encode(), auth.credentials.encode())]
    if len(matches) != 1:
        raise HTTPException(401, "请提供有效的访问令牌", headers={"WWW-Authenticate": "Bearer"})
    return matches[0]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=1000)
    request_id: UUID = Field(default_factory=uuid4)


@router.get("")
def list_chats(request: Request, user: str = Depends(authenticate)):
    """只用本人第一条问题做标题，不把其他会话的正文和订单发送给浏览器。"""
    first = (select(chat_messages.c.content)
             .where(chat_messages.c.conversation_id == conversations.c.conversation_id,
                    chat_messages.c.role == "user")
             .order_by(chat_messages.c.message_id).limit(1).scalar_subquery())
    stmt = (select(conversations.c.conversation_id, first.label("title"))
            .where(conversations.c.user_id == user).order_by(conversations.c.created_at.desc(),
                                                           conversations.c.conversation_id).limit(50))
    with request.app.state.engine.connect() as conn:
        return [{"id": row.conversation_id, "title": (row.title or "新对话")[:32]}
                for row in conn.execute(stmt)]


@router.post("", status_code=201)
def create(request: Request, user: str = Depends(authenticate)):
    """复用 lifespan 创建的连接池，给当前用户建立独立会话。"""
    return {"conversation_id": memory.create_conversation(request.app.state.engine, user)}


@router.get("/{conversation_id}/messages")
def messages(request: Request, conversation_id: UUID, after: int = Query(0, ge=0),
             limit: int = Query(50, ge=1, le=100), user: str = Depends(authenticate)):
    try:
        rows = memory.history(request.app.state.engine, user, str(conversation_id), after, limit)
    except memory.MissingConversation:
        raise HTTPException(404, "会话不存在") from None
    return {"messages": rows, "next_after": rows[-1]["message_id"] if rows else after}


def sse(event, data):
    # 先编码 JSON，确保模型正文里的换行不会截断 SSE 帧。
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream(engine, user, cid, rid, ctx, question):
    yield sse("start", {"request_id": rid, "replay": ctx.replay is not None})
    # 上次回答已提交时，按原顺序重发保存的事件。即使浏览器没收到上次的结束帧，这次也无需再次生成或调用工具。
    if ctx.replay is not None:
        for event, data in ctx.replay:
            yield sse(event, data)
    else:
        events = []
        text = []
        try:
            async with asyncio.timeout(GENERATION_TIMEOUT):
                async for event, data in generate(engine, user, ctx, question):
                    if event == "delta":
                        text.append(data["text"])
                    # 浏览器逐片收到原始文本；数据库合并相邻文本片段，同时保留卡片与正文的先后顺序。
                    if event == "delta" and events and events[-1][0] == "delta":
                        events[-1][1]["text"] += data["text"]
                    else:
                        events.append([event, data.copy()])
                    yield sse(event, data)
            answer = "".join(text)
            if not answer.strip():
                raise ValueError("empty answer")
            # 只有保存成功才能发送 done=ok，断流时客户端用原请求号重试。
            await asyncio.to_thread(memory.save_turn, engine, user, cid, rid, ctx,
                                    question, answer, events)
        except TimeoutError:
            yield sse("error", {"message": "响应超时，请稍后重试。"})
            yield sse("done", {"status": "error"})
            return
        except memory.TurnConflict:
            yield sse("error", {"message": "会话已更新，请刷新历史后重试。"})
            yield sse("done", {"status": "conflict"})
            return
        except Exception as exc:
            logger.warning("Chat %s failed: %s", rid, type(exc).__name__)
            yield sse("error", {"message": "查询未完成，请稍后重试。"})
            yield sse("done", {"status": "error"})
            return
    yield sse("done", {"status": "ok"})


@router.post("/{conversation_id}/chat", responses={200: {"content": {"text/event-stream": {}}}},
             response_class=StreamingResponse)
def chat(request: Request, conversation_id: UUID, body: ChatRequest, user: str = Depends(authenticate)):
    engine = request.app.state.engine
    cid, rid = str(conversation_id), str(body.request_id)
    try:
        ctx = memory.load_context(engine, user, cid, rid, body.message)
    except memory.MissingConversation:
        raise HTTPException(404, "会话不存在") from None
    except memory.TurnConflict:
        raise HTTPException(409, "该请求编号已用于其他消息") from None
    return StreamingResponse(stream(engine, user, cid, rid, ctx, body.message),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# 预览按订单商品整行处理，两个确认项要求真正的布尔值。用户身份和可退数量由服务端取得。
class ReturnForm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    order_id: str = Field(min_length=1, max_length=40)
    sku_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=200)
    intact: StrictBool
    complete: StrictBool


# 客户端只提交卡片编号和确认或取消的决定；执行时使用当前会话中保存的摘要。
class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: UUID
    confirm: StrictBool


@router.post("/{conversation_id}/returns/preview")
def prepare_return(request: Request, conversation_id: UUID, body: ReturnForm, user=Depends(authenticate)):
    """仅生成预览，不创建退货。未勾选商品完好或配件齐全时只提供人工核查选项。"""
    engine = request.app.state.engine
    cid, rid = str(conversation_id), str(uuid4())
    question = f"申请退货 {body.order_id} / {body.sku_id}，原因：{body.reason}"
    try:
        ctx = memory.load_context(engine, user, cid, rid, question)
        # 只接受当前会话上一轮列出的订单和 SKU；选择范围先按会话校验，随后再按当前订单状态复核资格。
        choices = ctx.state.pop("return_choices", [])
        if not any(o["order_id"] == body.order_id and o["sku_id"] == body.sku_id for o in choices):
            raise Ineligible("请重新选择可退的本人订单商品。")
        if not (body.intact and body.complete):
            events = handoff(ctx.state, question, ["顾客未确认商品完好或配件齐全，需人工核查"])
        else:
            with engine.connect() as conn:
                details = validate(conn, user, body.model_dump())
            card = preview("return", details)
            ctx.state["confirmation"] = card
            events = [("confirmation", card), ("delta", {"text": "请核对退货摘要，确认后提交审核。"})]
        memory.save_turn(engine, user, cid, rid, ctx, question, events[-1][1]["text"], events)
        return ctx.state["confirmation"]
    except memory.MissingConversation:
        raise HTTPException(404, "会话不存在") from None
    except memory.TurnConflict:
        raise HTTPException(409, "会话已更新，请刷新后重试。") from None
    except Ineligible as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/{conversation_id}/actions")
def submit(request: Request, conversation_id: UUID, body: Decision, user=Depends(authenticate)):
    """只接受预览编号和用户决定，LLM 无权调用这个写入口。"""
    try:
        return decide(request.app.state.engine, user, str(conversation_id),
                      str(body.action_id), body.confirm)
    except memory.MissingConversation:
        raise HTTPException(404, "会话不存在") from None
    except Ineligible as exc:
        raise HTTPException(409, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "该申请已处理，请刷新后查看。") from None
