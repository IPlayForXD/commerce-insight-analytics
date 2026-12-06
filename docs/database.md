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

## 多维数据集支持

所有业务表带 `dataset_id`，因此同一数据库可以保存：

- 内置 Olist 数据；
- 用户上传的 Olist CSV ZIP；
- 未来接入的其他电商数据批次。

唯一约束建立在 `dataset_id + 业务主键` 上，避免不同批次之间冲突。

## 查询示例

类目 GMV 与增长需要以下联表：

```sql
FROM order_items oi
JOIN orders o
  ON o.dataset_id = oi.dataset_id AND o.order_id = oi.order_id
JOIN products p
  ON p.dataset_id = oi.dataset_id AND p.product_id = oi.product_id
```

评价、支付和客户信息通过对应业务主键继续关联。

