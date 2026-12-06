from __future__ import annotations

from app.db import SessionLocal, init_db
from app.services.analytics import (
    category_opportunities,
    overall_kpis,
    product_opportunities,
)
from app.services.ingestion import ingest_tables
from tests.olist_factory import sample_tables


def test_category_and_product_analysis() -> None:
    init_db()
    with SessionLocal() as db:
        ingest_tables(
            db,
            dataset_id="analytics-fixture",
            name="analytics",
            source="test",
            description="test",
            raw=sample_tables(days=42, orders_per_day=6),
        )
        kpis = overall_kpis(db, "analytics-fixture", days=30)
        assert kpis["gmv"] > 0
        assert kpis["orders"] > 0
        assert 0 <= kpis["late_delivery_rate"] <= 1

        categories, metadata = category_opportunities(
            db, "analytics-fixture", days=30
        )
        assert len(categories) >= 3
        assert "opportunity_score" in categories
        assert metadata["categories"] == 3

        products, sql = product_opportunities(
            db,
            "analytics-fixture",
            categories.head(2)["category"].tolist(),
            days=30,
        )
        assert len(products) >= 1
        assert "GROUP BY oi.product_id" in sql

