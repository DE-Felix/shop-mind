from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router
from app.database.mysql import create_db, metadata


@asynccontextmanager
async def lifespan(app):
    engine = create_db()
    try:
        metadata.create_all(engine)
        app.state.engine = engine
        yield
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
