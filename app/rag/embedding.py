from functools import lru_cache
from threading import Lock

from app.config import DEVICE, EMBEDDING_MODEL

_lock = Lock()


# 编码模型在进程内复用。预热和在线请求都经由 encode 的锁进入模型，避免同时首次加载或推理。
@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer

    try:
        return SentenceTransformer(EMBEDDING_MODEL, device=DEVICE)
    except (OSError, ValueError, RuntimeError) as exc:
        raise RuntimeError(f"BGE-M3 加载失败，请检查 {EMBEDDING_MODEL} 和设备配置") from exc


def encode(texts):
    with _lock:
        return _model().encode(texts, normalize_embeddings=True, batch_size=8,
                               show_progress_bar=False).tolist()
