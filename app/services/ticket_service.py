"""工单和退货共享确认协议，写操作只能由当前会话最后一张有效卡片触发。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.database.mysql import cases, turns
from app.memory import short_term as memory
from app.services.return_service import Ineligible, validate


def preview(kind, details):
    return dict(kind=kind, action_id=str(uuid4()), details=details,
                expires_at=(datetime.now(UTC) + timedelta(minutes=15)).isoformat())


def receipt(row):
    return {"case_id": row.case_id, "kind": row.kind, "status": row.status}


def decide(engine, user, cid, action_id, confirm):
    # 锁会话保证确认、取消和新一轮聊天具有确定的顺序。业务单和聊天记录同事务提交。
    with engine.begin() as conn:
        memory.owned(conn, user, cid, lock=True)
        old = conn.execute(select(cases).where(cases.c.action_id == action_id,
                           cases.c.conversation_id == cid, cases.c.user_id == user)).first()
        if old:
            if confirm:
                return receipt(old)
            raise Ineligible("申请已提交，不能再取消确认。")
        state = conn.scalar(select(turns.c.state).where(turns.c.conversation_id == cid)
                            .order_by(turns.c.answer_id.desc()).limit(1)) or {}
        card = state.pop("confirmation", None)
        if not card or card["action_id"] != action_id:
            raise Ineligible("确认已失效，请重新核对。")
        kind = card["kind"]
        if not confirm:
            result = {"kind": kind, "status": "已取消"}
            answer = "已取消本次确认，没有提交申请。"
        else:
            if datetime.fromisoformat(card["expires_at"]) <= datetime.now(UTC):
                raise Ineligible("确认已过期，请重新发起。")
            data = card["details"]
            key = None
            if kind == "return":
                # 不接受客户端重传的金额、订单或状态，避免在确认时替换商品。
                if validate(conn, user, data, lock=True) != data:
                    raise Ineligible("商品信息已变更，请重新核对。")
                key = f"{data['order_id']}:{data['sku_id']}"
            elif kind != "ticket":
                raise Ineligible("不支持的操作。")
            number = ("R" if key else "T") + uuid4().hex[:16].upper()
            status = "待审核" if key else "待处理"
            result = {"case_id": number, "kind": kind, "status": status}
            conn.execute(cases.insert().values(**result, conversation_id=cid, user_id=user,
                                               action_id=action_id, active_item=key, details=data))
            answer = ("退货申请" if key else "人工工单") + f" {number} 已登记，状态为{status}。"
        memory.append_turn(conn, cid, str(uuid4()), state, "确认提交" if confirm else "取消",
                           answer, [["receipt", result], ["delta", {"text": answer}]])
        return result
