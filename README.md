# 电商经营数据分析与智能洞察系统

基于 Olist 多表公开电商数据，完成数据质检、PostgreSQL 关系建模、SQL 联表分析、经营指标、类目机会、商品推荐、趋势分析和智能报告交付。

在线演示：<https://iplayforcode-commerce-insight-analytics.ms.show>

公开演示码：`DEMO2026`。应用保留固定模板、访问控制和每小时限流。

## 项目时间线

- `2026.07-2026.12`：项目方案设计、数据平台实现与迭代优化。
- `2026.12`：整理公开代码、发布 GitHub 仓库并部署 ModelScope 在线演示。
- Codex 作为 AI 编程助手参与代码实现、故障复现、性能分析、自动化测试和部署脚本迭代；关键方案选择、问题定位和验证结果均由项目过程记录支撑。

![ModelScope 在线演示](docs/modelscope-live.png)

![ModelScope 完整分析结果](docs/modelscope-result.png)

![上传 Kaggle 商务数据并完成分析](docs/kaggle-business-analysis.png)

![大文件快照分析结果](docs/generic-snapshot-result.png)

![首页](docs/ui-home.png)

![经营分析结果](docs/ui-result.png)

![类目机会分析](docs/ui-dashboard.png)

![任意 CSV 数据分析](docs/ui-generic.png)

![销售额预测模型](docs/ui-forecast.png)

## 项目定位

这不是一个纯聊天机器人，也不是单表 EDA Notebook。系统围绕电商经营问题构建完整数据链路：

```text
Olist 多源 CSV
→ 数据画像与质量校验
→ PostgreSQL 关系建模
→ SQL 多表联查
→ 经营指标与类目机会评分
→ 商品推荐与趋势分析
→ DeepSeek 经营结论
→ Excel / HTML / CSV / JSON 交付
```

系统内部的受限 Agent 负责编排分析工具和执行顺序，但产品主线是数据分析与 BI 交付。

## 数据源

Brazilian E-Commerce Public Dataset by Olist：

- 原始来源：<https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>
- 订单：99,441
- 订单明细：112,650
- 商品：32,951
- 卖家：3,095
- 时间：2016-09 至 2018-10
- 许可：CC BY-NC-SA 4.0，仅用于非商业作品集展示

项目下载脚本使用公开镜像获取 CSV，但保留 Kaggle 原始来源和许可说明。

## 性能优化

Olist 原始分析需要在订单、订单明细、商品、评价和履约字段之间反复联表。项目新增派生表 `olist_order_fact`，并进一步为固定模板预计算 KPI、类目、商品和趋势快照：

- 类目机会：约 `23.4s → 3.8s`
- 整体 KPI：约 `17.4s → 1.0s`
- 商品推荐：约 `14.9s → 0.9s`
- 趋势分析：约 `17.6s → 1.1s`
- 完整 API 分析：关闭 DeepSeek 时本地实测 `4.6s`
- 公开 ModelScope 实测：分析阶段 `12.9s`，含外层页面渲染约 `26.5s`

