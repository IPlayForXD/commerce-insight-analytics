from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import SessionLocal
from app.services.analytics import (
    category_opportunities,
    daily_trend,
    overall_kpis,
    product_opportunities,
)


def timed(name: str, operation: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    result = operation()
    elapsed = time.perf_counter() - started
    print(f"{name:<20} {elapsed:>7.2f}s")
    return result, elapsed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark read-only Olist analytics queries."
    )
    parser.add_argument("--dataset-id", default="olist-public")
    args = parser.parse_args()

    with SessionLocal() as db:
        (categories, _), _ = timed(
            "category analysis",
            lambda: category_opportunities(db, args.dataset_id),
        )
        timed(
            "overall KPIs",
            lambda: overall_kpis(db, args.dataset_id),
        )
        top_categories = categories.head(3)["category"].tolist()
        timed(
            "product ranking",
            lambda: product_opportunities(
                db, args.dataset_id, top_categories
            ),
        )
        timed(
            "daily trend",
            lambda: daily_trend(db, args.dataset_id),
        )


if __name__ == "__main__":
    main()
