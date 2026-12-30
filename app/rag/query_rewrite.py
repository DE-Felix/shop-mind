"""只在证据不足时补检一次。商品过滤以当前问题中的明确型号为先。"""

import re


# 显式型号优先。出现“第二款”“它”等指代时取会话已选型号，同时提到多个型号则返回 None。
def product_for(question, state):
    models = re.findall(r"air[ -]?(lite|s)\b", question, re.I | re.ASCII)
    if models:
        return "AIR-" + models[0].upper() if len(models) == 1 else None
    if re.search(r"第[一二三四五六七八九十\d]+款|这款|它|该款|这个", question):
        return (state.get("product") or {}).get("product_id")
    return None


# 补检沿用已选型号，并去掉只能靠聊天历史理解的指代词，让第二次检索获得可独立使用的查询文本。
def rewrite(query, product_id):
    model = (product_id or "").replace("-", " ")
    text = re.sub(r"第[一二三四五六七八九十\d]+款|这款|它|该款", "", query)
    return f"{model} {text} {'商品说明' if model else '店铺服务说明'}".strip()


def needs_evidence(question, product_id):
    """库存、订单等实时事实继续让 Agent 查业务库。一般资料问题先取证再生成。"""
    if re.search(r"推荐|对比|区别|比较|库存|有货|元以|元内|多少钱|售价|订单|物流|发货|包裹|快递|退货|售后|退款|开票|发票|地址|没有声音|没声音|第[一二三四五六七八九十\d]+[笔单]", question):
        return False
    return bool((product_id and re.search("续航|降噪|充电|参数|连接|蓝牙|配件", question))
                or re.search("支持|多少|多长|多重|多大|哪种|能否|可以|吗[？?]?$", question))


# 检查首条命中的分数和词项覆盖率。商品问答还要区分仅匹配型号与确实包含所问属性的情况。
def supported(query, hits):
    if not hits or hits[0].get("score", 1) < 0.30:
        return False
    # 去掉型号与问句套语后，检查核心词在原文中的覆盖。高分也可能只匹配了型号。
    text = (hits[0]["title"] + hits[0]["text"]).lower()
    if hits[0].get("source", "").startswith(("faq/", "policies/")):
        return True
    cleaned = re.sub(r"air[ -]?(?:lite|s)|lite|听澜|耳机|第[一二三四五六七八九十\d]+款|这款|它|该款|这个", " ", query.lower())
    cleaned = re.sub(r"请问|支持|能否|可以|是多少|多少|多长|多重|多大|哪种|多久|怎么|如何|是否|什么|[吗呢的能是了]", " ", cleaned)
    # 一个较长的词组至少要有半数相邻字对同时出现，避免只凭“充电”回答其他充电方式。
    terms = re.findall(r"[a-z]{2,}|[\u4e00-\u9fff]{2,}", cleaned)
    for term in terms:
        if term.isascii() and term not in text:
            return False
        pairs = [term[i:i+2] for i in range(len(term)-1)]
        if 2 * sum(pair in text for pair in pairs) < len(pairs):
            return False
    return bool(terms) or hits[0].get("score", 1) >= 0.65