事实表不存在时会自动回退到原始多表查询，因此小数据集和测试数据库不依赖额外初始化。构建命令与设计见 [数据库设计](docs/database.md#分析事实表)。

## 分析内容

- 任意 CSV/XLSX/ZIP 上传、字段类型识别和业务含义推断。
- 上传文件和标准 Olist ZIP 均按浏览器访客会话隔离，其他访客无法通过列表、模板或运行 ID 访问。
- 服务端固定模板分析，前端不接收自由文本任务。
- 数据质量：重复订单、缺失类目、孤儿订单明细、孤立商品/卖家引用、重复评价。
- 经营总览：GMV、环比增长、订单量、客单价、评分、延迟交付率。
- 类目机会：增长、需求、卖家密度、评分、运费效率、综合机会分。
- 商品推荐：机会类目中的高 GMV 商品、评分、价格、运费和卖家数量。
- 趋势分析：最近完整 180 天日 GMV。
- 智能洞察：DeepSeek 根据真实指标生成经营结论，不编造不存在的数据。
- 小型预测模型：长历史自动切换为周度，比较简单基线，使用滚动验证选模并保留独立留出测试。
- 公网性能：Olist 分析使用带索引的事实表和固定模板快照，完整分析从数分钟降到约 10 秒。
- 通用数据上传使用 PostgreSQL `COPY` 流式入库，27,901 行 Kaggle CSV 实测约 `9s` 完成。
- 上传控件改为文件传输完成后自动导入，避免大文件上传后二次点击丢失连接。
- 上传时同步生成通用分析快照；27,901 行数据的分析 API 从约 50 秒降到约 2 秒，页面完整显示结果约 8 秒。
- 公开 ModelScope 实测 27,901 行上传约 12 秒，随后分析状态约 10 秒完成并正常展示。

## 数据库设计

系统使用以下关系表：

- `datasets`
- `orders`
- `order_items`
- `customers`
- `products`
- `sellers`
- `payments`
- `reviews`
- `category_translations`
- `olist_order_fact`（派生分析宽表）
- `agent_runs`
- `agent_tool_calls`
- `artifacts`

详见 [数据库设计](docs/database.md)。

## 指标口径

- GMV：有效订单的商品 `price` 之和，不含运费。
- 环比：最近 90 天 GMV / 前 90 天 GMV - 1。
- 客单价：GMV / 订单数。
- 卖家密度：每百单活跃卖家数。
- 延迟交付率：实际送达时间晚于预计送达时间的已送达订单占比。
- 机会分：增长、GMV、低卖家密度、评价、低运费占比的加权百分位评分。

分析截止日会自动排除 Olist 数据末尾采集不完整的日期，避免把数据截断误判为经营暴跌。

## 当前运行结果

使用近 90 天完整窗口：

- GMV：`¥2.67M`
- 订单量：`19,205`
- GMV 环比：`-10.6%`
- 客单价：`¥139.03`
- 平均评分：`4.27`
- 延迟交付率：`5.32%`

机会评分靠前的类目包括：

- `health_beauty`
- `telephony`
- `pet_shop`
- `perfumery`
- `housewares`

## 预测模型结果

使用公开 Superstore 测试数据，9,994 行、21 个字段：

- 自动识别 1,458 天历史；
- 聚合为 209 个周度周期，而不是只有约 48 个样本的月度序列；
- 比较去年同周、4 周移动平均、趋势加月份哑变量 Ridge、全特征 Ridge、随机森林和渐变提升；
- 在独立留出测试之前执行 13 折扩展窗口滚动验证；
- 在最佳验证 WAPE 的 5% 容差内优先选择更简单的模型；
- 最终选择 `trend_month_ridge`；
- 独立留出 WAPE：`31.6%`，最佳基线 WAPE：`34.2%`；
- 相对基线降低 `7.7%` 的 WAPE；
- 独立留出 R²：`0.104`；
- 递归输出未来 12 周预测。

周度总销售额的波动显著高于月度汇总，因此 31.6% 的周度 WAPE 不能和旧的 20.7% 月度结果直接比较。旧的 20.7% 使用少量样本，并在同一测试区间选模型和汇报成绩；当前版本将选模与最终测试分离，结论更可信。模型、基线、滚动折数、留出周期和误差会在页面及报告中同时展示。

## 快速启动

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

编辑 `.env`：

```dotenv
DATABASE_URL=postgresql+psycopg://postgres:<password>@127.0.0.1:5432/commerce_agent
DEEPSEEK_API_KEY=<key>
```

启动：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_all.ps1
```

访问 <http://127.0.0.1:8510>。

首次启动 API 时会自动清洗并导入 Olist 数据。也可以通过界面“上传 Olist CSV ZIP”导入标准数据包。

导入完成后构建分析事实表：

```powershell
.\.venv\Scripts\python.exe .\scripts\build_olist_fact.py
```

性能基准：

```powershell
.\.venv\Scripts\python.exe .\scripts\benchmark_olist.py
```

为已有上传数据补建分析快照：

```powershell
.\.venv\Scripts\python.exe .\scripts\build_generic_snapshots.py
```

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 文档

- [数据来源与许可](docs/data_source.md)
- [任意 CSV / Excel 支持](docs/generic_datasets.md)
- [固定分析模板与安全边界](docs/templates.md)
- [小型预测模型](docs/modeling.md)
- [数据库设计](docs/database.md)
- [指标口径](docs/metrics.md)
- [ModelScope 免费创空间部署](docs/modelscope_deploy.md)

