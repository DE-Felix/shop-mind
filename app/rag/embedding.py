from functools import lru_cache

from app.config import DEVICE, EMBEDDING_MODEL


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer

    try:
        return SentenceTransformer(EMBEDDING_MODEL, device=DEVICE)
    except (OSError, ValueError, RuntimeError) as exc:
        raise RuntimeError(f"BGE-M3 加载失败，请检查 {EMBEDDING_MODEL} 和设备配置") from exc


def encode(texts):
    return _model().encode(texts, normalize_embeddings=True, batch_size=8,
                           show_progress_bar=False).tolist()
