---
version: cn-0.1.14-preview
last_updated: 2025-01-13
code_compatibility: cn-0.1.14-preview
status: updated
---

# TradingAgents-CN 快速开始指南

> **版本说明**: 本文档基于 `cn-0.1.14-preview` 版本编写  
> **最后更新**: 2025-01-13  
> **状态**: ✅ 已更新 - 5分钟快速上手指南

## 🚀 5分钟快速上手

### 前提条件
- ✅ 已完成[安装配置](./installation-guide.md)
- ✅ 已配置至少一个LLM API密钥
- ✅ 虚拟环境已激活

### 1. 验证安装
```bash
# 运行安装验证脚本
python examples/test_installation.py

# 应该看到 "🎉 恭喜！安装验证全部通过！"
```

### 2. 启动应用
```bash
# 启动Web应用
python start_web.py

# 或直接使用streamlit
cd web && streamlit run app.py
```

### 3. 访问界面
打开浏览器访问: http://localhost:8501

### 4. 首次配置

#### 选择LLM提供商
在左侧边栏选择你已配置的LLM提供商：
- **OpenAI** - GPT-4, GPT-3.5
- **阿里百炼** - 通义千问系列
- **DeepSeek** - DeepSeek Chat
- **百度千帆** - 文心一言系列
- **Google AI** - Gemini系列

#### 选择模型
根据你的需求选择具体模型：
- **高性能**: GPT-4, 通义千问Max, 文心一言4.0
- **平衡**: GPT-3.5, 通义千问Plus, 文心一言3.5
- **经济**: DeepSeek Chat, 文心一言Lite

### 5. 第一次分析

#### A股分析示例
```
股票代码: 000001
分析日期: 2024-01-15
```

#### 美股分析示例
```
股票代码: AAPL
分析日期: 2024-01-15
```

#### 港股分析示例
```
股票代码: 00700
分析日期: 2024-01-15
```

## 📊 界面功能介绍

### 左侧边栏
- **LLM配置**: 选择AI模型提供商和具体模型
- **分析参数**: 设置分析日期、股票代码
- **高级选项**: 配置分析深度、数据源等

### 主界面
- **股票输入**: 输入要分析的股票代码
- **分析结果**: 显示AI生成的分析报告
- **图表展示**: 股价走势、技术指标图表
- **成本统计**: 显示API调用成本

### 分析报告内容
- **基本面分析**: 财务指标、估值分析
- **技术面分析**: 技术指标、趋势分析
- **市场情绪**: 新闻分析、社交媒体情绪
- **投资建议**: 综合评分和操作建议

## 🎯 使用场景示例

### 场景1: 日常股票分析
```
目标: 分析某只股票的投资价值
步骤:
1. 选择GPT-4模型 (高质量分析)
2. 输入股票代码: AAPL
3. 设置当前日期
4. 点击"开始分析"
5. 查看综合分析报告
```

### 场景2: 批量股票筛选
```
目标: 从多只股票中筛选投资标的
步骤:
1. 选择经济型模型 (降低成本)
2. 逐个分析候选股票
3. 对比分析结果
4. 记录投资评分
5. 选择最优标的
```

### 场景3: 技术分析验证
```
目标: 验证技术分析信号
步骤:
1. 选择专业技术分析模型
2. 输入技术信号股票
3. 查看AI技术分析结论
4. 对比自己的判断
5. 制定交易策略
```

## ⚙️ 常用配置

### 模型选择建议

#### 高质量分析 (成本较高)
- **OpenAI GPT-4**: 最佳分析质量
- **通义千问Max**: 中文理解优秀
- **文心一言4.0**: 本土化程度高

#### 平衡选择 (推荐)
- **GPT-3.5 Turbo**: 性价比最佳
- **通义千问Plus**: 中文优化
- **DeepSeek Chat**: 经济实惠

#### 经济选择 (成本最低)
- **文心一言Lite**: 基础分析
- **通义千问**: 简单查询
- **DeepSeek**: 预算有限

### 数据源配置

#### A股数据源优先级
1. **Tushare** (推荐) - 数据最全面
2. **AKShare** - 免费备选
3. **通达信** - 实时数据

#### 美股数据源优先级
1. **Yahoo Finance** - 免费可靠
2. **FinnHub** - 专业数据
3. **Alpha Vantage** - 备用选择

## 🔧 高级功能

### 1. 自定义分析提示词
```python
# 在config/prompts/目录下创建自定义提示词
# 例如: custom_analysis.txt
```

### 2. 批量分析脚本
```python
# 使用Python脚本进行批量分析
from tradingagents import TradingAgent

agent = TradingAgent()
stocks = ['AAPL', 'MSFT', 'GOOGL']
for stock in stocks:
    result = agent.analyze(stock)
    print(f"{stock}: {result.recommendation}")
```

