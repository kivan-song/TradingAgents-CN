# 回测交易明细实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task with verification checkpoints.

**目标：** 在回测结果抽屉中启用交易明细查看，复用现有 `fills` 数据并兼容动态字段。

**架构：** 新增 `backtestTradeDetails` 工具负责字段排序与单元格格式化；新增 `BacktestTradeDetails.vue` 负责表格与空状态；`BacktestResultDrawer.vue` 只负责打开明细弹窗并传入当前回测的 `fills`。不新增后端接口或数据请求。

**技术栈：** Vue 3、TypeScript、Element Plus、Vitest、Vite。

## 全局约束

- 所有用户可见文本使用中文。
- 不修改 `BacktestRunDetail.fills` 后端契约。
- 生产代码必须先有失败测试，再实现最小行为。
- 不引入新的运行时依赖。

---

### 任务 1：交易明细数据展示工具

**文件：**
- 新建：`frontend/src/utils/backtestTradeDetails.ts`
- 新建测试：`frontend/src/utils/__tests__/backtestTradeDetails.test.ts`

**接口：**
- `getBacktestTradeColumns(fills: Array<Record<string, unknown>>): string[]`
- `formatBacktestTradeValue(value: unknown, key: string): string`

- [ ] **步骤 1：编写失败测试**

覆盖以下行为：常见字段优先、动态字段保留、空值显示 `-`、日期可读化、数值按中文格式化。

```ts
it('按交易语义优先排列字段并保留动态字段', () => {
  expect(getBacktestTradeColumns([
    { fee: 1, symbol: '000001.SZ', trade_date: '2024-01-02', side: 'buy', quantity: 100 }
  ])).toEqual(['trade_date', 'symbol', 'side', 'quantity', 'price', 'amount', 'fee'])
})

it('格式化交易明细中的空值、日期和数字', () => {
  expect(formatBacktestTradeValue(null, 'price')).toBe('-')
  expect(formatBacktestTradeValue('2024-01-02', 'trade_date')).toContain('2024')
  expect(formatBacktestTradeValue(1234.5678, 'price')).toBe('1,234.5678')
})
```

- [ ] **步骤 2：运行测试确认失败**

运行：`npm test -- --run src/utils/__tests__/backtestTradeDetails.test.ts`

预期：失败，原因是工具文件或导出函数尚不存在。

- [ ] **步骤 3：实现最小工具**

定义固定优先顺序 `trade_date/date`, `symbol/code`, `side/action/direction`, `quantity/qty`, `price`, `amount/value`, `fee/cost` 的实际键匹配规则；再追加首条记录中尚未出现的键。格式化时按键名识别日期和金额，不改变未知文本值。

- [ ] **步骤 4：运行测试确认通过**

运行：`npm test -- --run src/utils/__tests__/backtestTradeDetails.test.ts`

预期：新增测试全部通过。

- [ ] **步骤 5：提交**

```powershell
git add frontend/src/utils/backtestTradeDetails.ts frontend/src/utils/__tests__/backtestTradeDetails.test.ts
git commit -m "新增回测交易明细格式化工具"
```

### 任务 2：交易明细组件与结果抽屉入口

**文件：**
- 新建：`frontend/src/views/QuantResearch/components/BacktestTradeDetails.vue`
- 修改：`frontend/src/views/QuantResearch/components/BacktestResultDrawer.vue`

**接口：**
- `BacktestTradeDetails` 接收 `fills?: Array<Record<string, unknown>> | null`。
- `BacktestResultDrawer` 内部维护 `tradeDetailsVisible`，点击“查看交易明细”显示 `BacktestTradeDetails`。

- [ ] **步骤 1：编写失败测试**

基于项目现有的工具测试约定，先为展示模型增加行为测试：有成交记录时返回动态列和格式化值，空数组时返回空状态；同时把组件所需的列模型和格式化逻辑全部委托给任务 1 工具，避免在 `.vue` 中复制业务规则。

- [ ] **步骤 2：运行测试确认失败**

运行：`npm test -- --run src/utils/__tests__/backtestTradeDetails.test.ts`

预期：在组件接入前，入口相关断言失败，证明“查看交易明细”仍不可用。

- [ ] **步骤 3：实现最小组件接入**

在结果抽屉中将禁用按钮改为普通按钮，新增 `el-dialog`（宽度 `min(1100px, 100%)`）承载明细组件；表格启用横向滚动，每列使用中文标签，空数据显示 `暂无交易明细`，关闭弹窗不清空当前回测结果。

- [ ] **步骤 4：运行测试、类型检查**

运行：`npm test -- --run src/utils/__tests__/backtestTradeDetails.test.ts` 和 `npm run type-check`。

预期：测试通过，类型检查退出码为 0。

- [ ] **步骤 5：提交**

```powershell
git add frontend/src/views/QuantResearch/components/BacktestTradeDetails.vue frontend/src/views/QuantResearch/components/BacktestResultDrawer.vue
git commit -m "启用回测交易明细查看"
```

### 任务 3：完整前端验证与开发部署

**文件：**
- 可能修改：仅保留前两项任务的实现文件，不新增无关变更。

- [ ] **步骤 1：运行完整前端测试**

运行：`npm test`

预期：Vitest 全部通过，退出码为 0。

- [ ] **步骤 2：运行生产构建**

运行：`npm run build`

预期：`vue-tsc` 和 Vite 构建均成功，退出码为 0。

- [ ] **步骤 3：检查开发 compose 与服务状态**

运行：`docker compose -f docker-compose.local.yml config`、`docker compose -f docker-compose.local.yml ps`。

确认只涉及 `frontend` 服务，并保留现有 MongoDB、Redis 等服务及数据卷。

- [ ] **步骤 4：部署前端服务**

运行：`docker compose -f docker-compose.local.yml up -d --build frontend`

不执行 `down -v`，不重建后端及基础设施服务。

- [ ] **步骤 5：验证部署**

运行：`docker compose -f docker-compose.local.yml ps frontend` 和 `Invoke-WebRequest -UseBasicParsing http://127.0.0.1:3000`。

预期：前端容器状态为健康/运行中，开发 URL 返回 HTTP 200。

- [ ] **步骤 6：提交验证结果**

确认 `git status --short` 只包含预期文件，并在最终交付中报告当前分支、提交哈希、测试/build 结果、部署服务和 URL 检查结果。
