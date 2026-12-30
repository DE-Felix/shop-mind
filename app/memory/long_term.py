"""只保存主动指定的有限偏好。原始对话、订单和模型输出不写入偏好表。"""

import re

from sqlalchemy import select

from app.database.mysql import preferences, users


def load(conn, user):
    return conn.scalar(select(preferences.c.data).where(preferences.c.user_id == user)) or {}


def commit(conn, user, changes):
    # 同一用户不同会话的修改串行合并，空字典代表清除。
    conn.scalar(select(users.c.user_id).where(users.c.user_id == user).with_for_update())
    current = conn.scalar(select(preferences.c.data).where(
        preferences.c.user_id == user).with_for_update())
    if not changes:
        conn.execute(preferences.delete().where(preferences.c.user_id == user))
    elif current is None:
        conn.execute(preferences.insert().values(user_id=user, data=changes))
    else:
        conn.execute(preferences.update().where(preferences.c.user_id == user)
                     .values(data={**current, **changes}))


def describe(data):
    parts = []
    if "budget" in data:
        parts.append(f"预算 {data['budget']} 元")
    parts.extend(data[key] for key in ("color", "usage", "feature") if key in data)
    return "、".join(parts)


# 只把可识别的预算、颜色、场景和功能转成结构化字段。同类词匹配到多项时略过该字段，避免擅自选定。
def extract(text):
    result = {}
    budget = re.search(r"(?:预算(?:是|为|在|上限)?\s*|^)([1-9]\d{0,4})(?![\d.])", text)
    if budget:
        result["budget"] = int(budget[1])
    for key, pattern in (("color", "黑色|白色"), ("usage", "通勤|运动|办公|游戏|旅行"),
                         ("feature", "主动降噪|长续航|通话降噪")):
        found = set(re.findall(pattern, text))
        if len(found) == 1:
            result[key] = found.pop()
    return result


# 查看偏好即时读库。更新或清除先放到 ctx.preference_change，待本轮提交成功后再持久化。
def command(engine, user, ctx, question):
    q = question.strip(" 。！？?")
    if re.fullmatch(r"(?:查看|显示|查询)(?:我的)?(?:偏好|长期记忆)|你记住了什么", q):
        with engine.connect() as conn:
            saved = describe(load(conn, user))
        return f"已保存的偏好：{saved}。" if saved else "还没有保存偏好。可以说“记住我的预算是…元”。"
    if re.fullmatch(r"(?:清除|清空|删除|忘记)(?:我的|全部)?(?:偏好|长期记忆)", q):
        ctx.preference_change = {}
        return "已清除长期偏好。历史聊天记录会保留。"
    if not re.match(r"^(?:请|请帮我|帮我)?(?:记住|保存我的偏好|更新我的偏好)", q):
        return None
    if re.search(r"不|别|取消", q):
        return "没有修改偏好。可用“清除我的偏好”删除已保存的偏好。"
    changes = extract(q)
    if not changes:
        return "没有保存。可以指定预算、颜色、使用场景或功能，例如“记住我喜欢白色，预算300元”。"
    ctx.preference_change = changes
    return f"已记住：{describe(changes)}。新会话推荐时也会参考，可说“查看我的偏好”或“清除我的偏好”。"
