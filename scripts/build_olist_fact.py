from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import engine
from app.services.analytics import (
    category_opportunities,
    daily_trend,
    overall_kpis,
    product_opportunities,
)


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS olist_order_fact (
  dataset_id VARCHAR(80) NOT NULL,
  order_id VARCHAR(80) NOT NULL,
  order_item_id INTEGER NOT NULL,
  product_id VARCHAR(80),
  seller_id VARCHAR(80),
  category_name_en VARCHAR(160),
  purchase_timestamp TIMESTAMP NOT NULL,
  purchase_date DATE NOT NULL,
  status VARCHAR(40) NOT NULL,
  price DOUBLE PRECISION NOT NULL,
  freight_value DOUBLE PRECISION NOT NULL,
  photos_qty INTEGER,
  review_score DOUBLE PRECISION,
  delivered_customer_at TIMESTAMP,
  estimated_delivery_at TIMESTAMP,
  PRIMARY KEY (dataset_id, order_id, order_item_id)
)
"""


INSERT_ROWS = """
WITH review_by_order AS (
  SELECT dataset_id, order_id, AVG(score)::double precision AS review_score
  FROM reviews
  WHERE dataset_id = :dataset_id
  GROUP BY dataset_id, order_id
)
INSERT INTO olist_order_fact (
  dataset_id,
  order_id,
  order_item_id,
  product_id,
  seller_id,
  category_name_en,
  purchase_timestamp,
  purchase_date,
  status,
  price,
  freight_value,
  photos_qty,
  review_score,
  delivered_customer_at,
  estimated_delivery_at
)
SELECT
  oi.dataset_id,
  oi.order_id,
  oi.order_item_id,
  oi.product_id,
  oi.seller_id,
  COALESCE(p.category_name_en, 'unknown'),
  o.purchase_timestamp,
  CAST(o.purchase_timestamp AS DATE),
  o.status,
  oi.price,
  oi.freight_value,
  p.photos_qty,
  r.review_score,
  o.delivered_customer_at,
  o.estimated_delivery_at
FROM order_items oi
JOIN orders o
  ON o.dataset_id = oi.dataset_id AND o.order_id = oi.order_id
LEFT JOIN products p
  ON p.dataset_id = oi.dataset_id AND p.product_id = oi.product_id
LEFT JOIN review_by_order r
  ON r.dataset_id = oi.dataset_id AND r.order_id = oi.order_id
