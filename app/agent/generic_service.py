from __future__ import annotations

import json
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    AgentRun,
    AgentToolCall,
    Artifact,
    GenericDataset,
    GenericDatasetSnapshot,
    utcnow,
)
from app.services.generic_analytics import (
    _mapped_column,
    _measure_column,
    generic_breakdown,
    generic_overview,
    generic_trend,
)
from app.services.forecast import train_forecast_model
from app.services.generic_ingestion import load_generic_frame
from app.services.generic_reporting import export_generic_reports
from app.services.serialization import json_safe, records


GENERIC_TOOLS = {
    "profile_dataset": "读取字段类型、样例值、空值、重复行和业务字段映射。",
    "calculate_overview": "计算数据行数、核心数值指标、空值率、异常值和日期范围。",
    "analyze_trend": "按时间字段计算月度趋势和最近一个月变化。",
    "analyze_breakdown": "按类目、商品、地区、渠道或客户维度拆解核心数值指标。",
    "train_forecast": "训练小型时间序列模型，长历史优先周度，执行基线比较、滚动验证和独立留出测试。",
    "generate_insights": "基于真实统计结果生成中文分析结论，不得编造数字。",
    "export_report": "导出 HTML、Excel、CSV 和 JSON 报告。",
}


class GenericPlanningLLM:
    def __init__(self) -> None:
        self.enabled = settings.llm_enabled

    def _chat(self, messages: list[dict[str, str]], json_mode: bool) -> str:
        if not self.enabled:
            raise RuntimeError("DEEPSEEK_API_KEY 未配置")
        payload: dict[str, Any] = {
            "model": settings.deepseek_model,
            "messages": messages,
            "temperature": 0.1,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        response = httpx.post(
            f"{settings.deepseek_base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.deepseek_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=settings.deepseek_timeout_seconds,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]

    def plan(self, task: str, dataset_name: str) -> dict[str, Any]:
        catalog = "\n".join(
            f"- {name}: {description}"
            for name, description in GENERIC_TOOLS.items()
        )
        content = self._chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是通用商务数据分析规划器。只能选择给定工具，"
                        "不得执行任意 SQL 或代码。完整分析顺序为：字段画像、"
                        "核心指标、趋势、维度拆解、结论、导出报告。"
                        "只输出 JSON："
                        '{"reasoning_summary":"一句话",'
                        '"steps":[{"tool":"工具名","purpose":"目的"}]}'
                    ),
                },
                {
                    "role": "user",
                    "content": f"数据集：{dataset_name}\n任务：{task}\n工具：\n{catalog}",
                },
            ],
            json_mode=True,
        )
        parsed = json.loads(content)
        selected = [
            item["tool"]
            for item in parsed.get("steps", [])
            if isinstance(item, dict) and item.get("tool") in GENERIC_TOOLS
        ]
        if "profile_dataset" not in selected:
            selected.insert(0, "profile_dataset")
        return {
            "planner": "deepseek",
            "reasoning_summary": parsed.get("reasoning_summary", ""),
            "steps": [
                {"tool": name, "purpose": GENERIC_TOOLS[name]}
                for name in dict.fromkeys(selected)
            ],
        }

    def insights(self, task: str, payload: dict[str, Any]) -> str:
        return self._chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是商务数据分析师。只能基于输入指标写中文结论，"
                        "包含核心发现、异常/风险、可执行建议。不得编造数字，"
                        "控制在300字以内。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        json_safe({"task": task, **payload}),
                        ensure_ascii=False,
                    ),
                },
            ],
            json_mode=False,
        ).strip()


def fallback_generic_plan(task: str) -> dict[str, Any]:
    selected = list(GENERIC_TOOLS)
    return {
        "planner": "fallback",
        "reasoning_summary": "按本地规则执行通用商务数据分析。",
        "steps": [
            {"tool": name, "purpose": GENERIC_TOOLS[name]} for name in selected
        ],
    }


@dataclass
class GenericContext:
    db: Session
    run: AgentRun
    dataset: GenericDataset
    frame: pd.DataFrame = field(default_factory=pd.DataFrame)
    columns: pd.DataFrame = field(default_factory=pd.DataFrame)
    mapping: dict[str, Any] = field(default_factory=dict)
    kpis: dict[str, Any] = field(default_factory=dict)
    trend: pd.DataFrame = field(default_factory=pd.DataFrame)
    trend_summary: dict[str, Any] = field(default_factory=dict)
    breakdown: pd.DataFrame = field(default_factory=pd.DataFrame)
    dimensions: list[str] = field(default_factory=list)
    forecast: dict[str, Any] = field(default_factory=dict)
    snapshot_loaded: bool = False
    summary: str = ""
    artifacts: list[Path] = field(default_factory=list)


