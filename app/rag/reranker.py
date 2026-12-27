from functools import lru_cache

from app.config import DEVICE, RERANKER_MODEL


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import CrossEncoder

    try:
        return CrossEncoder(RERANKER_MODEL, device=DEVICE, max_length=512)
    except (OSError, ValueError, RuntimeError) as exc:
        raise RuntimeError(f"精排模型加载失败，请检查 {RERANKER_MODEL} 和设备配置") from exc


def rerank(query, texts):
    pairs = [(query, text) for text in texts]
    return _model().predict(pairs, batch_size=4, show_progress_bar=False).reshape(-1).tolist()