WHERE oi.dataset_id = :dataset_id
"""


INDEXES = [
    """
    CREATE INDEX IF NOT EXISTS ix_olist_fact_purchase
    ON olist_order_fact (dataset_id, purchase_timestamp)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_olist_fact_category_purchase
    ON olist_order_fact (
      dataset_id, category_name_en, purchase_timestamp
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_olist_fact_product_purchase
    ON olist_order_fact (dataset_id, product_id, purchase_timestamp)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_olist_fact_order
    ON olist_order_fact (dataset_id, order_id)
    """,
]


SNAPSHOT_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS olist_kpi_snapshot (
      dataset_id VARCHAR(80) NOT NULL,
      days INTEGER NOT NULL,
      period_start TIMESTAMP NOT NULL,
      period_end TIMESTAMP NOT NULL,
      current_gmv DOUBLE PRECISION NOT NULL,
      previous_gmv DOUBLE PRECISION NOT NULL,
      orders INTEGER NOT NULL,
      active_sellers INTEGER NOT NULL,
      active_products INTEGER NOT NULL,
      avg_review DOUBLE PRECISION NOT NULL,
      late_delivery_rate DOUBLE PRECISION NOT NULL,
      PRIMARY KEY (dataset_id, days)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS olist_category_snapshot (
      dataset_id VARCHAR(80) NOT NULL,
      days INTEGER NOT NULL,
      category VARCHAR(160) NOT NULL,
      current_gmv DOUBLE PRECISION NOT NULL,
      previous_gmv DOUBLE PRECISION NOT NULL,
      current_orders INTEGER NOT NULL,
      current_sellers INTEGER NOT NULL,
      current_freight DOUBLE PRECISION NOT NULL,
      avg_price DOUBLE PRECISION NOT NULL,
      avg_review DOUBLE PRECISION NOT NULL,
      growth_rate DOUBLE PRECISION NOT NULL,
      seller_density DOUBLE PRECISION NOT NULL,
      freight_ratio DOUBLE PRECISION NOT NULL,
      growth_score DOUBLE PRECISION NOT NULL,
      demand_score DOUBLE PRECISION NOT NULL,
      low_density_score DOUBLE PRECISION NOT NULL,
      review_score DOUBLE PRECISION NOT NULL,
      low_freight_score DOUBLE PRECISION NOT NULL,
      opportunity_score DOUBLE PRECISION NOT NULL,
      PRIMARY KEY (dataset_id, days, category)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS olist_product_snapshot (
      dataset_id VARCHAR(80) NOT NULL,
      days INTEGER NOT NULL,
      product_id VARCHAR(80) NOT NULL,
      category VARCHAR(160) NOT NULL,
      revenue DOUBLE PRECISION NOT NULL,
      orders INTEGER NOT NULL,
      sellers INTEGER NOT NULL,
      avg_price DOUBLE PRECISION NOT NULL,
      avg_freight DOUBLE PRECISION NOT NULL,
      avg_photos DOUBLE PRECISION NOT NULL,
      avg_review DOUBLE PRECISION NOT NULL,
      freight_ratio DOUBLE PRECISION NOT NULL,
      PRIMARY KEY (dataset_id, days, product_id, category)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS olist_daily_snapshot (
      dataset_id VARCHAR(80) NOT NULL,
      days INTEGER NOT NULL,
      metric_date DATE NOT NULL,
      gmv DOUBLE PRECISION NOT NULL,
      orders INTEGER NOT NULL,
      PRIMARY KEY (dataset_id, days, metric_date)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_olist_product_snapshot_category
    ON olist_product_snapshot (dataset_id, days, category, revenue DESC)
    """,
]


def _frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    clean = frame.astype(object).where(pd.notna(frame), None)
    return clean.to_dict("records")


def rebuild_order_fact(dataset_id: str) -> dict[str, int | float]:
    started = time.perf_counter()
    with engine.begin() as connection:
        connection.execute(text(CREATE_TABLE))
        connection.execute(
            text(
                "DELETE FROM olist_order_fact "
                "WHERE dataset_id = :dataset_id"
            ),
            {"dataset_id": dataset_id},
        )
        inserted = connection.execute(
            text(INSERT_ROWS),
            {"dataset_id": dataset_id},
        ).rowcount
        for statement in INDEXES:
            connection.execute(text(statement))
        connection.execute(text("ANALYZE olist_order_fact"))
    elapsed = time.perf_counter() - started
    return {
        "rows": int(inserted or 0),
        "seconds": round(elapsed, 3),
    }


