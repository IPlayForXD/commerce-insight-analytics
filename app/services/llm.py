from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import settings
from app.services.serialization import json_safe


ALLOWED_TOOLS = [
    "profile_dataset",
    "analyze_categories",
    "rank_products",
    "analyze_trend",
    "generate_insights",
    "export_report",
]

TOOL_DESCRIPTIONS = {
    "profile_dataset": "检查数据规模、日期范围、商品数、类目数和数据质量。",
    "analyze_categories": "用 SQL 联表对比近90天与上一周期，计算类目增长、需求、卖家密度和机会分。",
    "rank_products": "在机会类目中筛选高销量、评价较好且运费合理的商品。",
    "analyze_trend": "分析日 GMV、订单趋势和近期异常波动。",
    "generate_insights": "根据真实指标生成经营结论和行动建议，不得编造数据。",
    "export_report": "生成 HTML、Excel、CSV 和 JSON 交付物。",
}


class DeepSeekClient:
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
            f"- {name}: {TOOL_DESCRIPTIONS[name]}" for name in ALLOWED_TOOLS
        )
        content = self._chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是电商经营数据 Agent 的有界规划器。"
                        "只能从工具白名单选择，不能生成或执行任意 SQL。"
                        "完整经营分析应按数据画像、类目机会、商品推荐、"
                        "趋势分析、经营总结、导出报告的顺序执行。"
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
            step["tool"]
            for step in parsed.get("steps", [])
            if isinstance(step, dict) and step.get("tool") in ALLOWED_TOOLS
        ]
        if "profile_dataset" not in selected:
            selected.insert(0, "profile_dataset")
        return {
            "planner": "deepseek",
            "reasoning_summary": parsed.get("reasoning_summary", ""),
            "steps": [
                {"tool": tool, "purpose": TOOL_DESCRIPTIONS[tool]}
                for tool in dedupe(selected)
            ],
        }

    def insights(
        self,
        task: str,
        kpis: dict[str, Any],
        categories: list[dict[str, Any]],
        products: list[dict[str, Any]],
        trend: dict[str, Any],
    ) -> str:
        return self._chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是电商经营分析助手。基于给定真实指标输出中文经营结论，"
                        "包括：核心变化、机会类目、推荐商品、履约风险、下一步动作。"
                        "不得编造输入中不存在的数字。控制在300字以内。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        json_safe({
                            "task": task,
                            "kpis": kpis,
                            "top_categories": categories[:5],
                            "top_products": products[:8],
                            "trend": trend,
                        }),
                        ensure_ascii=False,
                    ),
                },
            ],
            json_mode=False,
        ).strip()


def dedupe(items: list[str]) -> list[str]:
    result: list[str] = []
    for item in items:
        if item not in result:
            result.append(item)
    return result


def fallback_plan(task: str) -> dict[str, Any]:
    tools = ALLOWED_TOOLS
    if any(keyword in task for keyword in ("数据质量", "检查", "清洗")) and not any(
        keyword in task for keyword in ("机会", "商品", "趋势", "报告", "分析")
    ):
        tools = ["profile_dataset", "export_report"]
    return {
        "planner": "fallback",
        "reasoning_summary": "按本地规则执行可审计的电商经营分析链路。",
        "steps": [
            {"tool": tool, "purpose": TOOL_DESCRIPTIONS[tool]} for tool in tools
        ],
    }

