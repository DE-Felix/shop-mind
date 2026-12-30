import asyncio
import unittest
from unittest.mock import patch

from app.api import chat
from app.memory.short_term import Context


class ChatStream(unittest.IsolatedAsyncioTestCase):
    # 生成器先返回部分内容再等待，利用 finally 记录是否关闭，以便分别检查超时和客户端取消。
    async def asyncSetUp(self):
        self.closed = asyncio.Event()

        async def stalled(*args):
            try:
                yield "delta", {"text": "未完成"}
                await asyncio.sleep(1)
                raise RuntimeError("upstream stalled")
            finally:
                self.closed.set()

        self.enterContext(patch.object(chat, "generate", stalled))
        self.stream = chat.stream(None, "a", "c", "r", Context(0, [], {}), "问题")

    async def test_timeout_terminates_partial_stream_with_error(self):
        with patch.object(chat, "GENERATION_TIMEOUT", 0.05, create=True):
            frames = [frame async for frame in self.stream]
        self.assertIn("超时", frames[-2])
        self.assertIn('"status": "error"', frames[-1])
        self.assertTrue(self.closed.is_set())

    async def test_disconnect_propagates_cancellation_to_generation(self):
        await anext(self.stream)
        self.assertIn("未完成", await anext(self.stream))
        pending = asyncio.create_task(anext(self.stream))
        await asyncio.sleep(0)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertTrue(self.closed.is_set())
