from __future__ import annotations

from typing import Any


ANALYSIS_TEMPLATES: dict[str, dict[str, dict[str, Any]]] = {
    "olist": {
        "category_opportunity": {
            "label": "类目机会与商品推荐",
            "description": "分析近 90 天增长、卖家密度、评分和运费效率，推荐商品。",
            "task": (
                "分析近90天增长快、卖家密度较低且评价较好的类目，"
                "推荐12个商品并生成经营报告。"
            ),
            "tools": [
                "profile_dataset",
                "analyze_categories",
                "rank_products",
                "analyze_trend",
                "generate_insights",
                "export_report",
            ],
        },
        "quality_check": {
            "label": "数据质量体检",
            "description": "检查多表关联、缺失类目、重复评价和日期质量。",
            "task": "检查 Olist 多表数据质量并生成质量体检报告。",
            "tools": [
                "profile_dataset",
                "generate_insights",
                "export_report",
            ],
        },
        "performance_review": {
            "label": "增长与履约复盘",
            "description": "分析整体 GMV、类目增长、趋势和延迟交付风险。",
            "task": "分析近期经营增长、趋势和履约风险并生成复盘报告。",
            "tools": [
                "profile_dataset",
                "analyze_categories",
                "analyze_trend",
                "generate_insights",
                "export_report",
            ],
        },
    },
    "generic": {
        "business_overview": {
            "label": "业务经营总览",
            "description": "分析核心数值指标、时间趋势和业务维度表现。",
            "task": "分析核心数值指标、时间趋势和不同维度的表现并生成报告。",
            "tools": [
                "profile_dataset",
                "calculate_overview",
                "analyze_trend",
                "analyze_breakdown",
                "generate_insights",
                "export_report",
            ],
        },
        "quality_check": {
            "label": "数据质量体检",
            "description": "检查字段类型、空值、重复行和异常值。",
            "task": "检查上传数据的字段类型、空值、重复行和异常值并生成报告。",
            "tools": [
                "profile_dataset",
                "calculate_overview",
                "generate_insights",
                "export_report",
            ],
        },
        "trend_review": {
            "label": "趋势与结构分析",
            "description": "重点分析核心指标月度趋势和业务维度结构。",
            "task": "分析核心指标的月度趋势、维度结构和异常变化并生成报告。",
            "tools": [
                "profile_dataset",
                "calculate_overview",
                "analyze_trend",
                "analyze_breakdown",
                "generate_insights",
                "export_report",
            ],
        },
        "sales_forecast": {
            "label": "销售额预测建模",
            "description": "长历史优先使用周度数据，比较简单基线和模型，滚动验证后独立留出测试。",
            "task": "训练销售额预测模型，评估回测误差并生成未来预测。",
            "tools": [
                "profile_dataset",
                "calculate_overview",
                "analyze_trend",
                "train_forecast",
                "generate_insights",
                "export_report",
            ],
        },
    },
}


def get_templates(kind: str) -> dict[str, dict[str, Any]]:
    return ANALYSIS_TEMPLATES.get(kind, {})


def get_template(kind: str, template_id: str) -> dict[str, Any] | None:
    return get_templates(kind).get(template_id)

