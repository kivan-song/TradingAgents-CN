# 任务 1 实施报告：记录研究运行数据缺口

## 修改文件

- `app/models/quant_research.py`
  - 新增 `ResearchRunStatus.DATA_UNAVAILABLE`，值为 `data_unavailable`。
  - 为 `ResearchRunDetail` 新增带安全默认值的 `data_unavailable_signal_dates` 字段。
- `app/services/quant_research/research_run_service.py`
  - 空评分日期写入 `data_unavailable` 检查点及 `no_eligible_candidates` 原因。
  - 保留快照服务和股票池服务提供的排除统计，并汇总到运行结果。
  - 存在数据缺口且无异常时最终状态为 `partial_success`；完整日期仍使用 `completed` 和 `succeeded`。
  - 运行记录属性读取兼容 `.status.value`，不改变持久化字符串格式。
- `tests/services/test_research_run_service.py`
  - 先新增空评分日期的失败测试，覆盖检查点、诊断字段和最终状态。
  - 增加对应快照及股票池排除统计的测试夹具。
- `tests/models/test_quant_research_models.py`
  - 覆盖新增状态枚举和诊断字段的安全默认值。

## 设计决策

1. 只有评分结果为空时记录数据缺口；评分成功日期继续走原有快照写入和 `completed` 语义。
2. `data_unavailable` 不计入 `completed_signal_dates`，但会使包含其他成功日期的运行返回 `partial_success`。
3. 数据缺口诊断直接从当前日期的快照与股票池处理结果生成，避免丢失排除统计。
4. 新增模型字段使用 `default_factory=list`，兼容已有研究运行文档和构造方式。
5. 生产持久化仍保存字符串状态；仅 `ResearchRunRecord` 的属性访问将状态转换为已有枚举，兼容调用方的 `.status.value`。

## 测试命令及实际输出摘要

### TDD 失败阶段

命令：

```powershell
python -m pytest --import-mode=importlib tests/services/test_research_run_service.py::test_空评分日期记录数据缺口诊断并返回部分成功 tests/models/test_quant_research_models.py::test_研究运行状态枚举包含约定值 tests/models/test_quant_research_models.py::test_运行详情和因子快照保留复现与进度字段 -q
```

实际结果：3 项失败，分别暴露状态枚举缺失、模型字段缺失，以及空评分结果仍按字符串状态返回的问题。

### 本地回归

命令：

```powershell
python -m pytest --import-mode=importlib tests/services/test_research_run_service.py tests/models/test_quant_research_models.py -q
```

实际输出摘要：`27 passed, 2 warnings in 1.56s`。警告为仓库既有的 Pydantic class-based config 弃用警告。

### 要求的 Docker 定向测试

命令：brief 中指定的 `docker compose ... run --rm --no-deps ... backend sh -lc "python -m pytest ... -q"` 命令已在本隔离工作树执行。

实际输出摘要：容器创建成功，但测试未启动，退出信息为：`/usr/local/bin/python: No module named pytest`。因此 Docker 测试受容器环境缺少 pytest 阻塞；未等待或修改外部环境。

## Diff 检查

`git diff --check` 通过；仅修改 brief 允许的四个代码/测试文件，并新增本报告文件。

## 审查修复记录

- 修复旧 Mongo 研究运行文档缺少 `data_unavailable_signal_dates` 时的兼容问题：`ResearchRunRecord` 包装字典时补充空列表默认值，旧记录访问该属性不再抛出 `AttributeError`。
- 新增回归测试覆盖旧文档安全默认值。
- 新增所有信号日期均为 `data_unavailable` 时的测试，确认最终状态为 `partial_success`，且两天的快照排除和股票池排除诊断均完整保留。

### 修复验证

TDD 失败阶段：旧文档回归测试失败并复现 `AttributeError: data_unavailable_signal_dates`；全日期数据缺口测试先通过。

本地定向测试命令：

```powershell
python -m pytest --import-mode=importlib tests/services/test_research_run_service.py tests/models/test_quant_research_models.py -q
```

实际输出摘要：`29 passed, 2 warnings in 1.13s`。警告仍为仓库既有的 Pydantic class-based config 弃用警告。

Docker 仍受同一环境问题阻塞：容器内缺少 pytest，实际错误为 `/usr/local/bin/python: No module named pytest`。
