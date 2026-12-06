# PostgreSQL 数据库设计

## 关系结构

```mermaid
erDiagram
    DATASETS ||--o{ ORDERS : contains
    DATASETS ||--o{ ORDER_ITEMS : contains
    DATASETS ||--o{ CUSTOMERS : contains
    DATASETS ||--o{ PRODUCTS : contains
    DATASETS ||--o{ SELLERS : contains
    DATASETS ||--o{ PAYMENTS : contains
    DATASETS ||--o{ REVIEWS : contains
    ORDERS ||--o{ ORDER_ITEMS : has
    ORDERS ||--o{ PAYMENTS : paid_by
    ORDERS ||--o{ REVIEWS : reviewed_by
    PRODUCTS ||--o{ ORDER_ITEMS : sold_as
    SELLERS ||--o{ ORDER_ITEMS : fulfills
    CUSTOMERS ||--o{ ORDERS : places
```

## 主要表

| 表 | 粒度 | 说明 |
|---|---|---|
| `orders` | 订单 | 状态、购买、审核、发货、签收、预计送达时间 |
| `order_items` | 订单商品明细 | 商品、卖家、价格、运费 |
| `customers` | 客户 | 唯一客户、城市、州 |
| `products` | 商品 | 类目、描述长度、图片数、重量尺寸 |
| `sellers` | 卖家 | 城市、州 |
| `payments` | 支付流水 | 支付方式、分期、金额 |
| `reviews` | 评价 | 评分、标题、正文、创建和回复时间 |
| `category_translations` | 类目字典 | 葡萄牙语到英语类目翻译 |
| `olist_order_fact` | 订单商品明细 | 由订单、商品、评价和履约字段派生的分析宽表 |

## 多维数据集支持

所有业务表带 `dataset_id`，因此同一数据库可以保存：

- 内置 Olist 数据；
- 用户上传的 Olist CSV ZIP；
- 未来接入的其他电商数据批次。

唯一约束建立在 `dataset_id + 业务主键` 上，避免不同批次之间冲突。

## 分析事实表

公网分析不再让每条查询重复联表。`scripts/build_olist_fact.py` 将订单、
订单明细、商品类目、评价和履约时间组合成 `olist_order_fact`：

- 粒度保持一行一条订单商品明细；
- 评价先按订单聚合成一个分数，避免重复评价放大商品行；
- 建立购买时间、类目、商品和订单索引；
- 原始规范化表保持不变，事实表可以随时重建；
- 事实表不存在时，分析代码自动回退到原始多表 JOIN。

重建命令：

```powershell
.\.venv\Scripts\python.exe .\scripts\build_olist_fact.py
```

优化结果：

| 阶段 | 原始多表查询 | 事实表查询 |
|---|---:|---:|
| 类目机会 | 23.4 秒 | 3.8 秒 |
| 整体 KPI | 17.4 秒 | 1.0 秒 |
| 商品推荐 | 14.9 秒 | 0.9 秒 |
| 趋势分析 | 17.6 秒 | 1.1 秒 |

完整六工具分析从数分钟降到约 5 秒；外部 DeepSeek 关闭时的测试结果仍为
19,205 单、41 个有效类目和 12 个推荐商品。

## 固定模板快照

公网容器与 Neon 位于不同区域，即使事实表扫描只需数秒，固定模板反复读取
11 万行仍会放大网络延迟。构建脚本会同时生成：

- `olist_kpi_snapshot`
- `olist_category_snapshot`
- `olist_product_snapshot`
- `olist_daily_snapshot`

命中快照后，类目、商品和趋势查询只读取几十到几百行；将 12 次工具级提交
合并为最终一次事务提交后，完整 API 分析在关闭 DeepSeek 时实测约 `4.6s`。
公开 ModelScope 实例包含 DeepSeek 和页面渲染时，分析状态约 `12.9s`
完成，无头浏览器从点击到结果出现约 `26.5s`。
快照只适用于固定 Olist 演示数据；通用上传数据仍
使用动态分析，未命中的 Olist 查询会依次回退到事实表和原始多表 JOIN。

## 查询示例

事实表缺失时，类目 GMV 与增长使用以下联表：

```sql
FROM order_items oi
JOIN orders o
  ON o.dataset_id = oi.dataset_id AND o.order_id = oi.order_id
JOIN products p
  ON p.dataset_id = oi.dataset_id AND p.product_id = oi.product_id
```

评价、支付和客户信息通过对应业务主键继续关联。

