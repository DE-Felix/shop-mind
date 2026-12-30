import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import config, warmup
from app.api.chat import router
from app.database.mysql import create_db, metadata
from app.rag.reranker import backend_name


# 数据库建表在接收请求前完成；模型加载交给后台任务，因此普通业务查询可先使用同一个连接池。
@asynccontextmanager
async def lifespan(app):
    engine = create_db()
    try:
        metadata.create_all(engine)
        app.state.engine = engine
        app.state.models = {}
        task = asyncio.create_task(warmup.serve(app.state.models)) if config.WARMUP else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    finally:
        engine.dispose()


app = FastAPI(title="ShopMind", lifespan=lifespan)
# 浏览器先发不带令牌的 OPTIONS。只放行本地 Vue 的来源，身份仍由各路由校验。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
    max_age=600,
)
app.include_router(router)


# 供启动验收读取预热快照。精排后来回退到 CPU 时，reranker_device 反映当前设备。
@app.get("/health/models")
def model_status(request: Request):
    """最近一次预热结果及当前精排引擎，不主动触发模型加载。"""
    return {"warmup_enabled": config.WARMUP, "warmup": request.app.state.models,
            "reranker_device": backend_name()}
