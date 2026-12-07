from __future__ import annotations

import io
import re
import uuid
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    Table,
    Text,
    or_,
    select,
)
from sqlalchemy.orm import Session

from app.db import engine
from app.limits import (
    MAX_TABLE_ROWS,
    MAX_UPLOAD_BYTES,
    MAX_ZIP_FILES,
    MAX_ZIP_UNCOMPRESSED_BYTES,
)
from app.models import Dataset, GenericDataset, GenericDatasetSnapshot
from app.services.serialization import json_safe


TABLE_NAME_RE = re.compile(r"^gd_[0-9a-f]{20}$")

SEMANTIC_PATTERNS = {
    "date": (
        "date",
        "datetime",
        "日期",
        "时间",
        "下单",
        "交易",
        "created",
        "updated",
        "purchase",
    ),
    "revenue": (
        "revenue",
        "sales",
        "gmv",
        "amount",
        "total",
        "销售额",
        "销售金额",
        "营业额",
        "交易额",
        "总额",
        "合计",
        "收入",
        "金额",
        "price",
        "单价",
    ),
    "cost": ("cost", "cogs", "成本", "采购成本"),
    "profit": ("profit", "grossincome", "利润"),
    "quantity": ("quantity", "qty", "数量", "销量", "件数"),
    "order_id": (
        "orderid",
        "order_no",
        "invoice",
        "订单号",
        "订单编号",
        "交易编号",
    ),
    "product": ("product", "sku", "item", "商品", "产品"),
    "category": (
        "category",
        "productline",
        "类目",
        "品类",
        "分类",
    ),
    "customer": ("customer", "客户", "用户", "会员"),
    "region": ("region", "province", "city", "state", "地区", "省份", "城市", "区域"),
    "channel": ("channel", "source", "segment", "渠道", "来源"),
    "status": ("status", "状态"),
}


class GenericDataError(ValueError):
    pass


def _normalized_name(value: Any) -> str:
    text = str(value).strip().lower()
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text)


def _read_csv(data: bytes) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin1"):
        try:
            return pd.read_csv(io.BytesIO(data), encoding=encoding)
        except Exception as exc:
            last_error = exc
    raise GenericDataError(f"CSV 读取失败：{last_error}")


def _read_file(filename: str, data: bytes) -> list[tuple[str, str | None, pd.DataFrame]]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return [(filename, None, _read_csv(data))]
    if suffix == ".xlsx":
        try:
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None)
        except Exception as exc:
            raise GenericDataError(f"Excel 读取失败：{exc}") from exc
        return [
            (filename, str(sheet), frame)
            for sheet, frame in sheets.items()
            if not frame.empty
        ]
    raise GenericDataError(f"暂不支持文件类型：{suffix}")


def parse_uploads(
    filename: str,
    content: bytes,
) -> list[tuple[str, str | None, pd.DataFrame]]:
    if len(content) > MAX_UPLOAD_BYTES:
        raise GenericDataError("上传文件不能超过 50 MB")
    suffix = Path(filename).suffix.lower()
    if suffix in {".csv", ".xlsx"}:
        return _read_file(filename, content)
    if suffix != ".zip":
        raise GenericDataError("仅支持 CSV、XLSX 或 ZIP")

    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise GenericDataError("上传文件不是有效 ZIP") from exc
    results = []
    total_size = 0
    with archive:
        members = [
            member
            for member in archive.infolist()
            if not member.is_dir()
            and Path(member.filename).suffix.lower() in {".csv", ".xlsx"}
        ]
        if len(members) > MAX_ZIP_FILES:
            raise GenericDataError("ZIP 内最多包含 20 个 CSV/XLSX 文件")
        for member in members:
            total_size += member.file_size
            if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise GenericDataError("ZIP 解压后不能超过 200 MB")
            safe_name = Path(member.filename).name
            results.extend(_read_file(safe_name, archive.read(member)))
    if not results:
        raise GenericDataError("ZIP 内没有可读取的 CSV/XLSX")
    return results


def _dedupe_headers(columns: list[Any]) -> list[str]:
    names = []
    counts: Counter[str] = Counter()
    for index, value in enumerate(columns):
        base = str(value).strip() if not pd.isna(value) else f"column_{index + 1}"
        base = base or f"column_{index + 1}"
        counts[base] += 1
        names.append(base if counts[base] == 1 else f"{base}_{counts[base]}")
    return names


def _looks_like_identifier(name: str) -> bool:
    normalized = _normalized_name(name)
    return any(
        token in normalized
        for token in ("id", "编号", "单号", "代码", "code", "sku")
    )


