from __future__ import annotations

from contextlib import asynccontextmanager
import io
from pathlib import Path
from typing import Any
import zipfile

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent.service import CommerceAgentService
from app.agent.generic_service import GenericAgentService
from app.config import settings
from app.db import get_db, init_db
from app.models import AgentRun, AgentToolCall, Artifact, Dataset, GenericDataset
from app.services.generic_ingestion import (
    GenericDataError,
    ingest_generic_upload,
    list_generic_datasets,
)
from app.services.ingestion import (
    DataValidationError,
    OLIST_FILES,
    ingest_uploaded_zip,
    list_datasets,
    seed_demo_dataset,
)
from app.services.templates import get_template, get_templates


def iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    from app.db import SessionLocal

    with SessionLocal() as db:
        if settings.seed_demo_data:
            try:
                seed_demo_dataset(db)
            except FileNotFoundError:
                pass
    yield


app = FastAPI(
    title="Commerce Insight Agent API",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8510", "http://localhost:8510"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def run_detail(db: Session, run: AgentRun) -> dict[str, Any]:
    calls = db.scalars(
        select(AgentToolCall)
        .where(AgentToolCall.run_id == run.id)
        .order_by(AgentToolCall.sequence)
    ).all()
    artifacts = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id)
        .order_by(Artifact.id)
    ).all()
    return {
        "run": {
            "id": run.id,
            "dataset_id": run.dataset_id,
            "task": run.task,
            "status": run.status,
            "planner_mode": run.planner_mode,
            "plan": run.plan,
            "summary": run.summary,
            "started_at": iso(run.started_at),
            "finished_at": iso(run.finished_at),
            "error": run.error,
        },
        "result": run.result,
        "tool_calls": [
            {
                "sequence": call.sequence,
                "tool": call.tool_name,
                "status": call.status,
                "input": call.input_data,
                "output": call.output_data,
                "duration_ms": call.duration_ms,
                "error": call.error,
            }
            for call in calls
        ],
        "artifacts": [
            {
                "id": artifact.id,
                "name": artifact.name,
                "kind": artifact.kind,
                "url": f"/api/runs/{run.id}/artifacts/{artifact.id}",
            }
            for artifact in artifacts
        ],
    }


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "error"
    return {
        "status": "ok",
        "database": database,
        "llm_enabled": settings.llm_enabled,
    }


@app.get("/api/datasets")
def datasets(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    olist = [
        {
            "id": dataset.id,
            "kind": "olist",
            "name": dataset.name,
            "source": dataset.source,
            "description": dataset.description,
            "orders": dataset.order_count,
            "items": dataset.item_count,
            "products": dataset.product_count,
            "sellers": dataset.seller_count,
            "start_date": iso(dataset.start_date),
            "end_date": iso(dataset.end_date),
        }
        for dataset in list_datasets(db)
        if not dataset.id.startswith("generic-")
    ]
    generic = [
        {
            "id": item.id,
            "kind": "generic",
            "name": item.name,
            "source": item.source_file,
            "description": "用户上传的通用商务数据表。",
            "orders": item.row_count,
            "rows": item.row_count,
            "columns": item.column_count,
            "products": 0,
            "sellers": 0,
            "start_date": None,
            "end_date": None,
            "mapping": item.mapping_json,
            "quality": item.quality_report,
        }
        for item in list_generic_datasets(db)
    ]
    return generic + olist


@app.get("/api/templates")
def templates(
    dataset_id: str,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    kind = "generic" if db.get(GenericDataset, dataset_id) else "olist"
    return [
        {
            "id": template_id,
            "label": item["label"],
            "description": item["description"],
        }
        for template_id, item in get_templates(kind).items()
    ]


@app.post("/api/datasets/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    content = await file.read()
    suffix = Path(file.filename or "").suffix.lower()
    try:
        if suffix in {".csv", ".xlsx"}:
            created = ingest_generic_upload(
                db, file.filename or f"upload{suffix}", content
            )
            return {
                "kind": "generic",
                "datasets": [
                    {
                        "id": item.id,
                        "name": item.name,
                        "rows": item.row_count,
                        "columns": item.column_count,
                    }
                    for item in created
                ],
            }
        if suffix != ".zip":
            raise GenericDataError("仅支持 CSV、XLSX 或 ZIP")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = {Path(item.filename).name for item in archive.infolist()}
        required = set(OLIST_FILES.values())
        if required.issubset(names):
            dataset = ingest_uploaded_zip(
                db, file.filename or "upload.zip", content
            )
            return {
                "kind": "olist",
                "id": dataset.id,
                "name": dataset.name,
                "orders": dataset.order_count,
                "items": dataset.item_count,
            }
        created = ingest_generic_upload(
            db, file.filename or "upload.zip", content
        )
        return {
            "kind": "generic",
            "datasets": [
                {
                    "id": item.id,
                    "name": item.name,
                    "rows": item.row_count,
                    "columns": item.column_count,
                }
                for item in created
            ],
        }
    except (DataValidationError, GenericDataError, zipfile.BadZipFile) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/runs")
def create_run(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dataset_id = str(payload.get("dataset_id", "olist-public"))
    template_id = str(payload.get("template_id", "")).strip()
    is_generic = db.get(GenericDataset, dataset_id) is not None
    kind = "generic" if is_generic else "olist"
    template = get_template(kind, template_id)
    if template is None:
        raise HTTPException(status_code=400, detail="未知或不适用于当前数据集的模板")
    task = template["task"]
    try:
        if is_generic:
            run = GenericAgentService(db).execute(
                dataset_id=dataset_id,
                task=task,
                tools=template["tools"],
            )
        else:
            run = CommerceAgentService(db).execute(
                dataset_id=dataset_id,
                task=task,
                tools=template["tools"],
            )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return run_detail(db, run)


@app.get("/api/runs")
def runs(limit: int = 20, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    items = db.scalars(
        select(AgentRun)
        .order_by(AgentRun.started_at.desc())
        .limit(min(limit, 100))
    ).all()
    return [
        {
            "id": run.id,
            "dataset_id": run.dataset_id,
            "task": run.task,
            "status": run.status,
            "planner_mode": run.planner_mode,
            "started_at": iso(run.started_at),
        }
        for run in items
    ]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行不存在")
    return run_detail(db, run)


@app.get("/api/runs/{run_id}/artifacts/{artifact_id}")
def artifact(
    run_id: str,
    artifact_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    item = db.get(Artifact, artifact_id)
    if item is None or item.run_id != run_id:
        raise HTTPException(status_code=404, detail="产物不存在")
    path = Path(item.path).resolve()
    if settings.data_dir.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=403, detail="文件路径越界")
    media_types = {
        ".html": "text/html; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".json": "application/json",
    }
    return FileResponse(
        path,
        filename=path.name,
        media_type=media_types.get(path.suffix.lower(), "application/octet-stream"),
    )

