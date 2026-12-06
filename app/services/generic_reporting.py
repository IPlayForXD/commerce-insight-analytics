from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

import pandas as pd

from app.services.reporting import _table_html


def export_generic_reports(
    output_dir: Path,
    *,
    run_id: str,
    task: str,
    dataset_name: str,
    kpis: dict[str, Any],
    columns: pd.DataFrame,
    breakdown: pd.DataFrame,
    trend: pd.DataFrame,
    forecast: dict[str, Any],
    summary: str,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []
    columns_path = output_dir / "column_profile.csv"
    columns.to_csv(columns_path, index=False, encoding="utf-8-sig")
    artifacts.append(columns_path)
    breakdown_path = output_dir / "dimension_analysis.csv"
    breakdown.to_csv(breakdown_path, index=False, encoding="utf-8-sig")
    artifacts.append(breakdown_path)
    excel_path = output_dir / "generic_analysis.xlsx"
    with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
        pd.DataFrame(
            [{"指标": key, "值": str(value)} for key, value in kpis.items()]
        ).to_excel(writer, index=False, sheet_name="分析总览")
        columns.to_excel(writer, index=False, sheet_name="字段画像")
        breakdown.to_excel(writer, index=False, sheet_name="维度分析")
        trend.to_excel(writer, index=False, sheet_name="趋势")
        if forecast:
            pd.DataFrame(forecast.get("forecast") or []).to_excel(
                writer, index=False, sheet_name="未来预测"
            )
            pd.DataFrame(forecast.get("backtest") or []).to_excel(
                writer, index=False, sheet_name="模型回测"
            )
            pd.DataFrame(
                forecast.get("baseline_backtest") or []
            ).to_excel(writer, index=False, sheet_name="基线回测")
            pd.DataFrame(
                forecast.get("candidate_details") or []
            ).to_excel(writer, index=False, sheet_name="候选模型")
    artifacts.append(excel_path)
    json_path = output_dir / "generic_analysis.json"
    json_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "task": task,
                "dataset": dataset_name,
                "kpis": kpis,
                "columns": columns.to_dict("records"),
                "breakdown": breakdown.to_dict("records"),
                "trend": trend.assign(
                    metric_date=trend["metric_date"].astype(str)
                ).to_dict("records") if not trend.empty else [],
                "forecast": forecast,
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    artifacts.append(json_path)
    cards = [
        ("数据行数", f"{kpis['rows']:,}"),
        ("字段数", str(kpis["columns"])),
        (f"{kpis['measure_name']} 合计", f"{kpis['measure_sum']:,.2f}"),
        ("空值率", f"{kpis['null_rate']:.2f}%"),
        ("重复行", f"{kpis['duplicate_rows']:,}"),
        ("异常值行", f"{kpis['outlier_rows']:,}"),
    ]
    card_html = "".join(
        f"<div class='card'><span>{escape(label)}</span><b>{escape(value)}</b></div>"
        for label, value in cards
    )
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>通用商务数据分析报告</title>
<style>
:root{{--bg:#07131f;--panel:#101f30;--line:#273a50;--text:#e9f2fb;--muted:#9cb0c8;--mint:#43d99b}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at top,#17344e,var(--bg) 55%);color:var(--text);font:15px/1.7 "Microsoft YaHei",Segoe UI,sans-serif}}
main{{max-width:1240px;margin:auto;padding:44px 24px}}.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:24px 0}}
.card{{background:var(--panel);border:1px solid var(--line);padding:16px;border-radius:14px}}.card span{{color:var(--muted);font-size:13px;display:block}}
.card b{{font-size:24px;color:var(--mint)}}.summary{{background:var(--panel);padding:20px;border-left:4px solid var(--mint);border-radius:10px;white-space:pre-wrap}}
table{{width:100%;border-collapse:collapse;margin:12px 0 28px;background:var(--panel)}}th,td{{padding:9px 11px;border-bottom:1px solid var(--line);text-align:left}}
th{{color:var(--mint)}}@media(max-width:720px){{.cards{{grid-template-columns:1fr 1fr}}}}
</style></head><body><main>
<p>{escape(run_id)}</p><h1>通用商务数据分析报告</h1>
<p>数据集：{escape(dataset_name)} · 任务：{escape(task)}</p>
<div class="cards">{card_html}</div>
<h2>智能分析结论</h2><div class="summary">{escape(summary)}</div>
<h2>字段画像</h2>{_table_html(columns, 30)}
<h2>维度分析</h2>{_table_html(breakdown, 30)}
<h2>预测模型</h2>
{_table_html(pd.DataFrame([{"指标": "模型", "值": forecast.get("model_name")}, {"指标": "粒度", "值": forecast.get("frequency")}, {"指标": "滚动验证折数", "值": forecast.get("validation_folds")}, {"指标": "独立留出周期", "值": forecast.get("holdout_periods")}, {"指标": "独立留出 WAPE", "值": f"{float(forecast.get('wape') or 0) * 100:.1f}%"}, {"指标": "最佳基线", "值": forecast.get("best_baseline_name")}, {"指标": "最佳基线 WAPE", "值": f"{float(forecast.get('best_baseline_wape') or 0) * 100:.1f}%"}, {"指标": "相对基线改善", "值": f"{float(forecast.get('improvement_over_baseline') or 0) * 100:.1f}%"}, {"指标": "RMSE", "值": forecast.get("rmse")}])) if forecast else "<p>本次模板未运行预测模型。</p>"}
</main></body></html>"""
    html_path = output_dir / "generic_analysis_report.html"
    html_path.write_text(html, encoding="utf-8")
    artifacts.append(html_path)
    return artifacts

