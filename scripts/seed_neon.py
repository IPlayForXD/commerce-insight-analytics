from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app.config import normalize_database_url  # noqa: E402
from app.models import (  # noqa: E402
    CategoryTranslation,
    Customer,
    Order,
    OrderItem,
    Payment,
    Product,
    Review,
    Seller,
)
from app.services.ingestion import (  # noqa: E402
    _mappings,
    _read_bundle,
    clean_olist_tables,
)


TABLE_SPECS = [
    (
        "customers",
        Customer,
        {"customer_zip_code_prefix": "zip_code_prefix"},
    ),
    (
        "orders",
        Order,
        {
            "order_purchase_timestamp": "purchase_timestamp",
            "order_approved_at": "approved_at",
            "order_delivered_carrier_date": "delivered_carrier_at",
            "order_delivered_customer_date": "delivered_customer_at",
            "order_estimated_delivery_date": "estimated_delivery_at",
            "order_status": "status",
        },
    ),
    (
        "items",
        OrderItem,
        {"shipping_limit_date": "shipping_limit_at"},
    ),
    (
        "payments",
        Payment,
        {
            "payment_installments": "installments",
            "payment_value": "value",
        },
    ),
    (
        "reviews",
        Review,
        {
            "review_score": "score",
            "review_comment_title": "comment_title",
            "review_comment_message": "comment_message",
            "review_creation_date": "creation_at",
            "review_answer_timestamp": "answer_at",
        },
    ),
    (
        "products",
        Product,
        {
            "product_category_name": "category_name",
            "product_name_lenght": "name_length",
            "product_description_lenght": "description_length",
            "product_photos_qty": "photos_qty",
            "product_weight_g": "weight_g",
            "product_length_cm": "length_cm",
            "product_height_cm": "height_cm",
            "product_width_cm": "width_cm",
        },
    ),
    (
        "sellers",
        Seller,
        {"seller_zip_code_prefix": "zip_code_prefix"},
    ),
    (
        "translations",
        CategoryTranslation,
        {
            "product_category_name": "category_name",
            "product_category_name_english": "category_name_en",
        },
    ),
]


def direct_dsn() -> str:
    value = os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL", "")
    return normalize_database_url(value).replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )


def copy_rows(
    cursor: psycopg.Cursor,
    table_name: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    dataset_id: str,
) -> None:
    all_columns = ["dataset_id"] + columns
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table_name),
        sql.SQL(", ").join(sql.Identifier(column) for column in all_columns),
    )
    with cursor.copy(statement) as copy:
        for row in rows:
            copy.write_row([dataset_id] + [row.get(column) for column in columns])


def main() -> None:
    raw = _read_bundle(ROOT / "data" / "raw" / "olist")
    tables, quality = clean_olist_tables(raw)
    dataset_id = "olist-public"
    orders = tables["orders"]
    items = tables["items"]
    with psycopg.connect(direct_dsn()) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM agent_tool_calls
                WHERE run_id IN (SELECT id FROM agent_runs WHERE dataset_id = %s)
                """,
                (dataset_id,),
            )
            cursor.execute(
                "DELETE FROM artifacts WHERE run_id IN "
                "(SELECT id FROM agent_runs WHERE dataset_id = %s)",
                (dataset_id,),
            )
            cursor.execute(
                "DELETE FROM agent_runs WHERE dataset_id = %s", (dataset_id,)
            )
            for _, model, _ in TABLE_SPECS:
                cursor.execute(
                    sql.SQL("DELETE FROM {} WHERE dataset_id = %s").format(
                        sql.Identifier(model.__tablename__)
                    ),
                    (dataset_id,),
                )
            cursor.execute("DELETE FROM datasets WHERE id = %s", (dataset_id,))
            cursor.execute(
                """
                INSERT INTO datasets (
                  id, name, source, description, order_count, item_count,
                  product_count, seller_count, start_date, end_date,
                  quality_report, created_at
                ) VALUES (
                  %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    dataset_id,
                    "Olist 公开电商经营数据",
                    "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
                    "Brazilian E-Commerce Public Dataset by Olist，仅用于非商业作品集。",
                    len(orders),
                    len(items),
                    tables["products"]["product_id"].nunique(),
                    tables["sellers"]["seller_id"].nunique(),
                    orders["order_purchase_timestamp"].min().date(),
                    orders["order_purchase_timestamp"].max().date(),
                    Jsonb(quality),
                    datetime.now(timezone.utc),
                ),
            )
            for key, model, rename in TABLE_SPECS:
                mappings = _mappings(tables[key], rename)
                columns = [
                    column.name
                    for column in model.__table__.columns
                    if column.name not in {"id", "dataset_id"}
                ]
                copy_rows(cursor, model.__tablename__, columns, mappings, dataset_id)
                print(f"copied {len(mappings):,} rows to {model.__tablename__}")
        connection.commit()
    print(
        {
            "dataset": dataset_id,
            "orders": len(orders),
            "items": len(items),
            "quality": quality["quality_score"],
        }
    )


if __name__ == "__main__":
    main()

