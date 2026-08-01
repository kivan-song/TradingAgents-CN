# 自选股批量分析 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让用户从自选股列表选择最多十只股票，自动带入批量分析页并提交为独立报告任务。

**Architecture:** 新增无副作用工具函数处理股票选择的路由序列化、解析、去重和自动标题。自选股页导航到已有 `BatchAnalysis` 路由；批量页读取查询参数后复用现有 `parseStockCodes()` 写入可编辑清单，并继续调用 `/api/analysis/batch`。

**Tech Stack:** Vue 3、TypeScript、Vue Router、Element Plus、Vite、Vitest。

## Global Constraints

- 每批最多 10 只股票，与后端 `MAX_BATCH_SIZE` 一致。
- 每只股票生成独立报告；不实现汇总或横向比较报告。
- 批量页可删除预填股票并按既有方式补充股票。
- 无预选参数时，现有手工批量分析流程必须保持可用。

---

### Task 1: 建立可测试的预选股票路由工具

**Files:**

- Create: `frontend/src/utils/favoriteBatch.ts`
- Create: `frontend/src/utils/__tests__/favoriteBatch.test.ts`
- Modify: `frontend/package.json`

**Interfaces:**

- Consumes: 自选股行的 `stock_code`、`stock_name`、`market`。
- Produces: `serializeFavoriteBatchSelection(stocks: FavoriteBatchStock[]): string`、`parseFavoriteBatchSelection(value: unknown): string[]`、`buildFavoriteBatchTitle(now?: Date): string`。

- [ ] **Step 1: 写入失败测试**

```ts
import { describe, expect, it } from 'vitest'
import { buildFavoriteBatchTitle, parseFavoriteBatchSelection, serializeFavoriteBatchSelection } from '../favoriteBatch'

describe('favorite batch route helpers', () => {
  it('serializes valid selected stocks once and preserves order', () => {
    expect(serializeFavoriteBatchSelection([
      { stock_code: '600519' }, { stock_code: 'AAPL' }, { stock_code: '600519' },
    ])).toBe('600519,AAPL')
  })

  it('parses, trims, deduplicates and caps route codes at ten', () => {
    expect(parseFavoriteBatchSelection('600519, AAPL,600519,,,,000001,000002,000003,000004,000005,000006,000007,000008,000009'))
      .toEqual(['600519', 'AAPL', '000001', '000002', '000003', '000004', '000005', '000006', '000007', '000008'])
  })

  it('builds the favorite batch title from a supplied date', () => {
    expect(buildFavoriteBatchTitle(new Date(2026, 7, 2))).toBe('自选股批量分析 - 2026-08-02')
  })
})
```

- [ ] **Step 2: 运行失败测试**

Run: `cd frontend && npx vitest run src/utils/__tests__/favoriteBatch.test.ts`

Expected: FAIL because `../favoriteBatch` does not exist.

- [ ] **Step 3: 添加测试命令、测试依赖和最小实现**

Add `"test": "vitest run"` to `scripts` and `"vitest": "^1.6.1"` to `devDependencies`.

```ts
export interface FavoriteBatchStock { stock_code?: string | null }
const MAX_BATCH_SIZE = 10
const normalizeCodes = (codes: unknown[]): string[] => Array.from(new Set(
  codes.map((code) => String(code ?? '').trim().toUpperCase()).filter(Boolean),
)).slice(0, MAX_BATCH_SIZE)
export const serializeFavoriteBatchSelection = (stocks: FavoriteBatchStock[]): string => normalizeCodes(stocks.map((stock) => stock.stock_code)).join(',')
export const parseFavoriteBatchSelection = (value: unknown): string[] => normalizeCodes(String(value ?? '').split(','))
export const buildFavoriteBatchTitle = (now = new Date()): string => `自选股批量分析 - ${now.toLocaleDateString('en-CA')}`
```

- [ ] **Step 4: 验证通过**

Run: `cd frontend && npm test -- src/utils/__tests__/favoriteBatch.test.ts`

Expected: PASS with 3 tests.

- [ ] **Step 5: 提交**

Run: `git add frontend/package.json frontend/yarn.lock frontend/src/utils/favoriteBatch.ts frontend/src/utils/__tests__/favoriteBatch.test.ts && git commit -m "test: add favorite batch route helpers"`

### Task 2: 增加自选股批量分析入口

**Files:**

- Modify: `frontend/src/views/Favorites/index.vue:82-101, 687-695, 1021-1024`
- Test: `frontend/src/utils/__tests__/favoriteBatch.test.ts`

**Interfaces:**

- Consumes: `selectedStocks: Ref<FavoriteItem[]>` 和 `serializeFavoriteBatchSelection`。
- Produces: `startFavoriteBatchAnalysis()`，导航到 `{ name: 'BatchAnalysis', query: { stocks, source: 'favorites' } }`。

- [ ] **Step 1: 扩展失败测试，覆盖空代码和十只上限**

```ts
it('returns an empty route payload when selected stocks have no codes', () => {
  expect(serializeFavoriteBatchSelection([{ stock_code: '' }, {}])).toBe('')
})
it('keeps only the first ten selected codes', () => {
  expect(serializeFavoriteBatchSelection(Array.from({ length: 11 }, (_, index) => ({ stock_code: `A${index}` }))).split(',')).toHaveLength(10)
})
```

