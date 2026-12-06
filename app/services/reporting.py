from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

import pandas as pd


def _table_html(frame: pd.DataFrame, max_rows: int = 12) -> str:
    if frame.empty:
        return "<p>无数据</p>"
    subset = frame.head(max_rows).copy()
    headers = "".join(f"<th>{escape(str(column))}</th>" for column in subset.columns)
    rows = []
    for record in subset.to_dict("records"):
        cells = "".join(
            f"<td>{escape(format_value(value))}</td>" for value in record.values()
        )
        rows.append(f"<tr>{cells}</tr>")
    return f"<table><thead><tr>{headers}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def format_value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def export_reports(
    output_dir: Path,
    *,
    run_id: str,
    task: str,
    dataset_name: str,
    profile: dict[str, Any],
    kpis: dict[str, Any],
    categories: pd.DataFrame,
    products: pd.DataFrame,
    trend: pd.DataFrame,
    summary: str,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[Path] = []

    category_csv = output_dir / "category_opportunities.csv"
    categories.to_csv(category_csv, index=False, encoding="utf-8-sig")
    artifacts.append(category_csv)

    products_csv = output_dir / "recommended_products.csv"
    products.to_csv(products_csv, index=False, encoding="utf-8-sig")
    artifacts.append(products_csv)

    excel_path = output_dir / "commerce_insight_report.xlsx"
    with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
        pd.DataFrame(
            [{"指标": key, "值": value} for key, value in {
                "run_id": run_id,
                "dataset": dataset_name,
                **kpis,
            }.items()]
        ).to_excel(writer, index=False, sheet_name="经营总览")
        categories.to_excel(writer, index=False, sheet_name="类目机会")
        products.to_excel(writer, index=False, sheet_name="商品推荐")
        trend.to_excel(writer, index=False, sheet_name="日趋势")
        pd.DataFrame(
            [{"质量指标": key, "值": value} for key, value in (profile.get("quality") or {}).items()]
        ).to_excel(writer, index=False, sheet_name="数据质量")
    artifacts.append(excel_path)

    payload = {
        "run_id": run_id,
        "task": task,
        "dataset": dataset_name,
        "profile": profile,
        "kpis": kpis,
        "categories": categories.to_dict("records"),
        "products": products.to_dict("records"),
        "trend": trend.assign(
            metric_date=trend["metric_date"].astype(str)
        ).to_dict("records") if not trend.empty else [],
        "summary": summary,
    }
    json_path = output_dir / "commerce_insight_summary.json"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    artifacts.append(json_path)

    cards = [
        ("近90天 GMV", f"¥{kpis.get('gmv', 0):,.0f}"),
        ("GMV 环比", f"{kpis.get('growth_rate', 0) * 100:+.1f}%"),
        ("订单量", f"{kpis.get('orders', 0):,}"),
        ("平均客单价", f"¥{kpis.get('aov', 0):,.2f}"),
        ("平均评分", f"{kpis.get('avg_review', 0):.2f}"),
        ("延迟交付率", f"{kpis.get('late_delivery_rate', 0) * 100:.1f}%"),
    ]
    card_html = "".join(
        f"<div class='card'><span>{escape(label)}</span><b>{escape(value)}</b></div>"
        for label, value in cards
    )
    category_columns = [
        "category",
        "current_gmv",
        "growth_rate",
        "current_orders",
        "seller_density",
        "avg_review",
        "opportunity_score",
    ]
    if categories.empty:
        category_view = pd.DataFrame(columns=category_columns)
    else:
        category_view = categories[category_columns].copy()
        category_view["growth_rate"] = (
            category_view["growth_rate"] * 100
        ).round(1).astype(str) + "%"
        category_view["seller_density"] = (
            category_view["seller_density"]
        ).round(3)
    product_columns = [
        "product_id",
        "category",
        "orders",
        "revenue",
        "avg_price",
        "avg_freight",
        "avg_review",
    ]
    if products.empty:
        product_view = pd.DataFrame(columns=product_columns)
    else:
        product_view = products[product_columns].copy()
        product_view["avg_review"] = product_view["avg_review"].round(2)

    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>电商经营洞察报告</title>
<style>
:root{{--bg:#07131f;--panel:#101f30;--line:#273a50;--text:#e9f2fb;--muted:#9cb0c8;--mint:#43d99b}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at top,#17344e,var(--bg) 55%);color:var(--text);font:15px/1.7 "Microsoft YaHei",Segoe UI,sans-serif}}
main{{max-width:1280px;margin:auto;padding:46px 28px 80px}}h1{{font-size:34px;margin:6px 0}}h2{{margin-top:36px}}
.meta,.muted{{color:var(--muted)}}.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:26px 0}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:18px}}
.card span{{display:block;color:var(--muted);font-size:13px}}.card b{{font-size:25px;color:var(--mint)}}
.summary{{background:var(--panel);border-left:4px solid var(--mint);padding:20px;border-radius:10px;white-space:pre-wrap}}
table{{width:100%;border-collapse:collapse;margin:12px 0 26px;background:var(--panel)}}
th,td{{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left}}th{{color:var(--mint)}}
@media(max-width:760px){{.cards{{grid-template-columns:1fr 1fr}}main{{padding:24px 12px}}table{{font-size:12px}}}}
</style></head><body><main>
<p class="muted">Auditable Commerce Insight Agent · Run {escape(run_id)}</p>
<h1>电商经营机会洞察报告</h1>
<p class="meta">数据集：{escape(dataset_name)} · 任务：{escape(task)}</p>
<div class="cards">{card_html}</div>
<h2>Agent 经营结论</h2><div class="summary">{escape(summary)}</div>
<h2>类目机会排行</h2>{_table_html(category_view)}
<h2>推荐商品</h2>{_table_html(product_view)}
<h2>数据质量</h2>{_table_html(pd.DataFrame([{"指标": k, "值": v} for k,v in (profile.get('quality') or {}).items()]))}
</main></body></html>"""
    html_path = output_dir / "commerce_insight_report.html"
    html_path.write_text(html, encoding="utf-8")
    artifacts.append(html_path)
    return artifacts