def _infer_column(series: pd.Series, original_name: str) -> tuple[str, pd.Series]:
    normalized_name = _normalized_name(original_name)
    text = series.astype("string").str.strip()
    non_null_text = text.dropna()
    if non_null_text.empty:
        return "text", text.fillna("")

    if any(token in normalized_name for token in SEMANTIC_PATTERNS["date"]):
        parsed = pd.to_datetime(text, errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.7:
            return "datetime", parsed

    if not _looks_like_identifier(original_name):
        numeric = pd.to_numeric(text, errors="coerce")
        if numeric.notna().mean() >= 0.85:
            return "numeric", numeric
        sample = non_null_text.head(100)
        parsed_dates = pd.to_datetime(sample, errors="coerce", format="mixed")
        if parsed_dates.notna().mean() >= 0.85:
            return "datetime", pd.to_datetime(
                text, errors="coerce", format="mixed"
            )

    normalized_values = set(non_null_text.str.lower().unique().tolist())
    if normalized_values <= {
        "true",
        "false",
        "yes",
        "no",
        "是",
        "否",
        "1",
        "0",
    } and len(normalized_values) <= 2:
        return "boolean", text.map(
            {
                "true": True,
                "yes": True,
                "是": True,
                "1": True,
                "false": False,
                "no": False,
                "否": False,
                "0": False,
            }
        )
    return "text", text


def prepare_frame(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    if frame.empty:
        raise GenericDataError("数据表为空")
    frame = frame.dropna(axis=0, how="all").copy()
    frame.columns = _dedupe_headers(frame.columns.tolist())
    frame = frame.loc[:, ~frame.isna().all(axis=0)]
    if frame.empty:
        raise GenericDataError("清洗后没有有效列")
    if len(frame) > MAX_TABLE_ROWS:
        raise GenericDataError(f"单表最多支持 {MAX_TABLE_ROWS:,} 行")

    prepared = pd.DataFrame(index=frame.index)
    profiles = []
    for index, original in enumerate(frame.columns):
        key = f"c_{index}"
        dtype, values = _infer_column(frame[original], str(original))
        prepared[key] = values
        profile: dict[str, Any] = {
            "key": key,
            "original": str(original),
            "dtype": dtype,
            "non_null": int(values.notna().sum()),
            "null_pct": round(float(values.isna().mean() * 100), 2),
            "unique": int(values.nunique(dropna=True)),
        }
        if dtype == "numeric":
            numeric = pd.to_numeric(values, errors="coerce")
            profile.update(
                {
                    "min": float(numeric.min()) if numeric.notna().any() else None,
                    "max": float(numeric.max()) if numeric.notna().any() else None,
                    "mean": float(numeric.mean()) if numeric.notna().any() else None,
                }
            )
        elif dtype == "datetime":
            dates = pd.to_datetime(values, errors="coerce")
            profile.update(
                {
                    "min": dates.min().isoformat() if dates.notna().any() else None,
                    "max": dates.max().isoformat() if dates.notna().any() else None,
                }
            )
        else:
            profile["examples"] = (
                values.dropna().astype(str).head(3).tolist()
            )
        profiles.append(profile)
    return prepared, json_safe(profiles)


def infer_mapping(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    mapping: dict[str, Any] = {}
    used: set[str] = set()
    for role, patterns in SEMANTIC_PATTERNS.items():
        for pattern in patterns:
            for profile in profiles:
                if profile["key"] in used:
                    continue
                normalized = _normalized_name(profile["original"])
                if role == "product" and any(
                    token in normalized
                    for token in ("productline", "category")
                ):
                    continue
                if pattern not in normalized:
                    continue
                mapping[role] = {
                    "column": profile["key"],
                    "original": profile["original"],
                    "confidence": 0.95,
                }
                used.add(profile["key"])
                break
            if role in mapping:
                break

    dates = [item for item in profiles if item["dtype"] == "datetime"]
    if "date" not in mapping and dates:
        item = dates[0]
        mapping["date"] = {
            "column": item["key"],
            "original": item["original"],
            "confidence": 0.7,
        }
    if "revenue" not in mapping:
        numeric = [
            item
            for item in profiles
            if item["dtype"] == "numeric" and item["key"] not in used
        ]
        if numeric:
            item = numeric[0]
            mapping["revenue"] = {
                "column": item["key"],
                "original": item["original"],
                "confidence": 0.55,
            }
    if "category" not in mapping:
        text_fields = [
            item
            for item in profiles
            if item["dtype"] == "text"
            and item["key"] not in used
            and 1 < item["unique"] <= 100
        ]
        if text_fields:
            item = text_fields[0]
            mapping["category"] = {
                "column": item["key"],
                "original": item["original"],
                "confidence": 0.55,
            }
    return mapping


def _sql_column(key: str, dtype: str) -> Column:
    if dtype == "numeric":
        return Column(key, Float, nullable=True)
    if dtype == "datetime":
        return Column(key, DateTime, nullable=True)
    if dtype == "boolean":
        return Column(key, Boolean, nullable=True)
    return Column(key, Text, nullable=True)


def _value_for_db(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, np.generic):
        return value.item()
    return value


def _create_dynamic_table(
    prepared: pd.DataFrame,
    profiles: list[dict[str, Any]],
    table_name: str,
) -> None:
    metadata = MetaData()
    table = Table(
        table_name,
        metadata,
        Column("row_id", Integer, primary_key=True, autoincrement=True),
        *[_sql_column(item["key"], item["dtype"]) for item in profiles],
    )
    table.create(bind=engine, checkfirst=False)
    try:
        with engine.begin() as connection:
            if connection.dialect.name == "postgresql":
                columns = [item["key"] for item in profiles]
                stream = io.StringIO()
                prepared.loc[:, columns].to_csv(
                    stream,
                    index=False,
                    header=False,
                    na_rep="",
                )
                quoted_table = (
                    connection.dialect.identifier_preparer.quote(
                        table_name
                    )
                )
                quoted_columns = ", ".join(
                    connection.dialect.identifier_preparer.quote(column)
                    for column in columns
                )
                dbapi_connection = (
                    connection.connection.driver_connection
                )
                with dbapi_connection.cursor() as cursor:
                    copy_sql = (
                        f"COPY {quoted_table} ({quoted_columns}) "
                        "FROM STDIN WITH (FORMAT CSV, NULL '')"
                    )
                    with cursor.copy(copy_sql) as copy:
                        copy.write(stream.getvalue())
            else:
                rows = [
                    {
                        key: _value_for_db(value)
                        for key, value in record.items()
                        if key != "row_id"
                    }
                    for record in prepared.to_dict("records")
                ]
                if rows:
                    connection.execute(table.insert(), rows)
    except Exception:
        table.drop(bind=engine, checkfirst=True)
        raise


def ingest_generic_upload(
    db: Session,
    filename: str,
    content: bytes,
    owner_token: str | None = None,
) -> list[GenericDataset]:
    parsed = parse_uploads(filename, content)
    results = []
    for file_name, sheet_name, frame in parsed:
        prepared, profiles = prepare_frame(frame)
        mapping = infer_mapping(profiles)
        dataset_id = f"generic-{uuid.uuid4()}"
        table_name = f"gd_{uuid.uuid4().hex[:20]}"
        _create_dynamic_table(prepared, profiles, table_name)
        duplicate_rows = int(prepared.duplicated().sum())
        null_cells = int(prepared.isna().sum().sum())
        quality = {
            "rows": len(prepared),
            "columns": len(profiles),
            "duplicate_rows": duplicate_rows,
            "null_cells": null_cells,
            "null_rate": round(
                null_cells / max(len(prepared) * len(profiles), 1) * 100,
                2,
            ),
            "mapping_confidence": {
                key: value["confidence"] for key, value in mapping.items()
            },
        }
        display_name = (
            f"{Path(file_name).stem} / {sheet_name}"
            if sheet_name
            else Path(file_name).stem
        )
        generic = GenericDataset(
            id=dataset_id,
            owner_token=owner_token,
            name=display_name[:240],
            source_file=filename,
            sheet_name=sheet_name,
            table_name=table_name,
            row_count=len(prepared),
            column_count=len(profiles),
            columns_json=profiles,
            mapping_json=mapping,
            quality_report=quality,
        )
        dataset = Dataset(
            id=dataset_id,
            name=display_name,
            source=f"Generic upload: {filename}",
            description="用户上传的通用商务数据表。",
            order_count=0,
            item_count=len(prepared),
            product_count=0,
            seller_count=0,
            start_date=None,
            end_date=None,
            quality_report=quality,
        )
        db.add(generic)
        db.add(dataset)
        db.commit()
        db.refresh(generic)
        try:
            from app.services.generic_analytics import (
                build_generic_snapshot,
            )

            payload = build_generic_snapshot(db, generic, prepared)
            db.add(
                GenericDatasetSnapshot(
                    dataset_id=generic.id,
                    payload_json=payload,
                )
            )
            db.commit()
        except Exception:
            db.rollback()
        results.append(generic)
    return results


def list_generic_datasets(
    db: Session,
    owner_token: str | None = None,
) -> list[GenericDataset]:
    return db.scalars(
        select(GenericDataset)
        .where(
            or_(
                GenericDataset.owner_token.is_(None),
                GenericDataset.owner_token == owner_token,
            )
        )
        .order_by(GenericDataset.created_at.desc())
    ).all()


def load_generic_frame(db: Session, dataset: GenericDataset) -> pd.DataFrame:
    if not TABLE_NAME_RE.fullmatch(dataset.table_name):
        raise GenericDataError("动态表名不合法")
    return pd.read_sql_table(dataset.table_name, db.connection())