class GenericTools:
    def __init__(self, context: GenericContext, llm: GenericPlanningLLM) -> None:
        self.context = context
        self.llm = llm

    def profile_dataset(self) -> dict[str, Any]:
        return {
            "name": self.context.dataset.name,
            "rows": self.context.dataset.row_count,
            "columns": len(self.context.dataset.columns_json or []),
            "mapping": self.context.dataset.mapping_json,
            "quality": self.context.dataset.quality_report,
        }

    def calculate_overview(self) -> dict[str, Any]:
        snapshot = self.context.db.get(
            GenericDatasetSnapshot, self.context.dataset.id
        )
        if snapshot is not None:
            payload = snapshot.payload_json or {}
            self.context.columns = pd.DataFrame(
                payload.get("columns") or []
            )
            self.context.mapping = payload.get("mapping") or {}
            self.context.kpis = payload.get("kpis") or {}
            self.context.trend = pd.DataFrame(
                payload.get("trend") or []
            )
            self.context.trend_summary = (
                payload.get("trend_summary") or {}
            )
            self.context.breakdown = pd.DataFrame(
                payload.get("breakdown") or []
            )
            self.context.dimensions = payload.get("dimensions") or []
            self.context.snapshot_loaded = True
            return self.context.kpis
        frame, columns, mapping, kpis = generic_overview(
            self.context.db, self.context.dataset
        )
        self.context.frame = frame
        self.context.columns = columns
        self.context.mapping = mapping
        self.context.kpis = kpis
        return kpis

    def analyze_trend(self) -> dict[str, Any]:
        if self.context.snapshot_loaded:
            return {
                "summary": self.context.trend_summary,
                "points": len(self.context.trend),
            }
        trend, summary = generic_trend(
            self.context.dataset, self.context.frame
        )
        self.context.trend = trend
        self.context.trend_summary = summary
        return {"summary": summary, "points": len(trend)}

    def analyze_breakdown(self) -> dict[str, Any]:
        if self.context.snapshot_loaded:
            return {
                "dimensions": self.context.dimensions,
                "rows": len(self.context.breakdown),
                "top": records(self.context.breakdown.head(12)),
            }
        breakdown, dimensions = generic_breakdown(
            self.context.dataset, self.context.frame
        )
        self.context.breakdown = breakdown
        self.context.dimensions = dimensions
        return {
            "dimensions": dimensions,
            "rows": len(breakdown),
            "top": records(breakdown.head(12)),
        }

    def train_forecast(self) -> dict[str, Any]:
        date_mapped = _mapped_column(self.context.dataset, "date")
        if not date_mapped:
            raise ValueError("未识别到日期字段，无法训练预测模型")
        if self.context.frame.empty:
            self.context.frame = load_generic_frame(
                self.context.db, self.context.dataset
            ).drop(columns=["row_id"], errors="ignore")
        target_key, target_name = _measure_column(
            self.context.dataset, self.context.frame
        )
        model_path = (
            Path(__file__).resolve().parents[2]
            / "data"
            / "reports"
            / self.context.run.id
            / "sales_forecast_model.joblib"
        )
        forecast = train_forecast_model(
            self.context.frame,
            date_column=date_mapped[0],
            target_column=target_key,
            horizon=0,
            model_path=model_path,
        )
        forecast["target_name"] = target_name
        self.context.forecast = forecast
        self.context.artifacts.append(model_path)
        return {
            "model": forecast["model_name"],
            "target": target_name,
            "training_days": forecast["training_days"],
            "mae": forecast["mae"],
            "rmse": forecast["rmse"],
            "r2": forecast["r2"],
            "wape": forecast["wape"],
            "frequency": forecast["frequency"],
            "validation_folds": forecast["validation_folds"],
            "holdout_periods": forecast["holdout_periods"],
            "best_baseline_name": forecast["best_baseline_name"],
            "best_baseline_wape": forecast["best_baseline_wape"],
            "improvement_over_baseline": forecast[
                "improvement_over_baseline"
            ],
            "horizon_days": forecast["horizon_days"],
        }

    def generate_insights(self) -> dict[str, Any]:
        fallback = (
            f"数据共 {self.context.kpis['rows']:,} 行、"
            f"{self.context.kpis['columns']} 个字段，"
            f"核心数值指标为“{self.context.kpis['measure_name']}”，"
            f"合计 {self.context.kpis['measure_sum']:,.2f}。"
        )
        if self.context.dimensions:
            fallback += (
                f"可重点查看 {', '.join(self.context.dimensions)} 的分组表现。"
            )
        if self.context.trend_summary:
            fallback += (
                f"最近月度变化为 "
                f"{self.context.trend_summary['latest_month_growth'] * 100:+.1f}%。"
            )
        if self.context.forecast:
            fallback += (
                f"预测模型在独立留出窗口的 WAPE 为 "
                f"{self.context.forecast['wape'] * 100:.1f}%，"
                f"最佳简单基线为 "
                f"{self.context.forecast['best_baseline_wape'] * 100:.1f}%；"
                f"未来 {self.context.forecast['horizon_days']} 天预测已生成。"
            )
        if self.llm.enabled:
            try:
                self.context.summary = self.llm.insights(
                    self.context.run.task,
                    {
                        "kpis": self.context.kpis,
                        "mapping": self.context.mapping,
                        "trend": self.context.trend_summary,
                        "forecast_metrics": {
                            key: self.context.forecast.get(key)
                            for key in (
                                "model_name",
                                "frequency",
                                "validation_folds",
                                "holdout_periods",
                                "mae",
                                "rmse",
                                "r2",
                                "wape",
                                "best_baseline_name",
                                "best_baseline_wape",
                                "improvement_over_baseline",
                            )
                        },
                        "breakdown": records(self.context.breakdown.head(20)),
                    },
                )
            except Exception as exc:
                self.context.summary = f"{fallback}（DeepSeek 调用失败：{exc}）"
        else:
            self.context.summary = fallback
        return {"summary": self.context.summary, "llm_used": self.llm.enabled}

    def export_report(self) -> dict[str, Any]:
        output = (
            Path(__file__).resolve().parents[2]
            / "data"
            / "reports"
            / self.context.run.id
        )
        artifacts = export_generic_reports(
            output,
            run_id=self.context.run.id,
            task=self.context.run.task,
            dataset_name=self.context.dataset.name,
            kpis=self.context.kpis,
            columns=self.context.columns,
            breakdown=self.context.breakdown,
            trend=self.context.trend,
            forecast=self.context.forecast,
            summary=self.context.summary,
        )
        self.context.artifacts.extend(artifacts)
        return {
            "files": [path.name for path in artifacts],
            "count": len(artifacts),
        }

    def execute(self, name: str) -> dict[str, Any]:
        if not hasattr(self, name):
            raise ValueError(f"未知工具：{name}")
        return getattr(self, name)()


