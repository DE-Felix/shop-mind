"""完整轮次事务提交，旧会话从现有 messages 表恢复。"""

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import select

from app.database.mysql import conversations, messages, turns
from app.memory import long_term
from app.memory.session_state import summarize


class MissingConversation(Exception):
    pass


class TurnConflict(Exception):
    pass


@dataclass
class Context:
    # 读取时最新的消息 ID，空会话为 0。提交时用它识别生成期间插入的其他轮次。
    revision: int
    history: list
    state: dict
    replay: list | None = None
    # None 表示本轮没有偏好操作，空字典表示用户明确要求清除偏好。
    preference_change: dict | None = None


def create_conversation(engine, user):
    cid = str(uuid4())
    with engine.begin() as conn:
        conn.execute(conversations.insert().values(conversation_id=cid, user_id=user))
    return cid


def owned(conn, user, cid, *, lock=False):
    stmt = select(conversations.c.conversation_id).where(
        conversations.c.conversation_id == cid, conversations.c.user_id == user
    )
    if not conn.scalar(stmt.with_for_update() if lock else stmt):
        raise MissingConversation


# 分页游标是上一页最后一条消息的 ID。左连接使用户消息也能出现在历史中，助手消息可额外携带卡片事件。
def history(engine, user, cid, after, limit):
    with engine.connect() as conn:
        owned(conn, user, cid)
        stmt = (select(messages, turns.c.events, turns.c.request_id)
                .select_from(messages.outerjoin(turns, messages.c.message_id == turns.c.answer_id))
                .where(messages.c.conversation_id == cid, messages.c.message_id > after)
                .order_by(messages.c.message_id).limit(limit))
        return [dict(row) for row in conn.execute(stmt).mappings()]


def load_context(engine, user, cid, rid, question):
    with engine.connect() as conn:
        owned(conn, user, cid)
        prior = conn.execute(
            select(turns.c.events, messages.c.content)
            .join(messages, turns.c.question_id == messages.c.message_id)
            .where(turns.c.conversation_id == cid, turns.c.request_id == rid)
        ).first()
        if prior:
            # 同一请求号只回放同一个问题，避免把另一条消息误当作断流重试。
            if prior.content != question:
                raise TurnConflict
            return Context(0, [], {}, prior.events)
        recent = conn.execute(
            select(messages.c.message_id, messages.c.role, messages.c.content)
            .where(messages.c.conversation_id == cid)
            .order_by(messages.c.message_id.desc()).limit(10)
        ).all()
        state = conn.scalar(select(turns.c.state).where(turns.c.conversation_id == cid)
                            .order_by(turns.c.answer_id.desc()).limit(1))
        # 查询按倒序取得最近十条消息，交给模型前恢复对话顺序并限制单条长度。版本号仍取查询结果中最新一条的 ID。
        window = [{"role": row.role, "content": row.content[:400]} for row in reversed(recent)]
        return Context(recent[0].message_id if recent else 0, window, state or {})


def save_turn(engine, user, cid, rid, context, question, answer, events):
    # 在模型生成期间释放连接，只在提交时锁会话并核对版本。
    with engine.begin() as conn:
        owned(conn, user, cid, lock=True)
        current = conn.scalar(select(messages.c.message_id)
                              .where(messages.c.conversation_id == cid)
                              .order_by(messages.c.message_id.desc()).limit(1))
        if (current or 0) != context.revision:
            raise TurnConflict

        # 偏好变更与问答使用同一个事务。版本冲突或保存回答失败时，本轮的“记住”或“清除”也不会单独生效。
        if context.preference_change is not None:
            long_term.commit(conn, user, context.preference_change)
        append_turn(conn, cid, rid, context.state, question, answer, events)


def append_turn(conn, cid, rid, state, question, answer, events):
    """由已持有会话锁的调用方控制事务，避免先保存回复再写业务单。"""
    def append(role, content):
        result = conn.execute(messages.insert().values(
            conversation_id=cid, role=role, content=content
        ))
        return result.inserted_primary_key[0]

    summarize(state, events)
    conn.execute(turns.insert().values(
        conversation_id=cid, request_id=rid, question_id=append("user", question),
        answer_id=append("assistant", answer), state=state, events=events,
    ))
