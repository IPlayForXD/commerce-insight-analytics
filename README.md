# 电商经营数据分析与智能洞察系统

基于 Olist 多表公开电商数据，完成数据质检、PostgreSQL 关系建模、SQL 联表分析、经营指标、类目机会、商品推荐、趋势分析和智能报告交付。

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

## 分析内容

- 任意 CSV/XLSX/ZIP 上传、字段类型识别和业务含义推断。
- 服务端固定模板分析，前端不接收自由文本任务。
- 数据质量：重复订单、缺失类目、孤儿订单明细、孤立商品/卖家引用、重复评价。
- 经营总览：GMV、环比增长、订单量、客单价、评分、延迟交付率。
- 类目机会：增长、需求、卖家密度、评分、运费效率、综合机会分。
- 商品推荐：机会类目中的高 GMV 商品、评分、价格、运费和卖家数量。
- 趋势分析：最近完整 180 天日 GMV。
- 智能洞察：DeepSeek 根据真实指标生成经营结论，不编造不存在的数据。
- 小型预测模型：自动选择日/周/月粒度，回测候选模型并预测未来窗口。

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
- 自动聚合为月度数据；
- 自动比较移动平均、季节滞后、Ridge、随机森林和渐变提升；
- 最终选择 Ridge；
- 回测 WAPE：`20.7%`；
- 回测 R²：`0.439`；
- 输出未来 3 个月预测。

模型不是固定指定算法，而是每次根据当前数据回测结果自动选择。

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
- [HR 演示脚本](docs/demo_script.md)
- [面试讲解](docs/interview_guide.md)
- [简历写法](docs/resume_bullets.md)
- [Devbox / FDE 岗位映射](docs/job_mapping.md)
- [ModelScope 免费创空间部署](docs/modelscope_deploy.md)

