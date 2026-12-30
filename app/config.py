"""从项目根目录读取本地设置，已设置的环境变量优先。"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)

MILVUS_URI = os.getenv("MILVUS_URI", "http://localhost:19530")
MILVUS_TOKEN = os.getenv("MILVUS_TOKEN", "")
CATALOG = os.getenv("SHOP_CATALOG", "shop_catalog")
DEVICE = os.getenv("BGE_DEVICE") or "cpu"
RERANKER_DEVICE = os.getenv("BGE_RERANKER_DEVICE") or DEVICE
DML_DEVICE_ID = os.getenv("BGE_DML_DEVICE_ID", "0")
DML_DIR = ROOT / "models" / "shopmind-dml"
WARMUP = os.getenv("SHOP_WARMUP", "1").lower() not in ("0", "off", "false")
KEEP_ALIVE = os.getenv("SHOP_KEEP_ALIVE", "30m")
REFRESH_SECONDS = int(os.getenv("SHOP_CHAT_REFRESH_SECONDS", "0"))
CHAT_CONTEXT = 4096
DB_HOST = os.getenv("SHOP_DB_HOST", "127.0.0.1")
DB_PORT = os.getenv("SHOP_DB_PORT", "13306")
DB_NAME = os.getenv("SHOP_DB_NAME", "shopmind_dev")
DB_USER = os.getenv("SHOP_DB_USER", "shopmind")
DB_PASSWORD = os.getenv("SHOP_DB_PASSWORD")
CHAT_MODEL = os.getenv("SHOP_CHAT_MODEL", "qwen3.5:4b")
OLLAMA_URL = os.getenv("SHOP_OLLAMA_URL", "http://127.0.0.1:11434")
CHAT_TOKENS = {f"demo-{suffix.lower()}": os.getenv(f"SHOP_TOKEN_{suffix}")
               for suffix in ("A", "B", "EMPTY")}


# 显式配置优先。缺省时先找项目 models 下的目录，仅在缺少该目录时返回模型仓库标识。
def model_path(variable, name):
    configured = os.getenv(variable)
    path = ROOT / (configured or f"models/{name}")
    if configured or path.exists():
        return str(path)
    return f"BAAI/{name}"


EMBEDDING_MODEL = model_path("BGE_MODEL_PATH", "bge-m3")
RERANKER_MODEL = model_path("BGE_RERANKER_PATH", "bge-reranker-v2-m3")
