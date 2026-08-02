"""Regression tests for the news analyst's LangGraph tool-call flow."""

from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import Runnable

from tradingagents.agents.analysts import news_analyst
from tradingagents.llm_clients.openai_client import parse_dsml_tool_calls


class BoundLLM(Runnable):
    def __init__(self, response):
        self.response = response

    def invoke(self, input, config=None, **kwargs):
        return self.response


class ScriptedLLM(Runnable):
    """Minimal LangChain-compatible LLM double with deterministic responses."""

    def __init__(self, bound_response, direct_response):
        self.bound_response = bound_response
        self.direct_response = direct_response

    def bind_tools(self, tools):
        return BoundLLM(self.bound_response)

    def invoke(self, input, config=None, **kwargs):
        return self.direct_response


class DummyNewsTool:
    name = "get_stock_news_unified"

    def __call__(self, **kwargs):
        return "真实新闻数据。" * 30


def _state(messages):
    return {
        "messages": messages,
        "company_of_interest": "AAPL",
        "trade_date": "2026-08-02",
    }


@patch.object(news_analyst, "create_unified_news_tool", lambda toolkit: DummyNewsTool())
def test_first_news_tool_call_is_preserved_without_report():
    """A tool request must reach tools_news instead of becoming a report."""
    tool_request = AIMessage(
        content="我将首先调用统一新闻获取工具。",
        tool_calls=[{
            "name": "get_stock_news_unified",
            "args": {"stock_code": "AAPL", "max_news": 10},
            "id": "news-call",
        }],
    )

    llm = ScriptedLLM(tool_request, AIMessage(content="不应直接生成报告"))
    output = news_analyst.create_news_analyst(llm, object())(_state([]))

    assert output["messages"] == [tool_request]
    assert "news_report" not in output


@patch.object(news_analyst, "create_unified_news_tool", lambda toolkit: DummyNewsTool())
def test_news_tool_result_generates_final_report_without_another_tool_call():
    """A ToolMessage must be turned into the final report with an unbound model call."""
    final_result = AIMessage(content="基于真实新闻数据的分析报告")
    tool_request = AIMessage(
        content="我将首先调用统一新闻获取工具。",
        tool_calls=[{
            "name": "get_stock_news_unified",
            "args": {"stock_code": "AAPL", "max_news": 10},
            "id": "second-news-call",
        }],
    )
    llm = ScriptedLLM(tool_request, final_result)

    output = news_analyst.create_news_analyst(llm, object())(
        _state([tool_request, ToolMessage(content="真实新闻数据", tool_call_id="second-news-call")])
    )

    assert output["news_report"] == "基于真实新闻数据的分析报告"
    assert output["messages"][0].tool_calls == []


@patch.object(news_analyst, "create_unified_news_tool", lambda toolkit: DummyNewsTool())
def test_unrelated_tool_result_does_not_bypass_news_tool_call():
    """Only a result for get_stock_news_unified may trigger final reporting."""
    tool_request = AIMessage(
        content="我将首先调用统一新闻获取工具。",
        tool_calls=[{
            "name": "get_stock_news_unified",
            "args": {"stock_code": "AAPL", "max_news": 10},
            "id": "news-call",
        }],
    )
    llm = ScriptedLLM(tool_request, AIMessage(content="不应使用无关工具结果生成报告"))

    output = news_analyst.create_news_analyst(llm, object())(
        _state([ToolMessage(content="无关工具结果", tool_call_id="other-call")])
    )

    assert output["messages"] == [tool_request]
    assert "news_report" not in output


def test_dsml_tool_call_is_normalized_to_news_tool_schema():
    """Provider DSML must become a LangChain-compatible news tool call."""
    calls = parse_dsml_tool_calls(
        """<｜｜DSML｜｜tool_calls>
<｜｜DSML｜｜invoke name="get_stock_news_unified">
<｜｜DSML｜｜parameter name="ticker" string="true">603228</｜｜DSML｜｜parameter>
<｜｜DSML｜｜parameter name="curr_date" string="true">2025-03-03</｜｜DSML｜｜parameter>
<｜｜DSML｜｜parameter name="max_news" string="false">100</｜｜DSML｜｜parameter>
</｜｜DSML｜｜invoke>
</｜｜DSML｜｜tool_calls>"""
    )

    assert calls == [{
        "name": "get_stock_news_unified",
        "args": {"stock_code": "603228", "max_news": 100},
        "id": "dsml-get_stock_news_unified-1",
    }]


@patch.object(news_analyst, "create_unified_news_tool", lambda toolkit: DummyNewsTool())
def test_dsml_fallback_never_uses_tool_call_instructions_as_report_prompt():
    """Fallback reporting must not ask an unbound model to call a tool again."""
    dsml = """<｜｜DSML｜｜tool_calls>
<｜｜DSML｜｜invoke name="get_stock_news_unified">
<｜｜DSML｜｜parameter name="ticker" string="true">603228</｜｜DSML｜｜parameter>
</｜｜DSML｜｜invoke>
</｜｜DSML｜｜tool_calls>"""

    class DsmFallbackLLM(Runnable):
        def bind_tools(self, tools):
            return BoundLLM(AIMessage(content=dsml))

        def invoke(self, input, config=None, **kwargs):
            if "get_stock_news_unified" in str(input):
                return AIMessage(content=dsml)
            return AIMessage(content="基于已获取新闻的最终分析报告")

    output = news_analyst.create_news_analyst(DsmFallbackLLM(), object())(_state([]))

    assert output["news_report"] == "基于已获取新闻的最终分析报告"
