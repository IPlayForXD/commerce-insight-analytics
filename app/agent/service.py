from __future__ import annotations

import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.models import AgentRun, AgentToolCall, Artifact, Dataset, utcnow
from app.services.analytics import (
    category_opportunities,
    daily_trend,
    dataset_profile,
    overall_kpis,
    product_opportunities,
)
from app.services.llm import DeepSeekClient, fallback_plan
from app.services.reporting import export_reports
from app.services.serialization import records


@dataclass
class Context:
    db: Session
    run: AgentRun
    dataset: Dataset
    profile: dict[str, Any] = field(default_factory=dict)
    kpis: dict[str, Any] = field(default_factory=dict)
    categories: pd.DataFrame = field(default_factory=pd.DataFrame)
    products: pd.DataFrame = field(default_factory=pd.DataFrame)
    trend: pd.DataFrame = field(default_factory=pd.DataFrame)
    category_metadata: dict[str, Any] = field(default_factory=dict)
    trend_summary: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    artifacts: list[Path] = field(default_factory=list)


class CommerceTools:
    def __init__(self, context: Context, llm: DeepSeekClient) -> None:
        self.context = context
        self.llm = llm

    def profile_dataset(self) -> dict[str, Any]:
        self.context.profile = dataset_profile(self.context.db, self.context.dataset)
        return {
            key: self.context.profile.get(key)
            for key in (
                "orders",
                "items",
                "customers",
                "products",
                "sellers",
                "payments",
                "reviews",
                "start_date",
                "end_date",
                "quality",
            )
        }

    def analyze_categories(self) -> dict[str, Any]:
        frame, metadata = category_opportunities(
            self.context.db, self.context.dataset.id
        )
        self.context.categories = frame
        self.context.category_metadata = metadata
        self.context.kpis = overall_kpis(
            self.context.db, self.context.dataset.id
        )
        top = records(frame.head(5)[
            [
                "category",
                "current_gmv",
                "growth_rate",
                "seller_density",
                "avg_review",
                "opportunity_score",
            ]
        ])
        return {
            "kpis": self.context.kpis,
            "top_categories": top,
            "sql": metadata["sql"],
        }

    def rank_products(self) -> dict[str, Any]:
        if self.context.categories.empty:
            raise RuntimeError("必须先分析类目机会")
        categories = self.context.categories.head(3)["category"].tolist()
        frame, sql = product_opportunities(
            self.context.db,
            self.context.dataset.id,
            categories,
        )
        self.context.products = frame
        return {
            "categories": categories,
            "products": records(frame.head(10)),
            "sql": sql,
        }

    def analyze_trend(self) -> dict[str, Any]:
        frame = daily_trend(self.context.db, self.context.dataset.id)
        self.context.trend = frame
        if frame.empty:
            self.context.trend_summary = {}
            return {}
        recent = frame.tail(7)["gmv"].sum()
        previous = frame.tail(14).head(7)["gmv"].sum()
        self.context.trend_summary = {
            "recent_7d_gmv": float(recent),
            "previous_7d_gmv": float(previous),
            "recent_7d_growth": float(recent / previous - 1) if previous else 0,
        }
        return self.context.trend_summary

    def generate_insights(self) -> dict[str, Any]:
        categories = records(self.context.categories.head(5))
        products = records(self.context.products.head(8))
        fallback_parts = []
        if self.context.kpis:
            fallback_parts.append(
                f"近{self.context.kpis['days']}天 GMV 为 "
                f"¥{self.context.kpis['gmv']:,.0f}，环比 "
                f"{self.context.kpis['growth_rate'] * 100:+.1f}%，"
                f"订单 {self.context.kpis['orders']:,} 单，"
                f"平均客单价 ¥{self.context.kpis['aov']:,.2f}。"
            )
        if categories:
            names = "、".join(item["category"] for item in categories[:3])
            fallback_parts.append(
                f"机会评分靠前的类目是 {names}；评分综合考虑增长、需求、"
                "卖家密度、评价和运费效率。"
            )
        if products:
            fallback_parts.append(
                f"优先验证商品 {products[0]['product_id']}，"
                f"其近期 GMV 为 ¥{products[0]['revenue']:,.0f}。"
            )
        fallback = "".join(fallback_parts) or "数据画像完成，未发现需要立即处理的异常。"
        if self.llm.enabled:
            try:
                self.context.summary = self.llm.insights(
                    self.context.run.task,
                    self.context.kpis,
                    categories,
                    products,
                    self.context.trend_summary,
                )
            except Exception as exc:
                self.context.summary = f"{fallback}（DeepSeek 调用失败：{exc}）"
        else:
            self.context.summary = fallback
        return {"summary": self.context.summary, "llm_used": self.llm.enabled}

    def export_report(self) -> dict[str, Any]:
        if not self.context.summary:
            self.context.summary = "分析完成，详见指标表。"
        output = (
            Path(__file__).resolve().parents[2]
            / "data"
            / "reports"
            / self.context.run.id
        )
        artifacts = export_reports(
            output,
            run_id=self.context.run.id,
            task=self.context.run.task,
            dataset_name=self.context.dataset.name,
            profile=self.context.profile,
            kpis=self.context.kpis,
            categories=self.context.categories,
            products=self.context.products,
            trend=self.context.trend,
            summary=self.context.summary,
        )
        self.context.artifacts.extend(artifacts)
        return {
            "artifact_count": len(artifacts),
            "files": [path.name for path in artifacts],
        }

    def execute(self, name: str) -> dict[str, Any]:
        if not hasattr(self, name):
            raise ValueError(f"未知工具：{name}")
        return getattr(self, name)()


