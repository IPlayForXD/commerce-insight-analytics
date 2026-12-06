from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import engine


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


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the denormalized Olist analytics fact table."
    )
    parser.add_argument("--dataset-id", default="olist-public")
    args = parser.parse_args()
    result = rebuild_order_fact(args.dataset_id)
    print(
        f"Built olist_order_fact for {args.dataset_id}: "
        f"{result['rows']:,} rows in {result['seconds']:.2f}s"
    )


if __name__ == "__main__":
    main()