class GenericAgentService:
    def __init__(
        self,
        db: Session,
        llm: GenericPlanningLLM | None = None,
    ) -> None:
        self.db = db
        self.llm = llm or GenericPlanningLLM()

    @staticmethod
    def _normalize(
        steps: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        selected = {step["tool"] for step in steps}
        if "calculate_overview" in selected:
            selected.update(
                {
                    "profile_dataset",
                    "calculate_overview",
                    "generate_insights",
                    "export_report",
                }
            )
        existing = {step["tool"]: step for step in steps}
        return [
            existing.get(name, {"tool": name, "purpose": "分析链路依赖"})
            for name in GENERIC_TOOLS
            if name in selected
        ]

    def execute(
        self,
        *,
        dataset_id: str,
        task: str,
        tools: list[str] | None = None,
    ) -> AgentRun:
        dataset = self.db.get(GenericDataset, dataset_id)
        if dataset is None:
            raise ValueError(f"通用数据集不存在：{dataset_id}")
        run = AgentRun(
            id=str(uuid.uuid4()),
            dataset_id=dataset_id,
            task=task,
            status="planning",
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        context = GenericContext(db=self.db, run=run, dataset=dataset)
        tool_runner = GenericTools(context, self.llm)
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
            elif self.llm.enabled:
                try:
                    plan = self.llm.plan(task, dataset.name)
                except Exception:
                    plan = fallback_generic_plan(task)
            else:
                plan = fallback_generic_plan(task)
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
                    call.output_data = json_safe(output)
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
            run.result = json_safe(
                {
                    "mode": "generic",
                    "kpis": context.kpis,
                    "mapping": context.mapping,
                    "columns": records(context.columns),
                    "trend": records(context.trend),
                    "trend_summary": context.trend_summary,
                    "forecast": context.forecast,
                    "breakdown": records(context.breakdown),
                    "dimensions": context.dimensions,
                }
            )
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

