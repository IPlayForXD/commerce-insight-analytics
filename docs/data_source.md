# 数据来源与许可

## 原始数据集

Brazilian E-Commerce Public Dataset by Olist

- Kaggle：<https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>
- 作者：Olist / André Sionek
- 数据范围：2016-09 至 2018-10
- 许可：CC BY-NC-SA 4.0

## 使用范围

本项目仅用于非商业求职作品集、数据分析和系统开发展示。

项目不声称数据属于本人，不将 Olist 数据表述为企业真实实习数据，也不使用该数据分析真实公司经营。

## 为什么使用 Olist

- 包含订单、订单明细、客户、商品、卖家、支付、评价、类目翻译多张关系表；
- 适合展示 PostgreSQL 建模、主外键关系、SQL JOIN、时间序列和聚合分析；
- 数据规模足够大，但可以在本地快速处理；
- 字段能够支持 GMV、订单、客单价、履约、评分、类目机会和商品分析。

## 下载方式

`scripts/download_olist.py` 从公开 GitHub 镜像下载 Kaggle 原数据文件。脚本不会把 CSV 提交到 Git 仓库。

使用时仍应遵守原始数据许可和署名要求。

## 通用 CSV 测试数据

项目还使用公开 Superstore 零售数据测试任意 CSV 上传与预测模型：

- Kaggle 数据系列：<https://www.kaggle.com/datasets/vivek468/superstore-dataset-final>
- 文件：`SampleSuperstore.csv`
- 约 9,994 行、21 个字段
- 用于非商业作品集测试，不宣称属于本人企业数据

