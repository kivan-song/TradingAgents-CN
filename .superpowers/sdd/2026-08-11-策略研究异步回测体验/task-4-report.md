# Task 4 完成报告：拆分策略研究列表和详情

## 变更文件

- `frontend/src/router/index.ts`：将 `/quant-research` 指向研究运行列表，并新增 `/quant-research/runs/:runId` 详情路由（`QuantResearchRunDetail`）。
- `frontend/src/views/QuantResearch/ResearchRunList.vue`：提供策略概览、数据就绪状态、创建研究运行表单和研究运行列表；创建成功后跳转对应详情页。
- `frontend/src/views/QuantResearch/ResearchRunDetail.vue`：提供指定运行的进度、恢复/取消、候选股快照预览和异步回测任务创建反馈；加载失败时提供中文说明和返回列表入口。
- `frontend/src/views/QuantResearch/index.vue`：删除已被拆分替代的单页实现，消除其将异步回测创建响应当作同步完整回测结果渲染的错误。
- `frontend/src/utils/quantResearchRoutes.ts`：新增详情路由构造器。
- `frontend/src/utils/__tests__/quantResearchRoutes.test.ts`：覆盖正常研究运行 ID 和空 ID 的处理。

## 验证结果

- `npm test -- src/utils/__tests__/quantResearchRoutes.test.ts`：通过，2 个测试全部通过。
- `npm run type-check`：通过。
- `git diff --check`：通过，无空白错误。

## 已知限制

- 本任务仅在详情页显示“回测任务已创建”的占位反馈；回测任务列表、进度轮询、结果抽屉和净值图由 Task 5 实现。