class CommerceAgentService:
    def __init__(self, db: Session, llm: DeepSeekClient | None = None) -> None:
        self.db = db
        self.llm = llm or DeepSeekClient()

    def _plan(self, task: str, dataset: Dataset) -> dict[str, Any]:
        if self.llm.enabled:
            try:
                return self.llm.plan(task, dataset.name)
            except Exception:
                pass
        return fallback_plan(task)

    @staticmethod
    def _normalize(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        selected = {step["tool"] for step in steps}
        if "analyze_categories" in selected or "rank_products" in selected:
            selected.update(
                {
                    "profile_dataset",
                    "analyze_categories",
                    "rank_products",
                    "generate_insights",
                    "export_report",
                }
            )
        if "analyze_trend" in selected:
            selected.add("profile_dataset")
        if "generate_insights" in selected:
            selected.add("export_report")
        existing = {step["tool"]: step for step in steps}
        order = [
            "profile_dataset",
            "analyze_categories",
            "rank_products",
            "analyze_trend",
            "generate_insights",
            "export_report",
        ]
        return [
            existing.get(tool, {"tool": tool, "purpose": "执行链路依赖"})
            for tool in order
            if tool in selected
        ]

    def execute(
        self,
        *,
        dataset_id: str,
        task: str,
        tools: list[str] | None = None,
    ) -> AgentRun:
        dataset = self.db.get(Dataset, dataset_id)
        if dataset is None:
            raise ValueError(f"数据集不存在：{dataset_id}")
        run = AgentRun(
            id=str(uuid.uuid4()),
            dataset_id=dataset_id,
            task=task,
            status="planning",
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        context = Context(db=self.db, run=run, dataset=dataset)
        tool_runner = CommerceTools(context, self.llm)
        try:
            if tools:
                plan = {
                    "planner": "template",
                    "reasoning_summary": "使用服务端白名单分析模板。",
                    "steps": [
                        {"tool": name, "purpose": "模板固定分析步骤"}
                        for name in tools
                    ],
                }
            else:
                plan = self._plan(task, dataset)
            plan["steps"] = self._normalize(plan.get("steps", []))
            run.plan = plan
            run.planner_mode = plan["planner"]
            run.status = "running"

            for sequence, step in enumerate(plan["steps"], start=1):
                started = time.perf_counter()
                call = AgentToolCall(
                    run_id=run.id,
                    sequence=sequence,
                    tool_name=step["tool"],
                    status="running",
                    input_data={"purpose": step.get("purpose", "")},
                )
                self.db.add(call)
                try:
                    output = tool_runner.execute(step["tool"])
                    call.status = "completed"
                    call.output_data = output
                    call.duration_ms = (time.perf_counter() - started) * 1000
                except Exception as exc:
                    duration_ms = (time.perf_counter() - started) * 1000
                    error_text = str(exc)
                    self.db.rollback()
                    failed_run = self.db.get(AgentRun, run.id)
                    if failed_run is not None:
                        failed_run.status = "failed"
                        failed_run.error = traceback.format_exc(limit=8)
                        failed_run.finished_at = utcnow()
                        self.db.add(
                            AgentToolCall(
                                run_id=run.id,
                                sequence=sequence,
                                tool_name=step["tool"],
                                status="failed",
                                input_data={
                                    "purpose": step.get("purpose", "")
                                },
                                error=error_text,
                                duration_ms=duration_ms,
                            )
                        )
                        self.db.commit()
                    raise

            run.status = "completed"
            run.summary = context.summary
            run.result = {
                "profile": context.profile,
                "kpis": context.kpis,
                "categories": records(context.categories),
                "products": records(context.products),
                "trend": (
                    context.trend.assign(
                        metric_date=context.trend["metric_date"].astype(str)
                    ).to_dict("records")
                    if not context.trend.empty
                    else []
                ),
                "trend_summary": context.trend_summary,
            }
            run.finished_at = utcnow()
            for path in context.artifacts:
                self.db.add(
                    Artifact(
                        run_id=run.id,
                        name=path.name,
                        kind=path.suffix.lstrip("."),
                        path=str(path.resolve()),
                    )
                )
            self.db.commit()
            return run
        except Exception:
            self.db.rollback()
            failed_run = self.db.get(AgentRun, run.id)
            if failed_run is not None:
                failed_run.status = "failed"
                failed_run.error = traceback.format_exc(limit=8)
                failed_run.finished_at = utcnow()
                self.db.commit()
            raise

