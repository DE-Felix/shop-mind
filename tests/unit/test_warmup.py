import asyncio
import unittest
from unittest.mock import patch

from app import config, main
from app.rag import reranker


# 用可控的异步事件模拟慢模型，分别验证启动可继续、单模型失败互相隔离，以及聊天续期的范围。
class WarmupTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_keeps_chat_loaded_without_repeating_bge(self):
        from app import warmup
        state = {}
        refreshed = asyncio.Event()
        async def record(state):
            state["chat"] = {"status": "ready"}
            refreshed.set()
        with patch.object(warmup, "refresh_chat", record), patch.object(config, "REFRESH_SECONDS", 0.01):
            task = asyncio.create_task(warmup.maintain_chat(state))
            try:
                await asyncio.wait_for(refreshed.wait(), 1)
                self.assertEqual(list(state), ["chat"])
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_ollama_failure_does_not_disable_local_ranking(self):
        from app import warmup
        state = {}
        with patch.object(warmup, "preload_chat", side_effect=ConnectionError("private")), \
                patch.object(warmup, "encode", return_value=[[1]]), \
                patch.object(warmup, "rerank", return_value=[0.9]), \
                patch.object(reranker, "backend_name", return_value="directml"), \
                self.assertLogs("app.warmup", level="WARNING"):
            await warmup.run(state)
        self.assertEqual(state["chat"]["status"], "failed")
        self.assertNotIn("private", str(state))
        self.assertEqual(state["embedding"]["status"], "ready")
        self.assertEqual(state["reranker"]["device"], "directml")

    async def test_background_start_does_not_wait_for_model(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def load(state):
            started.set()
            await release.wait()
        with patch.object(config, "WARMUP", True), patch.object(main, "create_db"), \
                patch.object(main, "metadata"), patch("app.warmup.run", load):
            async with asyncio.timeout(2):
                async with main.lifespan(main.app):
                    await started.wait()
                    release.set()


# 模拟显卡返回非有限分数，验证同批会用 CPU 重试，后续批次继续使用已经加载的 CPU 实例。
class RerankTests(unittest.TestCase):
    def test_gpu_failure_retries_on_cpu_and_stops_reloading(self):
        from app.rag.reranker import Ranker
        ranker = Ranker()
        with patch.object(ranker, "_load", side_effect=[lambda q,t: [float("nan")],
                                                       lambda q,t: [0.8]]), \
                patch.object(config, "RERANKER_DEVICE", "directml"), \
                self.assertLogs("app.rag.reranker", level="WARNING"):
            self.assertEqual(ranker("续航", ["8小时"]), [0.8])
            self.assertEqual(ranker("续航", ["8小时"]), [0.8])
            self.assertEqual(ranker.device, "cpu")
