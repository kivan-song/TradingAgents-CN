# 任务 3 实现报告：结果模型和前端展示缺口诊断

## 修改文件

- `frontend/src/api/quantResearch.ts`
  - 新增共享 `DataGapDiagnostic` 类型。
  - 研究详情响应兼容 `data_unavailable` 状态和不可用信号日字段。
  - 回测详情响应增加数据缺口、有效信号日、覆盖率和预热期字段。
- `frontend/src/utils/dataGapDisplay.ts`
  - 新增 `formatDataGapSummary`，对缺字段、空数组和非法分母安全降级。
- `frontend/src/utils/__tests__/dataGapDisplay.test.ts`
  - 覆盖 brief 指定案例、最早有效日期排序，以及零值、缺失和 `NaN` 分母。
- `frontend/src/views/QuantResearch/ResearchRunDetail.vue`
  - 研究进度卡片在存在不可用信号日时显示警告、数量和日期列表，并映射“数据不可用”状态。
- `frontend/src/views/QuantResearch/components/BacktestResultDrawer.vue`
  - 新增“信号数据覆盖”区域，显示缺口数、覆盖率、首个有效信号日、预热天数和有效信号区间；有缺口时显示日期/原因警告。

## 设计决策

- 覆盖率严格按 `effective_signal_dates.length / signal_date_count` 计算；分母缺失、非有限或不大于零时显示 `-`。
- 首个有效信号日和有效信号区间均按字符串字典序排序，避免依赖本地时区日期解析。
- 历史响应字段可能不存在或类型异常：展示层使用数组守卫，数值由已有安全格式化函数处理，避免阻塞抽屉加载。
- `data_unavailable` 仅收敛到研究详情响应和当前详情页，避免扩大既有列表页的类型影响。

## 测试与验证

### RED 阶段

```powershell
docker compose -p tradingagents-feature --env-file 'D:\songqiwang\trading\TradingAgents-CN\.env' -f docker-compose.hub.nginx.yml -f 'D:\songqiwang\trading\TradingAgents-CN-fork\docker-compose.local.yml' run --rm --no-deps -v "${taskRoot}:/app" frontend sh -lc "cd /app/frontend && yarn vitest run src/utils/__tests__/dataGapDisplay.test.ts"
```

实际输出摘要：Docker 容器创建成功，但在执行测试前失败，错误为 `sh: yarn: not found`。随后使用本地 Vitest 验证 RED，测试套件因 `../dataGapDisplay` 不存在而失败，符合新增功能尚未实现的预期。

### GREEN 阶段

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/dataGapDisplay.test.ts
```

实际输出摘要：1 个测试文件通过，3 个测试通过，退出码为 0。

### 构建状态

曾执行本地 `vue-tsc --noEmit`，发现任务范围外的既有 `frontend/src/stores/auth.ts` 存在 9 处 `ElMessage` 未声明错误；初次检查还显示列表页未兼容新增状态，已将该状态兼容范围收敛到本任务详情页。根据用户指示，未等待本地 Vite 构建完成，也未启动 Docker frontend build；后续由统一重建验证。

已执行 `git diff --check`，退出码为 0。

## 审查修复轮次

### 修改内容

- 将 `data_unavailable` 纳入共享 `ResearchRunStatus` 联合类型；研究详情和研究列表均显示“数据不可用”警告标签。
- 回测抽屉的缺口原因改为中文展示：`no_eligible_candidates` 映射为“无可用候选”，`snapshot_missing` 映射为“缺少因子快照”，其余值统一显示“数据不可用”。
- `formatDataGapSummary` 现在会去除日期两端空白并过滤空字符串、空白字符串和非字符串值，覆盖率仅以留下的有效日期计算。
- 测试补充空白/异常日期、`Infinity` 和负数分母的安全降级断言。

### 本轮验证

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/dataGapDisplay.test.ts
```

实际输出摘要：1 个测试文件通过，4 个测试通过，退出码为 0。

```powershell
docker compose -p tradingagents-feature --env-file 'D:\songqiwang\trading\TradingAgents-CN\.env' -f docker-compose.hub.nginx.yml -f 'D:\songqiwang\trading\TradingAgents-CN-fork\docker-compose.local.yml' run --rm --no-deps -v "${taskRoot}:/app" frontend sh -lc "cd /app/frontend && yarn vitest run src/utils/__tests__/dataGapDisplay.test.ts"
```

实际输出摘要：Docker 容器创建成功，但仍在测试启动前失败，错误为 `sh: yarn: not found`；另有缺少 `BAIDU_API_KEY`、`BAIDU_SECRET_KEY` 和 compose `version` 已废弃的环境警告。本轮未修改容器镜像或后端配置。

## 最终审查修复轮次

### 修改内容

- 将受阻风险退出原因格式化函数提取到 `dataGapDisplay.ts`，供回测结果抽屉复用。
- 已知 `missing_or_invalid_raw_open` 继续显示“缺失或无效的原始开盘价”；未知机器码统一显示“风险退出原因未知”，不再透传英文机器码。
- 新增未知风险退出原因的回归测试。

### 最终验证

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/dataGapDisplay.test.ts
frontend\node_modules\.bin\vue-tsc.cmd --noEmit
```

实际输出摘要：Vitest 1 个测试文件、5 个测试全部通过；`vue-tsc --noEmit` 退出码为 0。
