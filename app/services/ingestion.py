from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.limits import MAX_UPLOAD_BYTES, MAX_ZIP_UNCOMPRESSED_BYTES
from app.models import (
    CategoryTranslation,
    Customer,
    Dataset,
    DatasetOwner,
    Order,
    OrderItem,
    Payment,
    Product,
    Review,
    Seller,
)


OLIST_FILES = {
    "orders": "olist_orders_dataset.csv",
    "items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "customers": "olist_customers_dataset.csv",
    "translations": "product_category_name_translation.csv",
}


class DataValidationError(ValueError):
    pass


def _read_bundle(root: Path) -> dict[str, pd.DataFrame]:
    missing = [name for name in OLIST_FILES.values() if not (root / name).is_file()]
    if missing:
        raise DataValidationError("缺少 Olist 文件：" + ", ".join(missing))
    return {
        key: pd.read_csv(root / filename)
        for key, filename in OLIST_FILES.items()
    }


def clean_olist_tables(
    raw: dict[str, pd.DataFrame],
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    tables = {key: value.copy() for key, value in raw.items()}
    orders = tables["orders"]
    items = tables["items"]
    payments = tables["payments"]
    reviews = tables["reviews"]
    products = tables["products"]

    source_rows = {key: len(value) for key, value in tables.items()}
    order_duplicates = int(orders.duplicated("order_id").sum())
    orders = orders.drop_duplicates("order_id", keep="last")

    for column in (
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ):
        orders[column] = pd.to_datetime(orders[column], errors="coerce")
    invalid_orders = int(
        (
            orders["order_id"].isna()
            | orders["order_purchase_timestamp"].isna()
        ).sum()
    )
    orders = orders.dropna(subset=["order_id", "order_purchase_timestamp"])
    orders = orders[
        orders["order_purchase_timestamp"].dt.year.between(2010, 2100)
    ]
    tables["orders"] = orders

    items = items.drop_duplicates(["order_id", "order_item_id"], keep="last")
    items["shipping_limit_date"] = pd.to_datetime(
        items["shipping_limit_date"], errors="coerce"
    )
    for column in ("price", "freight_value"):
        items[column] = pd.to_numeric(items[column], errors="coerce").fillna(0)
    negative_prices = int((items["price"] < 0).sum())
    items.loc[items["price"] < 0, "price"] = 0
    items.loc[items["freight_value"] < 0, "freight_value"] = 0
    orphan_order_items = int(
        (~items["order_id"].isin(orders["order_id"])).sum()
    )
    items = items[items["order_id"].isin(orders["order_id"])]
    tables["items"] = items

    payments["payment_value"] = pd.to_numeric(
        payments["payment_value"], errors="coerce"
    ).fillna(0)
    payments["payment_installments"] = (
        pd.to_numeric(payments["payment_installments"], errors="coerce")
        .fillna(1)
        .clip(lower=1)
        .round()
        .astype(int)
    )
    payments = payments[payments["order_id"].isin(orders["order_id"])]
    tables["payments"] = payments

    reviews["review_score"] = pd.to_numeric(
        reviews["review_score"], errors="coerce"
    ).clip(1, 5)
    reviews = reviews.dropna(subset=["review_score"])
    reviews["review_score"] = reviews["review_score"].round().astype(int)
    reviews["review_creation_date"] = pd.to_datetime(
        reviews["review_creation_date"], errors="coerce"
    )
    reviews["review_answer_timestamp"] = pd.to_datetime(
        reviews["review_answer_timestamp"], errors="coerce"
    )
    duplicate_reviews = int(reviews.duplicated("review_id").sum())
    tables["reviews"] = reviews[reviews["order_id"].isin(orders["order_id"])]

    missing_category = int(products["product_category_name"].isna().sum())
    products["product_category_name"] = products[
        "product_category_name"
    ].fillna("unknown")
    translations = tables["translations"].drop_duplicates(
        "product_category_name", keep="last"
    )
    tables["translations"] = translations
    translation = translations.set_index("product_category_name")[
        "product_category_name_english"
    ]
    products["category_name_en"] = (
        products["product_category_name"]
        .map(translation)
        .fillna(products["product_category_name"])
        .fillna("unknown")
    )
    for column in (
        "product_name_lenght",
        "product_description_lenght",
        "product_photos_qty",
        "product_weight_g",
        "product_length_cm",
        "product_height_cm",
        "product_width_cm",
    ):
        products[column] = (
            pd.to_numeric(products[column], errors="coerce")
            .round()
            .astype("Int64")
        )
    products = products.drop_duplicates("product_id", keep="last")
    tables["products"] = products

    orphan_products = int(
        (~items["product_id"].isin(products["product_id"])).sum()
    )
    orphan_sellers = int(
        (~items["seller_id"].isin(tables["sellers"]["seller_id"])).sum()
    )
    issue_count = (
        invalid_orders
        + order_duplicates
        + orphan_order_items
        + orphan_products
        + orphan_sellers
        + missing_category
        + duplicate_reviews
    )
    total_rows = sum(source_rows.values())
    quality = {
        "source_rows": source_rows,
        "invalid_orders": invalid_orders,
        "duplicate_orders": order_duplicates,
        "negative_prices": negative_prices,
        "orphan_order_items": orphan_order_items,
        "orphan_product_references": orphan_products,
        "orphan_seller_references": orphan_sellers,
        "missing_product_categories": missing_category,
        "duplicate_review_ids": duplicate_reviews,
        "clean_orders": len(orders),
        "clean_order_items": len(items),
        "quality_score": round(
            max(0.0, 100 - issue_count / max(total_rows, 1) * 100),
            2,
        ),
    }
    return tables, quality


def _python_value(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, np.generic):
        return value.item()
    return value


def _mappings(
    frame: pd.DataFrame,
    rename: dict[str, str],
) -> list[dict[str, Any]]:
    result = []
    for record in frame.rename(columns=rename).to_dict("records"):
        result.append(
            {key: _python_value(value) for key, value in record.items()}
        )
    return result


def _delete_dataset_rows(db: Session, dataset_id: str) -> None:
    for model in (
        CategoryTranslation,
        Customer,
        Order,
        OrderItem,
        Payment,
        Review,
        Product,
        Seller,
    ):
        db.execute(delete(model).where(model.dataset_id == dataset_id))
    existing = db.get(Dataset, dataset_id)
    if existing:
        db.delete(existing)
        db.flush()


def ingest_tables(
    db: Session,
    *,
    dataset_id: str,
    name: str,
    source: str,
    description: str,
    raw: dict[str, pd.DataFrame],
) -> Dataset:
    tables, quality = clean_olist_tables(raw)
    _delete_dataset_rows(db, dataset_id)
    orders = tables["orders"]
    items = tables["items"]
    dataset = Dataset(
        id=dataset_id,
        name=name,
        source=source,
        description=description,
        order_count=len(orders),
        item_count=len(items),
        product_count=tables["products"]["product_id"].nunique(),
        seller_count=tables["sellers"]["seller_id"].nunique(),
        start_date=orders["order_purchase_timestamp"].min().date(),
        end_date=orders["order_purchase_timestamp"].max().date(),
        quality_report=quality,
    )
    db.add(dataset)
    db.flush()

    table_specs = [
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
    for key, model, rename in table_specs:
        mappings = _mappings(tables[key], rename)
        for item in mappings:
            item["dataset_id"] = dataset_id
        db.bulk_insert_mappings(model, mappings)
    db.commit()
    db.refresh(dataset)
    return dataset


def seed_demo_dataset(db: Session) -> Dataset:
    existing = db.get(Dataset, "olist-public")
    if existing:
        return existing
    raw = _read_bundle(settings.raw_dir / "olist")
    return ingest_tables(
        db,
        dataset_id="olist-public",
        name="Olist 公开电商经营数据",
        source="https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
        description=(
            "Brazilian E-Commerce Public Dataset by Olist，"
            "约 10 万订单的多表公开数据，仅用于非商业作品集展示。"
        ),
        raw=raw,
    )


def ingest_uploaded_zip(
    db: Session,
    filename: str,
    content: bytes,
    owner_token: str,
) -> Dataset:
    if len(content) > MAX_UPLOAD_BYTES:
        raise DataValidationError("上传文件不能超过 50 MB")
    upload_id = f"upload-{uuid.uuid4().hex[:10]}"
    upload_dir = settings.uploads_dir / upload_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            total_size = 0
            for member in archive.infolist():
                total_size += member.file_size
                if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise DataValidationError(
                        "ZIP 解压后不能超过 200 MB"
                    )
                name = Path(member.filename).name
                if name in OLIST_FILES.values():
                    (upload_dir / name).write_bytes(archive.read(member))
    except zipfile.BadZipFile as exc:
        raise DataValidationError("上传文件不是有效 ZIP") from exc
    raw = _read_bundle(upload_dir)
    dataset = ingest_tables(
        db,
        dataset_id=upload_id,
        name=Path(filename).stem[:150],
        source=f"Uploaded Olist ZIP: {filename}",
        description="用户上传的标准 Olist CSV 数据包。",
        raw=raw,
    )
    db.add(
        DatasetOwner(
            dataset_id=dataset.id,
            owner_token=owner_token,
        )
    )
    db.commit()
    return dataset


def list_datasets(db: Session) -> list[Dataset]:
    return db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()

