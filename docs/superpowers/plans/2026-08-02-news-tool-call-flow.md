# 新闻工具调用消息流 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让新闻分析师保留首次工具调用消息、经 `tools_news` 获取结果后再生成并保存新闻报告。

**Architecture:** 常规非 Google 模型路径改为两阶段状态机：首次带 `tool_calls` 的模型消息原样返回，由图路由到工具节点；消息历史出现 `ToolMessage` 后，以不绑定工具的模型生成最终分析。预获取模型路径保持不变。

**Tech Stack:** Python 3.10+, LangChain Core messages/prompts, LangGraph, pytest。

## Global Constraints

- 仅修改常规新闻 agent 工具调用流；DashScope、DeepSeek、Zhipu 预获取路径不变。
- 工具调用前的 `AIMessage.content` 不得写入 `news_report`。
- 仅修改后端；部署时只重建并重启 backend。

---

### Task 1: 保护首次工具调用

**Files:**
- Create: `tests/test_news_tool_call_flow.py`
- Modify: `tradingagents/agents/analysts/news_analyst.py:298-410`

**Interfaces:** 消费 `create_news_analyst(llm, toolkit)` 的带 `tool_calls` 返回值；产出原始工具调用消息、且不含 `news_report`。

- [ ] **Step 1: 写失败测试**

```python
def test_first_news_tool_call_is_preserved_without_report():
    output = node(state_without_tool_result)
    assert output["messages"][0].tool_calls[0]["name"] == "get_stock_news_unified"
    assert "news_report" not in output
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_news_tool_call_flow.py::test_first_news_tool_call_is_preserved_without_report -q`

Expected: FAIL，因为当前节点写入了 `news_report`。

- [ ] **Step 3: 实现最小分支**

```python
if current_tool_calls and not has_tool_result:
    return {"messages": [result]}
```

- [ ] **Step 4: 重跑该测试确认通过**

Run: `python -m pytest tests/test_news_tool_call_flow.py::test_first_news_tool_call_is_preserved_without_report -q`

### Task 2: 生成工具结果后的报告

**Files:**
- Modify: `tests/test_news_tool_call_flow.py`
- Modify: `tradingagents/agents/analysts/news_analyst.py:298-410`

**Interfaces:** 消费以 `ToolMessage` 结尾的状态；产出最终 `news_report` 和无 `tool_calls` 的最终消息。

- [ ] **Step 1: 写失败测试**

```python
def test_news_tool_result_generates_final_report():
    output = node(state_ending_with_tool_message)
    assert output["news_report"] == "基于真实新闻数据的分析报告"
    assert output["messages"][0].tool_calls == []
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_news_tool_call_flow.py::test_news_tool_result_generates_final_report -q`

- [ ] **Step 3: 以不绑定工具的模型生成报告**

```python
report_result = (analysis_prompt | llm).invoke({"messages": state["messages"]})
```

此分支检测 `ToolMessage`，调用不绑定工具的模型，并在唯一的最终收尾点写入 `news_report`。

- [ ] **Step 4: 运行全部新测试**

Run: `python -m pytest tests/test_news_tool_call_flow.py -q`

### Task 3: 验证、提交和部署

**Files:**
- Modify: `tradingagents/agents/analysts/news_analyst.py`
- Create: `tests/test_news_tool_call_flow.py`

- [ ] **Step 1: 运行新闻流与条件路由测试**

Run: `python -m pytest tests/test_news_tool_call_flow.py tests/test_analyst_loop_fix.py -q`

- [ ] **Step 2: 检查变更并提交**

Run: `git diff --check`，随后提交代码、测试和本计划，提交说明为 `fix: preserve news tool call flow`。

- [ ] **Step 3: 检查现有 compose 服务，只构建并重启 backend**

Run: `docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml ps`，确认后按 `docs/LOCAL_DEVELOPMENT.md` 执行 backend 的 build 与 `up -d --force-recreate backend`。

- [ ] **Step 4: 验证运行状态和页面**

Run: 同一 compose 命令的 `ps` 与 `Invoke-WebRequest http://localhost:8080 -UseBasicParsing`；预期 backend 正常、HTTP 成功。
