"""在后台完成首次模型加载和一次短推理，不阻塞订单等直接查询。"""

import asyncio
import logging
from time import perf_counter

import httpx

from app import config
from app.rag import reranker
from app.rag.embedding import encode
from app.rag.reranker import rerank

logger = logging.getLogger(__name__)


def preload_chat():
    # 沿用正式聊天的上下文长度，用固定问候生成一个 token，让 Ollama 完成加载并进入驻留期。
    with httpx.Client(base_url=config.OLLAMA_URL, timeout=90, trust_env=False) as client:
        response = client.post("/api/chat", json={
            "model": config.CHAT_MODEL, "keep_alive": config.KEEP_ALIVE,
            "stream": False, "think": False,
            "messages": [{"role": "user", "content": "你好"}],
            "options": {"num_ctx": config.CHAT_CONTEXT, "num_predict": 1, "temperature": 0},
        })
        response.raise_for_status()
        if not response.json().get("done"):
            raise RuntimeError("Ollama 未完成预热")


# 每个模型单独记录 loading、ready 或 failed，以及耗时毫秒数。单项失败由该任务记录，其他模型仍可完成预热。
async def load(state, name, function, *args):
    start = perf_counter()
    state[name] = {"status": "loading"}
    try:
        await asyncio.to_thread(function, *args)
        result = {"status": "ready"}
        if name == "reranker":
            result["device"] = reranker.backend_name()
    except Exception as exc:
        logger.warning("%s 预热失败 (%s)，下次调用会重试", name, type(exc).__name__)
        result = {"status": "failed"}
    state[name] = {**result, "ms": round((perf_counter() - start) * 1000)}
    logger.info("模型预热 %s %s", name, state[name])


async def refresh_chat(state):
    await load(state, "chat", preload_chat)


async def run(state):
    await asyncio.gather(
        refresh_chat(state),
        load(state, "embedding", encode, ["耳机续航"]),
        load(state, "reranker", rerank, "耳机续航", ["耳机单次播放时长", "蓝牙配对"]),
    )


async def maintain_chat(state):
    # BGE 实例由当前 Python 进程持有；需要定时续期的是 Ollama 管理的聊天模型。
    while config.REFRESH_SECONDS > 0:
        await asyncio.sleep(config.REFRESH_SECONDS)
        await refresh_chat(state)


async def serve(state):
    await run(state)
    await maintain_chat(state)
