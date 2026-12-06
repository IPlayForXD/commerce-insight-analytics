from __future__ import annotations

from contextlib import asynccontextmanager
from collections import defaultdict, deque
import io
from pathlib import Path
import time
from typing import Any
import zipfile

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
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

request_windows: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def client_identity(request: Request) -> str:
    return (
        request.headers.get("X-Client-Session")
        or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )


@app.middleware("http")
async def protect_demo_api(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path != "/api/health":
        if (
            settings.demo_access_code
            and request.headers.get("X-Demo-Access-Code")
            != settings.demo_access_code
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "演示访问码无效"},
            )
    if request.method == "POST" and path in {
        "/api/runs",
        "/api/datasets/upload",
    }:
        action = "run" if path == "/api/runs" else "upload"
        limit = (
            settings.run_rate_limit_per_hour
            if action == "run"
            else settings.upload_rate_limit_per_hour
        )
        window = request_windows[(client_identity(request), action)]
        now = time.time()
        while window and now - window[0] > 3600:
            window.popleft()
        if len(window) >= limit:
            return JSONResponse(
                status_code=429,
                content={"detail": "演示请求过于频繁，请稍后再试"},
            )
        window.append(now)
    return await call_next(request)


def owned_generic_dataset(
    db: Session,
    dataset_id: str,
    owner_token: str | None,
) -> GenericDataset | None:
    dataset = db.get(GenericDataset, dataset_id)
    if dataset is None:
        return None
    if dataset.owner_token and dataset.owner_token != owner_token:
        return None
    return dataset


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
def datasets(
    db: Session = Depends(get_db),
    x_client_session: str | None = Header(default=None),
) -> list[dict[str, Any]]:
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
        for item in list_generic_datasets(db, x_client_session)
    ]
    return generic + olist


@app.get("/api/templates")
def templates(
    dataset_id: str,
    db: Session = Depends(get_db),
    x_client_session: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    generic = owned_generic_dataset(db, dataset_id, x_client_session)
    if db.get(GenericDataset, dataset_id) and generic is None:
        raise HTTPException(status_code=404, detail="数据集不存在")
    kind = "generic" if generic else "olist"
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
    x_client_session: str | None = Header(default=None),
) -> dict[str, Any]:
    content = await file.read()
    suffix = Path(file.filename or "").suffix.lower()
    try:
        if suffix in {".csv", ".xlsx"}:
            created = ingest_generic_upload(
                db,
                file.filename or f"upload{suffix}",
                content,
                owner_token=x_client_session,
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
            db,
            file.filename or "upload.zip",
            content,
            owner_token=x_client_session,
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
    x_client_session: str | None = Header(default=None),
) -> dict[str, Any]:
    dataset_id = str(payload.get("dataset_id", "olist-public"))
    template_id = str(payload.get("template_id", "")).strip()
    generic_dataset = owned_generic_dataset(
        db, dataset_id, x_client_session
    )
    if db.get(GenericDataset, dataset_id) and generic_dataset is None:
        raise HTTPException(status_code=404, detail="数据集不存在")
    is_generic = generic_dataset is not None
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
def runs(
    limit: int = 20,
    db: Session = Depends(get_db),
    x_client_session: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    items = db.scalars(
        select(AgentRun)
        .order_by(AgentRun.started_at.desc())
        .limit(min(limit, 100))
    ).all()
    items = [
        run
        for run in items
        if (
            (generic := db.get(GenericDataset, run.dataset_id)) is None
            or generic.owner_token in (None, x_client_session)
        )
    ]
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
def get_run(
    run_id: str,
    db: Session = Depends(get_db),
    x_client_session: str | None = Header(default=None),
) -> dict[str, Any]:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行不存在")
    generic = db.get(GenericDataset, run.dataset_id)
    if generic and generic.owner_token and generic.owner_token != x_client_session:
        raise HTTPException(status_code=404, detail="运行不存在")
    return run_detail(db, run)


@app.get("/api/runs/{run_id}/artifacts/{artifact_id}")
def artifact(
    run_id: str,
    artifact_id: int,
    db: Session = Depends(get_db),
    x_client_session: str | None = Header(default=None),
) -> FileResponse:
    item = db.get(Artifact, artifact_id)
    if item is None or item.run_id != run_id:
        raise HTTPException(status_code=404, detail="产物不存在")
    run = db.get(AgentRun, run_id)
    generic = db.get(GenericDataset, run.dataset_id) if run else None
    if generic and generic.owner_token and generic.owner_token != x_client_session:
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

