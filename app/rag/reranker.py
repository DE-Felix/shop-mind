import logging
import math
from threading import Lock

from app import config

logger = logging.getLogger(__name__)


class Ranker:
    def __init__(self):
        self.lock = Lock()
        self.device = None
        self.predict = None

    def _load(self, device):
        if device == "directml":
            from app.rag.directml import DirectML
            return DirectML()
        from sentence_transformers import CrossEncoder
        model = CrossEncoder(config.RERANKER_MODEL, device=device, max_length=512)

        def score(query, texts):
            pairs = [(query, text) for text in texts]
            return model.predict(pairs, batch_size=4, show_progress_bar=False).reshape(-1).tolist()
        return score

    def __call__(self, query, texts):
        if not texts:
            return []
        # 预热和业务查询共享一个实例，DirectML 同一会话不允许并发 Run。
        with self.lock:
            while True:
                device = self.device or config.RERANKER_DEVICE
                try:
                    if self.predict is None:
                        self.predict = self._load(device)
                    scores = self.predict(query, texts)
                    if len(scores) != len(texts) or not all(math.isfinite(s) for s in scores):
                        raise ValueError("精排输出无效")
                    self.device = device
                    return scores
                except Exception as exc:
                    if device == "cpu":
                        raise
                    logger.warning("精排 %s 不可用 (%s)，改用 CPU", device, type(exc).__name__)
                    self.predict = None
                    self.device = "cpu"


rerank = Ranker()


def backend_name():
    return rerank.device
