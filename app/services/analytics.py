from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.models import Dataset


@lru_cache(maxsize=16)
def _table_names(bind: Any) -> frozenset[str]:
    return frozenset(inspect(bind).get_table_names())


def _has_table(db: Session, table_name: str) -> bool:
    return table_name in _table_names(db.get_bind())


def _has_order_fact(db: Session) -> bool:
    return _has_table(db, "olist_order_fact")


def _date_value(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return datetime.fromisoformat(value).date()
    return value


def _iso_value(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _bounds(db: Session, dataset_id: str, days: int) -> dict[str, Any]:
    dialect = db.get_bind().dialect.name
    date_expression = (
        "date(purchase_timestamp)"
        if dialect == "sqlite"
        else "CAST(purchase_timestamp AS DATE)"
    )
    rows = db.execute(
        text(
            f"""
            SELECT {date_expression} AS order_date,
                   COUNT(*) AS order_count
            FROM orders
            WHERE dataset_id = :dataset_id
            GROUP BY {date_expression}
            ORDER BY order_date
            """
        ),
        {"dataset_id": dataset_id},
    ).mappings().all()
    if not rows:
        raise ValueError("数据集没有订单日期")
    counts = {
        _date_value(row["order_date"]): int(row["order_count"] or 0)
        for row in rows
    }
    ordered_dates = sorted(counts)
    selected_date = ordered_dates[-1]
    # Olist ends with a partially captured tail. Pick the latest consecutive
    # 14-day window whose latest week is at least 65% of the preceding week.
    for candidate in reversed(ordered_dates[-45:]):
        window = [
            candidate - timedelta(days=offset)
            for offset in range(13, -1, -1)
        ]
        if not all(day in counts for day in window):
            continue
        previous = sum(counts[day] for day in window[:7])
        latest = sum(counts[day] for day in window[7:])
        if previous > 0 and latest >= 0.65 * previous:
            selected_date = candidate
            break
    end_date = datetime.combine(selected_date, time.max)
    current_start = end_date - timedelta(days=days)
    previous_end = current_start - timedelta(microseconds=1)
    previous_start = previous_end - timedelta(days=days)
    return {
        "end_date": end_date,
        "current_start": current_start,
        "previous_start": previous_start,
        "previous_end": previous_end,
    }


def overall_kpis(
    db: Session,
    dataset_id: str,
    days: int = 90,
    *,
    prefer_snapshot: bool = True,
) -> dict[str, Any]:
    if (
        prefer_snapshot
        and _has_table(db, "olist_kpi_snapshot")
    ):
        snapshot = db.execute(
            text(
                """
                SELECT *
                FROM olist_kpi_snapshot
                WHERE dataset_id = :dataset_id AND days = :days
                """
            ),
            {"dataset_id": dataset_id, "days": days},
        ).mappings().one_or_none()
        if snapshot is not None:
            previous_gmv = float(snapshot["previous_gmv"] or 0)
            current_gmv = float(snapshot["current_gmv"] or 0)
            orders = int(snapshot["orders"] or 0)
            return {
                "gmv": current_gmv,
                "previous_gmv": previous_gmv,
                "growth_rate": (
                    current_gmv / previous_gmv - 1
                    if previous_gmv
                    else 0
                ),
                "orders": orders,
                "aov": current_gmv / orders if orders else 0,
                "active_sellers": int(snapshot["active_sellers"] or 0),
                "active_products": int(snapshot["active_products"] or 0),
                "avg_review": float(snapshot["avg_review"] or 0),
                "late_delivery_rate": float(
                    snapshot["late_delivery_rate"] or 0
                ),
                "days": days,
                "period_start": _iso_value(snapshot["period_start"]),
                "period_end": _iso_value(snapshot["period_end"]),
            }
    bounds = _bounds(db, dataset_id, days)
    if _has_order_fact(db):
        result = db.execute(
            text(
                """
                WITH scoped AS (
                  SELECT
                    order_id,
                    seller_id,
                    product_id,
                    price,
                    review_score,
                    delivered_customer_at,
                    estimated_delivery_at,
                    purchase_timestamp
                  FROM olist_order_fact
                  WHERE dataset_id = :dataset_id
                    AND status NOT IN ('canceled', 'unavailable')
                    AND purchase_timestamp >= :previous_start
                    AND purchase_timestamp <= :end_date
                ),
                current_orders AS (
                  SELECT
                    order_id,
                    MAX(review_score) AS review_score,
                    MAX(delivered_customer_at) AS delivered_customer_at,
                    MAX(estimated_delivery_at) AS estimated_delivery_at
                  FROM scoped
                  WHERE purchase_timestamp >= :current_start
                  GROUP BY order_id
                )
                SELECT
                  SUM(CASE WHEN purchase_timestamp >= :current_start
                           THEN price ELSE 0 END) AS current_gmv,
                  SUM(CASE WHEN purchase_timestamp < :current_start
                           THEN price ELSE 0 END) AS previous_gmv,
                  COUNT(DISTINCT CASE
                    WHEN purchase_timestamp >= :current_start
                    THEN order_id END) AS orders,
                  COUNT(DISTINCT CASE
                    WHEN purchase_timestamp >= :current_start
                    THEN seller_id END) AS active_sellers,
                  COUNT(DISTINCT CASE
                    WHEN purchase_timestamp >= :current_start
                    THEN product_id END) AS active_products,
                  (SELECT AVG(review_score)
                   FROM current_orders
                   WHERE review_score IS NOT NULL) AS avg_review,
                  (SELECT COUNT(*)
                   FROM current_orders
                   WHERE delivered_customer_at IS NOT NULL) AS delivered_orders,
                  (SELECT COUNT(*)
                   FROM current_orders
                   WHERE delivered_customer_at IS NOT NULL
                     AND delivered_customer_at > estimated_delivery_at)
                    AS late_orders
                FROM scoped
                """
            ),
            {"dataset_id": dataset_id, **bounds},
        ).mappings().one()
        review = result["avg_review"]
        delivery = result
    else:
        result = db.execute(
            text(
                """
                SELECT
                  SUM(CASE WHEN o.purchase_timestamp >= :current_start
                           THEN oi.price ELSE 0 END) AS current_gmv,
                  SUM(CASE WHEN o.purchase_timestamp < :current_start
                           THEN oi.price ELSE 0 END) AS previous_gmv,
                  COUNT(DISTINCT CASE
                    WHEN o.purchase_timestamp >= :current_start
                    THEN o.order_id END) AS orders,
                  COUNT(DISTINCT CASE
                    WHEN o.purchase_timestamp >= :current_start
                    THEN oi.seller_id END) AS active_sellers,
                  COUNT(DISTINCT CASE
                    WHEN o.purchase_timestamp >= :current_start
                    THEN oi.product_id END) AS active_products
                FROM order_items oi
                JOIN orders o
                  ON o.dataset_id = oi.dataset_id
                 AND o.order_id = oi.order_id
                WHERE oi.dataset_id = :dataset_id
                  AND o.status NOT IN ('canceled', 'unavailable')
                  AND o.purchase_timestamp >= :previous_start
                  AND o.purchase_timestamp <= :end_date
                """
            ),
            {"dataset_id": dataset_id, **bounds},
        ).mappings().one()
        review = db.execute(
            text(
                """
                SELECT AVG(r.score)
                FROM reviews r
                JOIN orders o
                  ON o.dataset_id = r.dataset_id
                 AND o.order_id = r.order_id
                WHERE r.dataset_id = :dataset_id
                  AND o.purchase_timestamp >= :current_start
                  AND o.purchase_timestamp <= :end_date
                """
            ),
            {"dataset_id": dataset_id, **bounds},
        ).scalar_one_or_none()
        delivery = db.execute(
            text(
                """
                SELECT
                  COUNT(CASE WHEN delivered_customer_at IS NOT NULL
                             AND delivered_customer_at >
                                 estimated_delivery_at
                             THEN 1 END) AS late_orders,
                  COUNT(CASE WHEN delivered_customer_at IS NOT NULL
                             THEN 1 END) AS delivered_orders
                FROM orders
                WHERE dataset_id = :dataset_id
                  AND purchase_timestamp >= :current_start
                  AND purchase_timestamp <= :end_date
                  AND status NOT IN ('canceled', 'unavailable')
                """
            ),
            {"dataset_id": dataset_id, **bounds},
        ).mappings().one()
    gmv = float(result["current_gmv"] or 0)
    previous_gmv = float(result["previous_gmv"] or 0)
    orders = int(result["orders"] or 0)
    late_orders = int(delivery["late_orders"] or 0)
    delivered = int(delivery["delivered_orders"] or 0)
    return {
        "gmv": gmv,
        "previous_gmv": previous_gmv,
        "growth_rate": gmv / previous_gmv - 1 if previous_gmv else 0,
        "orders": orders,
        "aov": gmv / orders if orders else 0,
        "active_sellers": int(result["active_sellers"] or 0),
        "active_products": int(result["active_products"] or 0),
        "avg_review": float(review) if review is not None else 0,
        "late_delivery_rate": late_orders / delivered if delivered else 0,
        "days": days,
        "period_start": bounds["current_start"].isoformat(),
        "period_end": bounds["end_date"].isoformat(),
    }


def category_opportunities(
    db: Session,
    dataset_id: str,
    days: int = 90,
    *,
    prefer_snapshot: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if (
        prefer_snapshot
        and _has_table(db, "olist_category_snapshot")
        and _has_table(db, "olist_kpi_snapshot")
    ):
        snapshot_sql = text(
            """
            SELECT
              category,
              current_gmv,
              previous_gmv,
              current_orders,
              current_sellers,
              current_freight,
              avg_price,
              avg_review,
              growth_rate,
              seller_density,
              freight_ratio,
              growth_score,
              demand_score,
              low_density_score,
              review_score,
              low_freight_score,
              opportunity_score
            FROM olist_category_snapshot
            WHERE dataset_id = :dataset_id AND days = :days
            ORDER BY opportunity_score DESC
            """
        )
        frame = pd.read_sql(
            snapshot_sql,
            db.connection(),
            params={"dataset_id": dataset_id, "days": days},
        )
        if not frame.empty:
            period = db.execute(
                text(
                    """
                    SELECT period_start, period_end
                    FROM olist_kpi_snapshot
                    WHERE dataset_id = :dataset_id AND days = :days
                    """
                ),
                {"dataset_id": dataset_id, "days": days},
            ).mappings().one()
            return frame, {
                "sql": str(snapshot_sql),
                "categories": len(frame),
                "days": days,
                "min_current_orders": 50,
                "period_start": _iso_value(period["period_start"]),
                "period_end": _iso_value(period["period_end"]),
            }
    bounds = _bounds(db, dataset_id, days)
    use_fact = _has_order_fact(db)
    if use_fact:
        sql = text(
            """
            WITH scoped AS (
              SELECT
                category_name_en AS category,
                order_id,
                seller_id,
                price,
                freight_value,
                review_score,
                purchase_timestamp
              FROM olist_order_fact
              WHERE dataset_id = :dataset_id
                AND status NOT IN ('canceled', 'unavailable')
                AND purchase_timestamp >= :previous_start
                AND purchase_timestamp <= :end_date
            ),
            category_metrics AS (
              SELECT
                category,
                SUM(CASE WHEN purchase_timestamp >= :current_start
                         THEN price ELSE 0 END) AS current_gmv,
                SUM(CASE WHEN purchase_timestamp < :current_start
                         THEN price ELSE 0 END) AS previous_gmv,
                COUNT(DISTINCT CASE
                  WHEN purchase_timestamp >= :current_start
                  THEN order_id END) AS current_orders,
                COUNT(DISTINCT CASE
                  WHEN purchase_timestamp >= :current_start
                  THEN seller_id END) AS current_sellers,
                SUM(CASE WHEN purchase_timestamp >= :current_start
                         THEN freight_value ELSE 0 END) AS current_freight,
                AVG(CASE WHEN purchase_timestamp >= :current_start
                         THEN price END) AS avg_price
              FROM scoped
              GROUP BY category
            ),
            category_reviews AS (
              SELECT category, AVG(review_score) AS avg_review
              FROM (
                SELECT DISTINCT category, order_id, review_score
                FROM scoped
                WHERE purchase_timestamp >= :current_start
                  AND review_score IS NOT NULL
              ) current_category_orders
              GROUP BY category
            )
            SELECT
              metrics.*,
              COALESCE(reviews.avg_review, 0) AS avg_review
            FROM category_metrics metrics
            LEFT JOIN category_reviews reviews
              ON reviews.category = metrics.category
            """
        )
        frame = pd.read_sql(
            sql,
            db.connection(),
            params={"dataset_id": dataset_id, **bounds},
        )
    else:
        sql = text(
            """
            SELECT
              p.category_name_en AS category,
              SUM(CASE WHEN o.purchase_timestamp >= :current_start
                       THEN oi.price ELSE 0 END) AS current_gmv,
              SUM(CASE WHEN o.purchase_timestamp < :current_start
                       THEN oi.price ELSE 0 END) AS previous_gmv,
              COUNT(DISTINCT CASE
                WHEN o.purchase_timestamp >= :current_start
                THEN o.order_id END) AS current_orders,
              COUNT(DISTINCT CASE
                WHEN o.purchase_timestamp >= :current_start
                THEN oi.seller_id END) AS current_sellers,
              SUM(CASE WHEN o.purchase_timestamp >= :current_start
                       THEN oi.freight_value ELSE 0 END) AS current_freight,
              AVG(CASE WHEN o.purchase_timestamp >= :current_start
                       THEN oi.price END) AS avg_price
            FROM order_items oi
            JOIN orders o
              ON o.dataset_id = oi.dataset_id
             AND o.order_id = oi.order_id
            JOIN products p
              ON p.dataset_id = oi.dataset_id
             AND p.product_id = oi.product_id
            WHERE oi.dataset_id = :dataset_id
              AND o.status NOT IN ('canceled', 'unavailable')
              AND o.purchase_timestamp >= :previous_start
              AND o.purchase_timestamp <= :end_date
            GROUP BY p.category_name_en
            """
        )
        frame = pd.read_sql(
            sql,
            db.connection(),
            params={"dataset_id": dataset_id, **bounds},
        )
    if frame.empty:
        return frame, {"sql": str(sql), "categories": 0, **bounds}
    if not use_fact:
        reviews = pd.read_sql(
            text(
                """
                WITH category_orders AS (
                  SELECT DISTINCT
                    p.category_name_en AS category,
                    o.order_id
                  FROM order_items oi
                  JOIN orders o
                    ON o.dataset_id = oi.dataset_id
                   AND o.order_id = oi.order_id
                  JOIN products p
                    ON p.dataset_id = oi.dataset_id
                   AND p.product_id = oi.product_id
                  WHERE oi.dataset_id = :dataset_id
                    AND o.status NOT IN ('canceled', 'unavailable')
                    AND o.purchase_timestamp >= :current_start
                    AND o.purchase_timestamp <= :end_date
                )
                SELECT co.category, AVG(r.score) AS avg_review
                FROM category_orders co
                JOIN reviews r
                  ON r.dataset_id = :dataset_id
                 AND r.order_id = co.order_id
                GROUP BY co.category
                """
            ),
            db.connection(),
            params={"dataset_id": dataset_id, **bounds},
        )
        frame = frame.merge(reviews, on="category", how="left")
        frame["avg_review"] = frame["avg_review"].fillna(0)
    # Exclude low-sample categories from business ranking and visualization.
    frame = frame[frame["current_orders"] >= 50].copy()
    if frame.empty:
        return frame, {
            "sql": str(sql),
            "categories": 0,
            "days": days,
            "min_current_orders": 50,
            **bounds,
        }
    frame["growth_rate"] = np.where(
        frame["previous_gmv"] > 0,
        frame["current_gmv"] / frame["previous_gmv"] - 1,
        0,
    )
    frame["seller_density"] = np.where(
        frame["current_orders"] > 0,
        frame["current_sellers"] / frame["current_orders"] * 100,
        0,
    )
    frame["freight_ratio"] = np.where(
        frame["current_gmv"] > 0,
        frame["current_freight"] / frame["current_gmv"],
        0,
    )
    frame["growth_score"] = frame["growth_rate"].rank(pct=True)
    frame["demand_score"] = frame["current_gmv"].rank(pct=True)
    frame["low_density_score"] = 1 - frame["seller_density"].rank(pct=True)
    frame["review_score"] = frame["avg_review"].rank(pct=True)
    frame["low_freight_score"] = 1 - frame["freight_ratio"].rank(pct=True)
    frame["opportunity_score"] = (
        0.35 * frame["growth_score"]
        + 0.30 * frame["demand_score"]
        + 0.15 * frame["low_density_score"]
        + 0.10 * frame["review_score"]
        + 0.10 * frame["low_freight_score"]
    ).round(4)
    frame = frame.sort_values(
        "opportunity_score", ascending=False
    ).reset_index(drop=True)
    return frame, {
        "sql": str(sql),
        "categories": len(frame),
        "days": days,
        "min_current_orders": 50,
        "period_start": bounds["current_start"].isoformat(),
        "period_end": bounds["end_date"].isoformat(),
    }


def product_opportunities(
    db: Session,
    dataset_id: str,
    categories: list[str],
    days: int = 90,
    limit: int = 12,
    *,
    prefer_snapshot: bool = True,
) -> tuple[pd.DataFrame, str]:
    if not categories:
        return pd.DataFrame(), ""
    placeholders = ", ".join(
        f":category_{index}" for index in range(len(categories))
    )
    if prefer_snapshot and _has_table(db, "olist_product_snapshot"):
        sql = text(
            f"""
            SELECT
              product_id,
              category,
              revenue,
              orders,
              sellers,
              avg_price,
              avg_freight,
              avg_photos,
              avg_review,
              freight_ratio
            FROM olist_product_snapshot
            WHERE dataset_id = :dataset_id
              AND days = :days
              AND category IN ({placeholders})
            ORDER BY revenue DESC
            LIMIT {int(limit)}
            """
        )
        params = {
            "dataset_id": dataset_id,
            "days": days,
            **{
                f"category_{index}": category
                for index, category in enumerate(categories)
            },
        }
        frame = pd.read_sql(sql, db.connection(), params=params)
        if not frame.empty:
            return frame, str(sql)
    bounds = _bounds(db, dataset_id, days)
    if _has_order_fact(db):
        sql = text(
            f"""
            SELECT
              product_id,
              category_name_en AS category,
              SUM(price) AS revenue,
              COUNT(DISTINCT order_id) AS orders,
              COUNT(DISTINCT seller_id) AS sellers,
              AVG(price) AS avg_price,
              AVG(freight_value) AS avg_freight,
              AVG(photos_qty) AS avg_photos,
              AVG(review_score) AS avg_review
            FROM olist_order_fact
            WHERE dataset_id = :dataset_id
              AND status NOT IN ('canceled', 'unavailable')
              AND purchase_timestamp >= :current_start
              AND purchase_timestamp <= :end_date
              AND category_name_en IN ({placeholders})
            GROUP BY product_id, category_name_en
            ORDER BY revenue DESC
            LIMIT {int(limit)}
            """
        )
    else:
        sql = text(
            f"""
            SELECT
              oi.product_id,
              p.category_name_en AS category,
              SUM(oi.price) AS revenue,
              COUNT(DISTINCT oi.order_id) AS orders,
              COUNT(DISTINCT oi.seller_id) AS sellers,
              AVG(oi.price) AS avg_price,
              AVG(oi.freight_value) AS avg_freight,
              AVG(p.photos_qty) AS avg_photos,
              AVG(pn.review_score) AS avg_review
            FROM order_items oi
            JOIN orders o
              ON o.dataset_id = oi.dataset_id
             AND o.order_id = oi.order_id
            JOIN products p
              ON p.dataset_id = oi.dataset_id
             AND p.product_id = oi.product_id
            LEFT JOIN (
              SELECT order_id, AVG(score) AS review_score
              FROM reviews
              WHERE dataset_id = :dataset_id
              GROUP BY order_id
            ) pn ON pn.order_id = oi.order_id
            WHERE oi.dataset_id = :dataset_id
              AND o.status NOT IN ('canceled', 'unavailable')
              AND o.purchase_timestamp >= :current_start
              AND o.purchase_timestamp <= :end_date
              AND p.category_name_en IN ({placeholders})
            GROUP BY oi.product_id, p.category_name_en
            ORDER BY revenue DESC
            LIMIT {int(limit)}
            """
        )
    params = {
        "dataset_id": dataset_id,
        **bounds,
        **{
            f"category_{index}": category
            for index, category in enumerate(categories)
        },
    }
    frame = pd.read_sql(sql, db.connection(), params=params)
    if not frame.empty:
        frame["avg_review"] = frame["avg_review"].fillna(0)
        frame["freight_ratio"] = np.where(
            frame["revenue"] > 0,
            frame["avg_freight"] / frame["avg_price"].clip(lower=0.01),
            0,
        )
    return frame, str(sql)


def daily_trend(
    db: Session,
    dataset_id: str,
    days: int = 180,
    *,
    prefer_snapshot: bool = True,
) -> pd.DataFrame:
    if prefer_snapshot and _has_table(db, "olist_daily_snapshot"):
        sql = text(
            """
            SELECT metric_date, gmv, orders
            FROM olist_daily_snapshot
            WHERE dataset_id = :dataset_id AND days = :days
            ORDER BY metric_date
            """
        )
        frame = pd.read_sql(
            sql,
            db.connection(),
            params={"dataset_id": dataset_id, "days": days},
        )
        if not frame.empty:
            frame["metric_date"] = pd.to_datetime(frame["metric_date"])
            return frame
    bounds = _bounds(db, dataset_id, days)
    if _has_order_fact(db):
        sql = text(
            """
            SELECT
              purchase_date AS metric_date,
              SUM(price) AS gmv,
              COUNT(DISTINCT order_id) AS orders
            FROM olist_order_fact
            WHERE dataset_id = :dataset_id
              AND status NOT IN ('canceled', 'unavailable')
              AND purchase_timestamp >= :current_start
              AND purchase_timestamp <= :end_date
            GROUP BY purchase_date
            ORDER BY purchase_date
            """
        )
    else:
        sql = text(
            """
            SELECT
              CAST(o.purchase_timestamp AS DATE) AS metric_date,
              SUM(oi.price) AS gmv,
              COUNT(DISTINCT o.order_id) AS orders
            FROM order_items oi
            JOIN orders o
              ON o.dataset_id = oi.dataset_id
             AND o.order_id = oi.order_id
            WHERE oi.dataset_id = :dataset_id
              AND o.status NOT IN ('canceled', 'unavailable')
              AND o.purchase_timestamp >= :current_start
              AND o.purchase_timestamp <= :end_date
            GROUP BY CAST(o.purchase_timestamp AS DATE)
            ORDER BY metric_date
            """
        )
    frame = pd.read_sql(
        sql,
        db.connection(),
        params={"dataset_id": dataset_id, **bounds},
    )
    if not frame.empty:
        frame["metric_date"] = pd.to_datetime(frame["metric_date"])
    return frame


def dataset_profile(db: Session, dataset: Dataset) -> dict[str, Any]:
    counts = db.execute(
        text(
            """
            SELECT
              (SELECT COUNT(*) FROM orders WHERE dataset_id = :id) AS orders,
              (SELECT COUNT(*) FROM order_items WHERE dataset_id = :id) AS items,
              (SELECT COUNT(*) FROM customers WHERE dataset_id = :id) AS customers,
              (SELECT COUNT(*) FROM products WHERE dataset_id = :id) AS products,
              (SELECT COUNT(*) FROM sellers WHERE dataset_id = :id) AS sellers,
              (SELECT COUNT(*) FROM payments WHERE dataset_id = :id) AS payments,
              (SELECT COUNT(*) FROM reviews WHERE dataset_id = :id) AS reviews
            """
        ),
        {"id": dataset.id},
    ).mappings().one()
    return {
        "dataset_id": dataset.id,
        "name": dataset.name,
        "source": dataset.source,
        "start_date": dataset.start_date.isoformat() if dataset.start_date else None,
        "end_date": dataset.end_date.isoformat() if dataset.end_date else None,
        "quality": dataset.quality_report,
        **{key: int(value or 0) for key, value in counts.items()},
    }

