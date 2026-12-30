import unittest
from unittest.mock import Mock

from httpx import ReadTimeout
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.customer_agent import ask
from app.agent.tools.readonly import read_tools


# 替换模型验证 CLI 的可恢复错误与来源拼接。引用应取自工具消息，即使模型正文省略出处也能追溯。
class CustomerAgentTests(unittest.TestCase):
    def test_timeout_has_clear_status(self):
        agent = Mock()
        agent.invoke.side_effect = ReadTimeout("offline")
        self.assertEqual(ask(agent, "查物流")["status"], "unavailable")

    def test_requires_identity(self):
        with self.assertRaises(ValueError):
            read_tools(Mock(), authenticated_user_id=" ")

    def test_grounded_source_even_when_model_omits_it(self):
        agent = Mock()
        evidence = ToolMessage(
            content='[{"source":"products/air-s.md#续航与充电"}]',
            tool_call_id="test", name="search_knowledge",
        )
        agent.invoke.return_value = {"messages": [evidence, AIMessage(content="约6小时。")]}
        result = ask(agent, "续航")
        self.assertEqual(result["sources"], ["products/air-s.md#续航与充电"])
        self.assertIn(result["sources"][0], result["answer"])