### 3. 定时分析任务
```bash
# 使用cron设置定时任务 (Linux/macOS)
0 9 * * 1-5 cd /path/to/TradingAgents-CN && python scripts/daily_analysis.py

# 使用任务计划程序 (Windows)
# 创建每日9点执行的任务
```

## 📈 性能优化

### 1. 启用缓存
```bash
# 在.env文件中启用Redis缓存
REDIS_ENABLED=true
REDIS_HOST=localhost
REDIS_PORT=6379
```

### 2. 并发设置
```python
# 在config/settings.json中调整
{
  "max_workers": 4,
  "request_timeout": 30
}
```

### 3. 数据缓存
```bash
# 设置数据缓存时间 (秒)
DATA_CACHE_TTL=3600
```

## 🚨 注意事项

### 1. API成本控制
- 选择合适的模型平衡质量和成本
- 使用缓存避免重复请求
- 监控每日API使用量

### 2. 数据准确性
- 验证股票代码格式
- 注意交易日期和时区
- 关注数据源的更新频率

### 3. 投资风险
- AI分析仅供参考，不构成投资建议
- 结合多种分析方法
- 控制投资风险

## 🆘 常见问题

### Q: 分析结果不准确怎么办？
A: 
1. 检查股票代码是否正确
2. 确认分析日期是否为交易日
3. 尝试更换数据源或模型
4. 查看日志文件排查问题

### Q: API调用失败怎么办？
A:
1. 检查网络连接
2. 验证API密钥有效性
3. 确认API额度是否充足
4. 查看错误日志详细信息

### Q: 如何降低使用成本？
A:
1. 选择经济型模型
2. 启用缓存功能
3. 避免重复分析
4. 设置使用限额

## 📚 进阶学习

完成快速开始后，建议继续学习：

1. **[配置管理指南](./config-management-guide.md)** - 深入配置
2. **[A股分析指南](./a-share-analysis-guide.md)** - A股专项
3. **[API开发指南](../development/api-development-guide.md)** - 二次开发
4. **[故障排除指南](../troubleshooting/)** - 问题解决

---

**开始你的AI投资分析之旅！** 🚀

## 批量因子研究：构建与查看候选股快照

策略研究页中的候选股不再在查询时临时计算。先针对历史区间创建离线研究运行，运行会在每个调仓信号日完成后持久化全量因子排名；随后页面和 API 都只读取已构建的快照。

### 1. 创建月度研究运行

在“策略研究”页选择开始日期、结束日期和“月度”频率，然后点击“创建研究运行”。策略版本和研究数据源固定为：

- 策略版本：`a_share_quality_value_momentum_v1`
- 研究数据源：`tushare`

也可以通过 API 创建运行：

```bash
curl -X POST http://localhost:8080/api/quant-research/research-runs \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <访问令牌>" \
  -d '{"start_date":"2024-01-01","end_date":"2024-02-29","frequency":"monthly"}'
```

月度运行会把每个月最后一个开市日作为信号日，并把其后的第一个 A 股开市日记录为计划成交日。例如，2024-01-31 收盘后计算信号，计划于 2024-02-01 开盘成交。

### 2. 查看进度和处理失败

运行创建后，研究控制台会展示当前阶段、已完成/总信号日、成功和失败日期、当前信号日、心跳时间及错误摘要。API 可用于轮询同一信息：

```text
GET /api/quant-research/research-runs/{run_id}
GET /api/quant-research/research-runs
```

单个信号日失败不会丢弃其他已完成日期；运行会以 `partial_success` 或 `failed` 结束。修复数据问题后，用户可从检查点恢复，已完成的信号日会被跳过：

```text
POST /api/quant-research/research-runs/{run_id}/resume
```

服务重启时只会将心跳超过十分钟的运行标记为失败，不会自动重跑；请由用户确认后再恢复。需要停止尚未开始的日期时，可调用：

```text
POST /api/quant-research/research-runs/{run_id}/cancel
```

### 3. 只读查看快照

运行完成后，先按策略版本和数据版本取得可用的信号日，再按其中一个日期读取排名。该查询不会重新拉取行情、财务数据或计算因子；未构建的日期会返回 HTTP 404。

```text
GET /api/quant-research/snapshot-dates?strategy_version=a_share_quality_value_momentum_v1&data_version=2024-02-29
GET /api/quant-research/snapshots?strategy_version=a_share_quality_value_momentum_v1&data_version=2024-02-29&signal_date=2024-01-31
```

兼容接口 `POST /api/quant-research/candidate-preview` 也只会读取最近一个包含该信号日的已完成快照，不会在线生成候选股。

### 4. 当前股票池限制

每条快照都会标记 `universe_mode="transitional"`。这表示第一版尚未完整同步历史 ST、退市等时点状态，不能将结果宣称为严格的历史点时股票池。因子输入仍按公告日不晚于信号日的口径过滤；在使用结果开展回测或实盘前，应结合该限制评估结论。
