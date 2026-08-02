# 新闻工具调用消息流设计

## 目标

修复新闻分析师将工具调用前的说明文本误写为新闻报告的问题，确保模型请求新闻工具后，工作流执行 `tools_news`，并在工具结果返回后生成最终新闻分析。

## 数据流

1. 新闻分析师首次调用模型。
2. 若模型返回 `tool_calls`，新闻分析师原样返回该 `AIMessage`，不写入 `news_report`，也不清除 `tool_calls`。
3. `should_continue_news` 检测到尚无报告且存在 `tool_calls`，路由到 `tools_news`。
4. 工具节点执行 `get_stock_news_unified`，把结果追加为 `ToolMessage`。
5. 新闻分析师再次运行时，检测到最后一条消息为新闻工具结果，调用不绑定工具的模型生成分析报告。
6. 仅在最终报告生成后，写入 `news_report`，并返回不含 `tool_calls` 的普通 `AIMessage`，让图正常收尾。

## 边界与失败处理

- 工具调用前的自然语言内容绝不能作为报告保存。
- 若工具结果为空或调用失败，仍由最终分析阶段返回明确的基于工具结果的说明，而不是回退为工具调用前的文本。
- 已有的 DashScope、DeepSeek、Zhipu 预获取路径保持不变；本次修复针对常规 LangGraph 工具调用路径。

## 验证

- 新增回归测试：模型首次返回带 `tool_calls` 的消息时，节点输出必须保留该 `tool_calls`，且 `news_report` 为空。
- 运行该回归测试和现有新闻工具/条件路由测试。
- 仅后端代码受影响；按本仓库本地开发文档重建并重启 backend，检查服务状态及 `http://localhost:8080`。