- [ ] **Step 2: 运行测试，确认新增断言失败**

Run: `cd frontend && npm test -- src/utils/__tests__/favoriteBatch.test.ts`

Expected: FAIL until the serializer handles the new cases.

- [ ] **Step 3: 添加操作按钮与导航函数**

```vue
<el-button type="primary" :disabled="selectedStocks.length === 0 || selectedStocks.length > 10" @click="startFavoriteBatchAnalysis">
  批量分析 ({{ selectedStocks.length }}只)
</el-button>
```

```ts
const startFavoriteBatchAnalysis = () => {
  if (selectedStocks.value.length === 0) return ElMessage.warning('请先选择要分析的股票')
  if (selectedStocks.value.length > 10) return ElMessage.warning('单次批量分析最多支持10只股票，请减少选择数量')
  const stocks = serializeFavoriteBatchSelection(selectedStocks.value)
  if (!stocks) return ElMessage.warning('所选股票没有有效代码')
  router.push({ name: 'BatchAnalysis', query: { stocks, source: 'favorites' } })
}
```

- [ ] **Step 4: 验证类型检查和测试**

Run: `cd frontend && npm test -- src/utils/__tests__/favoriteBatch.test.ts && npm run type-check`

Expected: all helper tests pass and `vue-tsc` exits 0.

- [ ] **Step 5: 提交**

Run: `git add frontend/src/views/Favorites/index.vue frontend/src/utils/__tests__/favoriteBatch.test.ts && git commit -m "feat: add favorite stock batch analysis entry"`

### Task 3: 批量页解析预选项并自动生成标题

**Files:**

- Modify: `frontend/src/views/Analysis/BatchAnalysis.vue:293-442`
- Test: `frontend/src/utils/__tests__/favoriteBatch.test.ts`

**Interfaces:**

- Consumes: `route.query.stocks`、`route.query.source`、`parseFavoriteBatchSelection`、`buildFavoriteBatchTitle`。
- Produces: 初始化后的 `stockInput`、`stockCodes`、`symbols` 与 `batchForm.title`；既有删除、添加和提交行为保持可用。

- [ ] **Step 1: 写入缺失和异常查询参数的失败测试**

```ts
it('returns no codes for missing or whitespace-only payloads', () => {
  expect(parseFavoriteBatchSelection(undefined)).toEqual([])
  expect(parseFavoriteBatchSelection(' , , ')).toEqual([])
})
it('caps arbitrary query data at ten codes', () => {
  expect(parseFavoriteBatchSelection(Array.from({ length: 15 }, (_, index) => `A${index}`).join(','))).toHaveLength(10)
})
```

- [ ] **Step 2: 运行测试，确认新增测试失败**

Run: `cd frontend && npm test -- src/utils/__tests__/favoriteBatch.test.ts`

Expected: FAIL until parser handles missing query data and applies the cap.

- [ ] **Step 3: 在现有 onMounted 初始化中替换原始查询参数读取**

```ts
const selectedFromFavorites = parseFavoriteBatchSelection(route.query.stocks)
if (selectedFromFavorites.length > 0) {
  stockInput.value = selectedFromFavorites.join('\n')
  parseStockCodes()
  if (route.query.source === 'favorites' && !batchForm.title) {
    batchForm.title = buildFavoriteBatchTitle()
  }
}
```

- [ ] **Step 4: 验证完整前端测试、类型检查和生产构建**

Run: `cd frontend && npm test && npm run type-check && npm run build`

Expected: all tests pass, `vue-tsc` exits 0, and Vite build exits 0.

- [ ] **Step 5: 提交**

Run: `git add frontend/src/views/Analysis/BatchAnalysis.vue frontend/src/utils/__tests__/favoriteBatch.test.ts && git commit -m "feat: prefill batch analysis from favorites"`

### Task 4: 手工回归验证

**Files:**

- Modify: none
- Test: `frontend/src/utils/__tests__/favoriteBatch.test.ts`

**Interfaces:**

- Consumes: 完整前端变更。
- Produces: 可复现的验证证据。

- [ ] **Step 1: 执行静态验证**

Run: `git diff --check && cd frontend && npm run type-check`

Expected: exit code 0，且无空白或 TypeScript 错误。

- [ ] **Step 2: 执行完整测试和构建**

Run: `cd frontend && npm test && npm run build`

Expected: all tests pass and Vite build exits 0.

- [ ] **Step 3: 手工验证关键流程**

```text
1. 在自选股选择 1、2 和 10 只股票并跳转，确认代码均被预填。
2. 选择 11 只股票，确认入口提示上限且不跳转。
3. 在批量页删除预填股票、补充一只股票，确认计数和提交清单更新。
4. 刷新带 stocks 参数的批量页，确认初始选择可恢复。
5. 直接从菜单进入批量页，确认仍可手工输入股票和标题。
```

- [ ] **Step 4: 验证工作树和提交历史**

Run: `git status --short` then `git log --oneline -3`

Expected: only the three feature commits are present, and working tree is clean.

