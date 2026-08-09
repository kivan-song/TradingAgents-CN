# 任务 3 实施报告

## 实施内容

- `DataSnapshotService.load_snapshot` 新增 `research_source` 参数，默认值为 `tushare`；日线查询固定包含 `period="daily"`、研究数据源和 180 天至信号日的日期范围。
- 财务查询仅投影快照计算和证券关联所需字段，并通过按格式区分的 ISO / `YYYYMMDD` 公告日条件限制在信号日及以前，避免读取完整财务历史。
- 新增 `ResearchService.score_snapshot`：复用既有质量、估值、动量及百分位评分，返回完整结果集，按综合得分降序写入从 1 开始的 `rank`，并为每条记录写入 `universe_mode="transitional"`。
- `preview_candidates` 改为复用全量评分结果后再保留默认前 30 条，保持原有对外预览上限。

## 测试驱动记录

先新增日线数据源条件、财务受限查询、两证券排序和预览 30 条上限的测试。首次运行相关服务测试得到 3 个预期失败：日线查询缺少 `data_source`、财务查询为无条件 `find({})`、缺少 `score_snapshot`。最小实现后测试通过。

## 验证

```powershell
& '.venv\Scripts\python.exe' -m pytest tests\services\test_quant_research_snapshot_loading.py tests\services\test_quant_research_service.py tests\services\test_quant_research_factors.py tests\models\test_quant_research_models.py -q
```

结果：18 通过，2 条已有 Pydantic 弃用警告。

另尝试纳入 `tests/routers/test_quant_research.py` 时，测试收集阶段因当前 `.venv` 缺少 `jwt` 模块而中断，未进入本任务相关代码。
