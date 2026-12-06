# 固定分析模板与安全边界

## 为什么不用自由文本

公开网页允许任意自然语言任务会增加：

- 提示注入；
- 未定义分析口径；
- AI 生成危险查询；
- 用户预期与系统能力不一致；
- 难以测试和复现。

因此前端只展示模板，API 只接受 `template_id`。

## Olist 模板

- `category_opportunity`：类目机会与商品推荐；
- `quality_check`：多表数据质量体检；
- `performance_review`：增长与履约复盘。

## 通用数据模板

- `business_overview`：核心指标、趋势和维度分析；
- `quality_check`：字段、空值、重复和异常检查；
- `trend_review`：趋势和结构分析；
- `sales_forecast`：训练小型预测模型并回测。

## 安全机制

- 模板在后端代码中定义；
- 每个模板拥有固定工具列表；
- 未知模板返回 HTTP 400；
- 前端没有任务文本输入框；
- DeepSeek 只负责总结，不选择任意工具或执行 SQL；
- 文件动态表名由服务端生成。

