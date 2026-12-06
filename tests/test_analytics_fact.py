from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.models import Base
from app.services.analytics import (
    category_opportunities,
    daily_trend,
    overall_kpis,
    product_opportunities,
)


def test_denormalized_fact_table_queries(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'fact.db'}")
    Base.metadata.create_all(engine)
    start = datetime(2025, 1, 1)
    dataset_id = "fact-fixture"

    orders = []
    fact_rows = []
    for day in range(60):
        purchase = start + timedelta(days=day)
        is_current = day >= 30
        for item in range(6):
            order_id = f"order-{day}-{item}"
            category = ("A", "B", "C")[item % 3]
            orders.append(
                {
                    "dataset_id": dataset_id,
                    "order_id": order_id,
                    "customer_id": "customer",
                    "status": "delivered",
                    "purchase_timestamp": purchase,
                }
            )
            fact_rows.append(
                {
                    "dataset_id": dataset_id,
                    "order_id": order_id,
                    "order_item_id": 1,
                    "product_id": f"product-{category}",
                    "seller_id": f"seller-{category}",
                    "category_name_en": category,
                    "purchase_timestamp": purchase,
                    "purchase_date": purchase.date(),
                    "status": "delivered",
                    "price": 100.0 if is_current else 80.0,
                    "freight_value": 10.0,
                    "photos_qty": 2,
                    "review_score": 4.5 if is_current else 4.0,
                    "delivered_customer_at": purchase + timedelta(days=2),
                    "estimated_delivery_at": purchase + timedelta(days=3),
                }
            )

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE olist_order_fact (
                  dataset_id TEXT NOT NULL,
                  order_id TEXT NOT NULL,
                  order_item_id INTEGER NOT NULL,
                  product_id TEXT,
                  seller_id TEXT,
                  category_name_en TEXT,
                  purchase_timestamp DATETIME NOT NULL,
                  purchase_date DATE NOT NULL,
                  status TEXT NOT NULL,
                  price REAL NOT NULL,
                  freight_value REAL NOT NULL,
                  photos_qty INTEGER,
                  review_score REAL,
                  delivered_customer_at DATETIME,
                  estimated_delivery_at DATETIME,
                  PRIMARY KEY (dataset_id, order_id, order_item_id)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO orders (
                  dataset_id, order_id, customer_id, status,
                  purchase_timestamp
                ) VALUES (
                  :dataset_id, :order_id, :customer_id, :status,
                  :purchase_timestamp
                )
                """
            ),
            orders,
        )
        connection.execute(
            text(
                """
                INSERT INTO olist_order_fact (
                  dataset_id, order_id, order_item_id, product_id, seller_id,
                  category_name_en, purchase_timestamp, purchase_date, status,
                  price, freight_value, photos_qty, review_score,
                  delivered_customer_at, estimated_delivery_at
                ) VALUES (
                  :dataset_id, :order_id, :order_item_id, :product_id,
                  :seller_id, :category_name_en, :purchase_timestamp,
                  :purchase_date, :status, :price, :freight_value,
                  :photos_qty, :review_score, :delivered_customer_at,
                  :estimated_delivery_at
                )
                """
            ),
            fact_rows,
        )

    with Session(engine) as db:
        kpis = overall_kpis(db, dataset_id, days=30)
        categories, metadata = category_opportunities(db, dataset_id, days=30)
        products, sql = product_opportunities(
            db,
            dataset_id,
            categories["category"].tolist(),
            days=30,
        )
        trend = daily_trend(db, dataset_id, days=30)

    assert kpis["orders"] > 0
    assert kpis["avg_review"] == 4.5
    assert metadata["categories"] == 3
    assert set(categories["category"]) == {"A", "B", "C"}
    assert len(products) == 3
    assert "FROM olist_order_fact" in sql
    assert len(trend) == 30
