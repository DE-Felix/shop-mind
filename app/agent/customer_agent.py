"""单轮查询入口。命令行仅用于本地演示，服务端应从登录会话获取账号。"""

import argparse
import json

from httpx import TransportError
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
from langchain_ollama import ChatOllama
from ollama import ResponseError
from pymilvus.exceptions import MilvusException
from sqlalchemy.exc import SQLAlchemyError

from app import config
from app.agent.prompts import CUSTOMER_PROMPT
from app.agent.tools.knowledge_tools import search_knowledge
from app.agent.tools.readonly import read_tools
from app.database.mysql import create_db


# 每次用已认证账号构建业务工具。模型只填写查询参数，订单工具从闭包取得账号。
def build_agent(engine, *, authenticated_user_id):
    model = ChatOllama(
        base_url=config.OLLAMA_URL, model=config.CHAT_MODEL, reasoning=False,
        temperature=0, num_ctx=config.CHAT_CONTEXT, num_predict=512,
        keep_alive=config.KEEP_ALIVE, client_kwargs={"timeout": 90},
    )
    tools = read_tools(engine, authenticated_user_id=authenticated_user_id)
    return create_agent(
        model, tools=[search_knowledge, *tools], system_prompt=CUSTOMER_PROMPT,
        middleware=[
            ModelCallLimitMiddleware(run_limit=5, exit_behavior="error"),
            ToolCallLimitMiddleware(run_limit=6, exit_behavior="error"),
        ],
    )


# 单轮 CLI 调用在这里把模型结果、引用和异常整理成字典；网页聊天的逐段输出由 streaming.generate 处理。
def ask(agent, question):
    try:
        result = agent.invoke({"messages": [{"role": "user", "content": question}]})
    except (ModelCallLimitExceededError, ToolCallLimitExceededError):
        return {"status": "limit", "answer": "查询次数已达上限，请缩小问题范围。"}
    except (ConnectionError, TimeoutError, SQLAlchemyError, TransportError,
            ResponseError, MilvusException):
        return {"status": "unavailable", "answer": "查询服务暂不可用，请稍后重试。"}
    messages = result["messages"]
    calls = []
    sources = []
    for message in messages:
        if message.type != "tool":
            continue
        calls.append(message.name)
        if message.status == "error":
            return {"status": "tool_error", "answer": "查询未完成，请核对信息后重试。"}
        if message.name == "search_knowledge":
            hits = json.loads(message.content)
            if hits and hits[0]["source"] not in sources:
                sources.append(hits[0]["source"])
    answer = messages[-1].content
    if sources:
        answer += "\n\n检索首位来源：" + "、".join(sources)
    return {"status": "ok", "answer": answer, "tools": calls, "sources": sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--demo", choices=["demo-a", "demo-b", "demo-empty"], default="demo-a")
    args = parser.parse_args()
    engine = create_db()
    try:
        agent = build_agent(engine, authenticated_user_id=args.demo)
        print(ask(agent, args.question))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
