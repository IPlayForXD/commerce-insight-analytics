from __future__ import annotations

from app.db import SessionLocal, init_db
from app.services.ingestion import clean_olist_tables, ingest_tables
from tests.olist_factory import sample_tables


def test_clean_olist_tables_records_quality_issues() -> None:
    raw = sample_tables()
    raw["orders"] = raw["orders"][:-1]
    tables, quality = clean_olist_tables(raw)
    assert quality["orphan_order_items"] == 1
    assert quality["missing_product_categories"] == 1
    assert quality["quality_score"] < 100
    assert tables["products"]["category_name_en"].notna().all()


def test_ingest_tables_populates_relational_tables() -> None:
    init_db()
    with SessionLocal() as db:
        dataset = ingest_tables(
            db,
            dataset_id="fixture",
            name="fixture",
            source="test",
            description="test",
            raw=sample_tables(),
        )
        assert dataset.order_count == 63
        assert dataset.item_count == 63
        assert dataset.product_count == 3
        assert dataset.start_date.isoformat() == "2018-01-01"

