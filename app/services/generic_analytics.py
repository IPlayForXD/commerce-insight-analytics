from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models import GenericDataset
from app.services.generic_ingestion import load_generic_frame
from app.services.serialization import json_safe, records


def _mapped_column(
    dataset: GenericDataset,
    role: str,
) -> tuple[str, str] | None:
    item = (dataset.mapping_json or {}).get(role)
    if not item:
        return None
    return item["column"], item["original"]


def _measure_column(dataset: GenericDataset, frame: pd.DataFrame) -> tuple[str, str]:
    for role in ("revenue", "profit"):
        mapped = _mapped_column(dataset, role)
        if mapped and mapped[0] in frame:
            return mapped
    for profile in dataset.columns_json or []:
        if profile["dtype"] == "numeric" and profile["key"] in frame:
            return profile["key"], profile["original"]
    raise ValueError("没有可用于分析的数值字段")


def generic_overview(
    db: Session,
    dataset: GenericDataset,
    frame: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any], dict[str, Any]]:
    if frame is None:
        frame = load_generic_frame(db, dataset)
    frame = frame.drop(columns=["row_id"], errors="ignore").copy()
    measure_key, measure_name = _measure_column(dataset, frame)
    measure = pd.to_numeric(frame[measure_key], errors="coerce")
    date_mapped = _mapped_column(dataset, "date")
    dates = None
    if date_mapped and date_mapped[0] in frame:
        dates = pd.to_datetime(frame[date_mapped[0]], errors="coerce")

    mapping = dataset.mapping_json or {}
    dimensions = []
    for role in ("category", "product", "region", "channel", "customer"):
        item = mapping.get(role)
        if item and item["column"] in frame:
            dimensions.append(
                {
                    "role": role,
                    "column": item["column"],
                    "original": item["original"],
                }
            )

    date_range = None
    if dates is not None and dates.notna().any():
        date_range = {
            "start": dates.min().isoformat(),
            "end": dates.max().isoformat(),
        }
    numeric_profiles = [
        item for item in dataset.columns_json or [] if item["dtype"] == "numeric"
    ]
    quality = dataset.quality_report or {}
    q1 = measure.quantile(0.25)
    q3 = measure.quantile(0.75)
    iqr = q3 - q1
    outlier_count = int(
        ((measure < q1 - 1.5 * iqr) | (measure > q3 + 1.5 * iqr)).sum()
    ) if iqr > 0 else 0

    kpis = {
        "mode": "generic",
        "rows": len(frame),
        "columns": len(frame.columns),
        "measure_name": measure_name,
        "measure_sum": float(measure.sum()),
        "measure_mean": float(measure.mean()),
        "null_rate": float(quality.get("null_rate") or 0),
        "duplicate_rows": int(quality.get("duplicate_rows") or 0),
        "outlier_rows": outlier_count,
        "dimension_count": len(dimensions),
        "date_range": date_range,
    }
    column_frame = pd.DataFrame(dataset.columns_json or [])
    return frame, column_frame, mapping, kpis


def build_generic_snapshot(
    db: Session,
    dataset: GenericDataset,
    frame: pd.DataFrame,
) -> dict[str, Any]:
    overview_frame, columns, mapping, kpis = generic_overview(
        db, dataset, frame=frame
    )
    trend, trend_summary = generic_trend(dataset, overview_frame)
    breakdown, dimensions = generic_breakdown(
        dataset, overview_frame
    )
    return json_safe(
        {
            "columns": records(columns),
            "mapping": mapping,
            "kpis": kpis,
            "trend": records(trend),
            "trend_summary": trend_summary,
            "breakdown": records(breakdown),
            "dimensions": dimensions,
        }
    )


def generic_trend(
    dataset: GenericDataset,
    frame: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    date_mapped = _mapped_column(dataset, "date")
    if not date_mapped or date_mapped[0] not in frame:
        return pd.DataFrame(), {}
    measure_key, measure_name = _measure_column(dataset, frame)
    working = pd.DataFrame(
        {
            "metric_date": pd.to_datetime(frame[date_mapped[0]], errors="coerce"),
            "measure": pd.to_numeric(frame[measure_key], errors="coerce"),
        }
    ).dropna(subset=["metric_date", "measure"])
    if working.empty:
        return pd.DataFrame(), {}
    working["month"] = working["metric_date"].dt.to_period("M").dt.to_timestamp()
    trend = (
        working.groupby("month", as_index=False)["measure"]
        .sum()
        .rename(columns={"month": "metric_date", "measure": measure_key})
    )
    if len(trend) >= 2:
        current = float(trend.iloc[-1][measure_key])
        previous = float(trend.iloc[-2][measure_key])
        growth = current / previous - 1 if previous else 0
    else:
        current = previous = growth = 0
    return trend, {
        "measure_name": measure_name,
        "latest_month_value": current,
        "previous_month_value": previous,
        "latest_month_growth": growth,
    }


def generic_breakdown(
    dataset: GenericDataset,
    frame: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str]]:
    measure_key, measure_name = _measure_column(dataset, frame)
    working = frame.copy()
    working["__measure__"] = pd.to_numeric(
        working[measure_key], errors="coerce"
    )
    rows = []
    dimensions = []
    for role in ("category", "product", "region", "channel", "customer"):
        mapped = _mapped_column(dataset, role)
        if not mapped or mapped[0] not in working:
            continue
        column, original = mapped
        dimensions.append(original)
        grouped = (
            working.dropna(subset=["__measure__"])
            .groupby(column, dropna=False)
            .agg(records=("__measure__", "size"), measure_sum=("__measure__", "sum"))
            .reset_index()
            .sort_values("measure_sum", ascending=False)
            .head(15)
        )
        total = float(grouped["measure_sum"].sum())
        grouped["share"] = (
            grouped["measure_sum"] / total if total else 0
        ).round(4)
        grouped.insert(0, "dimension", original)
        grouped.rename(
            columns={column: "group_value", "measure_sum": measure_name},
            inplace=True,
        )
        rows.extend(records(grouped))
    return pd.DataFrame(rows), dimensions