def rebuild_snapshots(dataset_id: str) -> dict[str, int]:
    with Session(engine) as db:
        kpis = overall_kpis(
            db, dataset_id, days=90, prefer_snapshot=False
        )
        categories, _ = category_opportunities(
            db, dataset_id, days=90, prefer_snapshot=False
        )
        products, _ = product_opportunities(
            db,
            dataset_id,
            categories.head(3)["category"].tolist(),
            days=90,
            limit=50,
            prefer_snapshot=False,
        )
        trend = daily_trend(
            db, dataset_id, days=180, prefer_snapshot=False
        )

    with engine.begin() as connection:
        for statement in SNAPSHOT_TABLES:
            connection.execute(text(statement))
        targets = [
            "olist_kpi_snapshot",
            "olist_category_snapshot",
            "olist_product_snapshot",
            "olist_daily_snapshot",
        ]
        for table in targets:
            connection.execute(
                text(
                    f"DELETE FROM {table} "
                    "WHERE dataset_id = :dataset_id"
                ),
                {"dataset_id": dataset_id},
            )

        connection.execute(
            text(
                """
                INSERT INTO olist_kpi_snapshot (
                  dataset_id, days, period_start, period_end,
                  current_gmv, previous_gmv, orders, active_sellers,
                  active_products, avg_review, late_delivery_rate
                ) VALUES (
                  :dataset_id, :days, :period_start, :period_end,
                  :current_gmv, :previous_gmv, :orders, :active_sellers,
                  :active_products, :avg_review, :late_delivery_rate
                )
                """
            ),
            {
                "dataset_id": dataset_id,
                "days": 90,
                "period_start": datetime.fromisoformat(
                    kpis["period_start"]
                ),
                "period_end": datetime.fromisoformat(kpis["period_end"]),
                "current_gmv": kpis["gmv"],
                "previous_gmv": kpis["previous_gmv"],
                "orders": kpis["orders"],
                "active_sellers": kpis["active_sellers"],
                "active_products": kpis["active_products"],
                "avg_review": kpis["avg_review"],
                "late_delivery_rate": kpis["late_delivery_rate"],
            },
        )

        category_rows = []
        for row in _frame_records(categories):
            category_rows.append(
                {"dataset_id": dataset_id, "days": 90, **row}
            )
        connection.execute(
            text(
                """
                INSERT INTO olist_category_snapshot (
                  dataset_id, days, category, current_gmv, previous_gmv,
                  current_orders, current_sellers, current_freight,
                  avg_price, avg_review, growth_rate, seller_density,
                  freight_ratio, growth_score, demand_score,
                  low_density_score, review_score, low_freight_score,
                  opportunity_score
                ) VALUES (
                  :dataset_id, :days, :category, :current_gmv,
                  :previous_gmv, :current_orders, :current_sellers,
                  :current_freight, :avg_price, :avg_review,
                  :growth_rate, :seller_density, :freight_ratio,
                  :growth_score, :demand_score, :low_density_score,
                  :review_score, :low_freight_score, :opportunity_score
                )
                """
            ),
            category_rows,
        )

        product_rows = []
        for row in _frame_records(products):
            product_rows.append(
                {"dataset_id": dataset_id, "days": 90, **row}
            )
        connection.execute(
            text(
                """
                INSERT INTO olist_product_snapshot (
                  dataset_id, days, product_id, category, revenue, orders,
                  sellers, avg_price, avg_freight, avg_photos, avg_review,
                  freight_ratio
                ) VALUES (
                  :dataset_id, :days, :product_id, :category, :revenue,
                  :orders, :sellers, :avg_price, :avg_freight,
                  :avg_photos, :avg_review, :freight_ratio
                )
                """
            ),
            product_rows,
        )

        trend_rows = [
            {"dataset_id": dataset_id, "days": 180, **row}
            for row in _frame_records(trend)
        ]
        connection.execute(
            text(
                """
                INSERT INTO olist_daily_snapshot (
                  dataset_id, days, metric_date, gmv, orders
                ) VALUES (
                  :dataset_id, :days, :metric_date, :gmv, :orders
                )
                """
            ),
            trend_rows,
        )

    return {
        "kpis": 1,
        "categories": len(category_rows),
        "products": len(product_rows),
        "days": len(trend_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the denormalized Olist analytics fact table."
    )
    parser.add_argument("--dataset-id", default="olist-public")
    args = parser.parse_args()
    result = rebuild_order_fact(args.dataset_id)
    snapshots = rebuild_snapshots(args.dataset_id)
    print(
        f"Built olist_order_fact for {args.dataset_id}: "
        f"{result['rows']:,} rows in {result['seconds']:.2f}s; "
        f"snapshots: {snapshots}"
    )


if __name__ == "__main__":
    main()
