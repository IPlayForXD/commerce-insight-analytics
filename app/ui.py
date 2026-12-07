from __future__ import annotations

import time
import uuid
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st

from app.config import settings
from app.limits import (
    MAX_TABLE_ROWS,
    MAX_UPLOAD_BYTES,
    MAX_ZIP_FILES,
    MAX_ZIP_UNCOMPRESSED_BYTES,
)


st.set_page_config(
    page_title="电商经营数据分析与智能洞察",
    page_icon=":material/analytics:",
    layout="wide",
    initial_sidebar_state="expanded",
)

API = settings.api_base_url.rstrip("/")

if "client_session" not in st.session_state:
    st.session_state["client_session"] = uuid.uuid4().hex

if settings.demo_access_code:
    with st.sidebar:
        st.subheader("演示访问")
        access_code = st.text_input(
            "演示访问码",
            type="password",
            key="demo_access_code_input",
        )
        if not access_code:
            st.info("请输入演示访问码后继续使用。")
            st.stop()
        if access_code != settings.demo_access_code:
            st.error("演示访问码无效。")
            st.stop()
        st.session_state["demo_access_code"] = access_code


def request_headers() -> dict[str, str]:
    headers = {
        "X-Client-Session": st.session_state["client_session"],
    }
    access_code = st.session_state.get("demo_access_code")
    if access_code:
        headers["X-Demo-Access-Code"] = access_code
    return headers


def api_get(path: str, timeout: float = 20) -> tuple[object | None, str | None]:
    try:
        response = httpx.get(
            f"{API}{path}",
            headers=request_headers(),
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json(), None
    except Exception as exc:
        return None, str(exc)


def api_post(
    path: str,
    payload: dict,
    timeout: float = 300,
) -> tuple[object | None, str | None]:
    try:
        response = httpx.post(
            f"{API}{path}",
            json=payload,
            headers=request_headers(),
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json(), None
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail", str(exc))
        except Exception:
            detail = str(exc)
        return None, detail
    except Exception as exc:
        return None, str(exc)


def money(value: float | int | None) -> str:
    return f"¥{float(value or 0):,.0f}"


def money_compact(value: float | int | None) -> str:
    amount = float(value or 0)
    if amount >= 1_000_000:
        return f"¥{amount / 1_000_000:.2f}M"
    if amount >= 10_000:
        return f"¥{amount / 10_000:.1f}万"
    return f"¥{amount:,.0f}"


def number_compact(value: float | int | None) -> str:
    amount = float(value or 0)
    if abs(amount) >= 100_000_000:
        return f"{amount / 100_000_000:.2f}亿"
    if abs(amount) >= 10_000:
        return f"{amount / 10_000:.1f}万"
    return f"{amount:,.2f}"


health, health_error = api_get("/api/health")
datasets_data, datasets_error = api_get("/api/datasets")
api_online = health is not None
datasets = datasets_data if isinstance(datasets_data, list) else []

with st.sidebar:
    st.subheader("系统状态")
    if api_online:
        st.caption("FastAPI：在线")
        st.caption(
            "DeepSeek：已配置"
            if health.get("llm_enabled")
            else "DeepSeek：规则兜底"
        )
        st.caption(f"PostgreSQL：{health.get('database', 'unknown')}")
    else:
        st.error(f"API 未连接：{health_error}")
        st.stop()

    st.divider()
    st.subheader("数据源")
    if datasets:
        dataset_options = {
            (
                f"{item['name']} · "
                + (
                    f"{item['orders']:,} 订单"
                    if item.get("kind") == "olist"
                    else f"{item.get('rows', item['orders']):,} 行 × "
                    f"{item.get('columns', 0)} 列"
                )
            ): item["id"]
            for item in datasets
        }
        pending_dataset_label = st.session_state.get(
            "pending_dataset_label"
        )
        if pending_dataset_label:
            del st.session_state["pending_dataset_label"]
        if pending_dataset_label in dataset_options:
            st.session_state["dataset_select"] = pending_dataset_label
        selected_dataset_label = st.selectbox(
            "分析数据集",
            list(dataset_options),
            key="dataset_select",
        )
        selected_dataset_id = dataset_options[selected_dataset_label]
        selected_dataset = next(
            item for item in datasets if item["id"] == selected_dataset_id
        )
        if selected_dataset.get("kind") == "olist":
            st.caption(
                f"{selected_dataset['start_date']} 至 "
                f"{selected_dataset['end_date']}"
            )
        else:
            st.caption("通用 CSV / Excel 数据集")
    else:
        st.warning("没有可用数据集，请先运行下载脚本或上传 ZIP。")
        selected_dataset_id = None

    with st.expander("上传商务数据集", icon=":material/upload_file:"):
        st.info(
            "\n".join(
                [
                    f"- 文件不能超过 **{MAX_UPLOAD_BYTES // (1024 * 1024)} MB**。",
                    f"- 单表最多支持 **{MAX_TABLE_ROWS:,} 行**。",
                    (
                        f"- ZIP 最多包含 **{MAX_ZIP_FILES} 个 CSV/XLSX**，"
                        "解压后不能超过 "
                        f"**{MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB**。"
                    ),
                    "- 没有数值字段时，无法完成经营总览。",
                    "- 没有日期字段时，无法分析趋势或训练预测模型。",
                    "- 预测至少需要约 **40 个周度周期**或 **60 个日度周期**。",
                    (
                        f"- 每位访客每小时最多分析 "
                        f"**{settings.run_rate_limit_per_hour} 次**、上传 "
                        f"**{settings.upload_rate_limit_per_hour} 次**。"
                    ),
                ]
            ),
            title="上传与分析边界",
        )
        st.caption(
            "上传数据仅当前浏览器会话可见，并会保存在演示数据库中。"
        )
        uploaded = st.file_uploader(
            "选择 CSV、XLSX 或 ZIP",
            type=["csv", "xlsx", "zip"],
            key="upload_file",
            help=(
                "推荐包含日期和销售额字段；标准 Olist ZIP 会自动识别。"
            ),
        )
        st.caption("文件上传完成后会自动开始导入。")
        if uploaded is not None:
            upload_fingerprint = f"{uploaded.name}:{uploaded.size}"
            if (
                st.session_state.get("last_upload_fingerprint")
                != upload_fingerprint
            ):
                if uploaded.size > MAX_UPLOAD_BYTES:
                    st.session_state[
                        "last_upload_fingerprint"
                    ] = upload_fingerprint
                    st.error(
                        "文件不能超过 "
                        f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB。"
                    )
                else:
                    suffix = Path(uploaded.name).suffix.lower()
                    media_type = {
                        ".csv": "text/csv",
                        ".xlsx": (
                            "application/vnd.openxmlformats-officedocument."
                            "spreadsheetml.sheet"
                        ),
                        ".zip": "application/zip",
                    }.get(suffix, "application/octet-stream")
                    with st.status(
                        "正在解析文件并写入数据库，通常需要 5–30 秒…",
                        expanded=True,
                    ) as upload_status:
                        try:
                            response = httpx.post(
                                f"{API}/api/datasets/upload",
                                headers=request_headers(),
                                files={
                                    "file": (
                                        uploaded.name,
                                        uploaded.getvalue(),
                                        media_type,
                                    )
                                },
                                timeout=300,
                            )
                            response.raise_for_status()
                            imported = response.json()
                            if imported.get("kind") == "generic":
                                created = imported.get("datasets", [])
                                count = len(created)
                                notice = (
                                    f"导入成功：生成 {count} 个通用数据表。"
                                )
                                if created:
                                    item = created[0]
                                    st.session_state[
                                        "pending_dataset_label"
                                    ] = (
                                        f"{item['name']} · "
                                        f"{item['rows']:,} 行 × "
                                        f"{item['columns']} 列"
                                    )
                            else:
                                notice = "Olist 多表数据导入成功。"
                                st.session_state[
                                    "pending_dataset_label"
                                ] = (
                                    f"{imported['name']} · "
                                    f"{imported['orders']:,} 订单"
                                )
                            st.session_state[
                                "last_upload_fingerprint"
                            ] = upload_fingerprint
                            st.session_state["upload_notice"] = notice
                            upload_status.update(
                                label="导入完成",
                                state="complete",
                                expanded=False,
                            )
                            st.rerun()
                        except Exception as exc:
                            st.session_state[
                                "last_upload_fingerprint"
                            ] = upload_fingerprint
                            upload_status.update(
                                label="导入失败",
                                state="error",
                                expanded=True,
                            )
                            st.error(f"导入失败：{exc}")
        upload_notice = st.session_state.get("upload_notice")
        if upload_notice:
            del st.session_state["upload_notice"]
        if upload_notice:
            st.success(upload_notice)

st.title("电商经营数据分析与智能洞察")
st.caption(
    "支持 Olist 多表数据与任意 CSV/Excel，完成数据质检、PostgreSQL "
    "分析、业务指标、可视化与智能结论交付。"
)

if not datasets or selected_dataset_id is None:
    st.info("请先准备 Olist 数据。")
    st.stop()

with st.container(border=True):
    st.subheader("选择分析模板")
    templates_data, templates_error = api_get(
        f"/api/templates?dataset_id={selected_dataset_id}"
    )
    templates = templates_data if isinstance(templates_data, list) else []
    if templates_error or not templates:
        st.error(f"分析模板不可用：{templates_error or 'empty'}")
        st.stop()
    template_by_id = {item["id"]: item for item in templates}
    template_id = st.selectbox(
        "分析模板",
        list(template_by_id),
        format_func=lambda item: template_by_id[item]["label"],
        key=f"template_{selected_dataset_id}",
    )
    selected_template = template_by_id[template_id]
    st.caption(selected_template["description"])
    st.caption("系统只执行服务端白名单模板，不接受自由文本任务。")
    submitted = st.button(
        "运行模板分析",
        type="primary",
        width="stretch",
        icon=":material/insights:",
        key="run_template",
    )

if submitted:
    started = time.perf_counter()
    with st.status(
        "正在执行数据画像、SQL 分析与经营洞察，首次通常需要 15–30 秒…",
        expanded=True,
    ) as status:
        payload, error = api_post(
            "/api/runs",
            {
                "dataset_id": selected_dataset_id,
                "template_id": template_id,
            },
        )
        elapsed = time.perf_counter() - started
        if error:
            status.update(label="分析失败", state="error", expanded=True)
            st.error(error)
        else:
            status.update(
                label=f"分析完成，用时 {elapsed:.1f} 秒",
                state="complete",
                expanded=False,
            )
            st.session_state["current_run_id"] = payload["run"]["id"]

run_id = st.session_state.get("current_run_id")
if not run_id:
    columns = st.columns(4)
    cards = [
        ("数据质量", "检查缺失、重复、孤儿关联和日期异常"),
        ("SQL 分析", "订单、明细、商品、卖家、评价多表联查"),
        ("经营看板", "GMV、增长、客单价、履约与评价"),
        ("智能交付", "DeepSeek 经营结论及 Excel/HTML 报告"),
    ]
    for column, (title, body) in zip(columns, cards):
        with column:
            with st.container(border=True, height="stretch"):
                st.markdown(f"**{title}**")
                st.caption(body)
    st.info("运行一次分析后，这里会展示 KPI、类目机会图、商品推荐和完整流程。")
    st.stop()

run_payload, run_error = api_get(f"/api/runs/{run_id}")
if run_error:
    st.error(run_error)
    st.stop()

run = run_payload["run"]
result = run_payload.get("result") or {}
kpis = result.get("kpis") or {}
categories = pd.DataFrame(result.get("categories") or [])
products = pd.DataFrame(result.get("products") or [])
trend = pd.DataFrame(result.get("trend") or [])
quality = (result.get("profile") or {}).get("quality") or {}

if result.get("mode") == "generic":
    columns = pd.DataFrame(result.get("columns") or [])
    for column in columns.select_dtypes(include=["object"]).columns:
        columns[column] = columns[column].map(
            lambda value: (
                "" if value is None or value is pd.NA else str(value)
            )
        )
    breakdown = pd.DataFrame(result.get("breakdown") or [])
    mapping_rows = [
        {
            "业务含义": role,
            "原始字段": item["original"],
            "内部列": item["column"],
            "置信度": item["confidence"],
        }
        for role, item in (result.get("mapping") or {}).items()
    ]
    st.subheader("通用数据分析总览")
    generic_metrics = st.columns(6)
    generic_metrics[0].metric("数据行数", f"{int(kpis.get('rows') or 0):,}")
    generic_metrics[1].metric("字段数", int(kpis.get("columns") or 0))
    generic_metrics[2].metric(
        f"{kpis.get('measure_name', '核心指标')}合计",
        number_compact(kpis.get("measure_sum")),
    )
    generic_metrics[3].metric(
        "空值率", f"{float(kpis.get('null_rate') or 0):.2f}%"
    )
    generic_metrics[4].metric(
        "重复行", f"{int(kpis.get('duplicate_rows') or 0):,}"
    )
    generic_metrics[5].metric(
        "异常值行", f"{int(kpis.get('outlier_rows') or 0):,}"
    )
    if run.get("summary"):
        with st.container(border=True):
            st.subheader("智能分析结论")
            st.markdown(run["summary"])

    generic_tabs = st.tabs(
        ["字段映射", "趋势", "维度拆解", "预测模型", "分析流程", "报告下载"]
    )
    with generic_tabs[0]:
        st.dataframe(
            pd.DataFrame(mapping_rows),
            hide_index=True,
            alt="系统推断的日期、金额、商品、类目、地区等业务字段映射",
        )
        st.dataframe(
            columns,
            hide_index=True,
            alt="上传数据集的字段类型、空值、唯一值和数值统计画像",
        )
    with generic_tabs[1]:
        if trend.empty:
            st.info("未识别到可分析的日期字段。")
        else:
            measure_name = kpis.get("measure_name")
            st.echarts_chart(
                {
                    "tooltip": {"trigger": "axis"},
                    "dataset": {"source": trend},
                    "xAxis": {"type": "time"},
                    "yAxis": {"type": "value", "name": measure_name},
                    "series": [
                        {
                            "type": "line",
                            "showSymbol": False,
                            "encode": {
                                "x": "metric_date",
                                "y": measure_name,
                            },
                        }
                    ],
                },
                alt=f"{measure_name}按时间变化的月度趋势",
            )
    with generic_tabs[2]:
        if breakdown.empty:
            st.info("未识别到适合拆分分析的类别、商品、地区或渠道字段。")
        else:
            st.dataframe(
                breakdown,
                hide_index=True,
                alt="核心指标按识别出的业务维度拆分结果",
            )
    with generic_tabs[3]:
        forecast = result.get("forecast") or {}
        if not forecast:
            st.info("当前模板未运行预测模型，请选择“销售额预测建模”模板。")
        else:
            model_labels = {
                "trend_month_ridge": "趋势 Ridge",
                "ridge_all_features": "全特征 Ridge",
                "moving_average_4": "4 周移动平均",
                "moving_average_7": "7 日移动平均",
                "seasonal_naive_7": "7 日季节朴素",
                "seasonal_naive_52": "去年同周",
                "seasonal_naive_4": "4 周季节朴素",
                "random_forest": "随机森林",
                "hist_gradient_boosting": "渐变提升",
            }
            selected_model = forecast.get("model_name", "-")
            forecast_metrics = st.columns(5)
            forecast_metrics[0].metric(
                "模型", model_labels.get(selected_model, selected_model)
            )
            forecast_metrics[1].metric(
                "留出测试 WAPE",
                f"{float(forecast.get('wape') or 0) * 100:.1f}%",
            )
            forecast_metrics[2].metric(
                "最佳基线 WAPE",
                f"{float(forecast.get('best_baseline_wape') or 0) * 100:.1f}%",
            )
            forecast_metrics[3].metric(
                "留出测试 R²", f"{float(forecast.get('r2') or 0):.3f}"
            )
            forecast_metrics[4].metric(
                "滚动验证",
                f"{int(forecast.get('validation_folds') or 0)} 折",
            )
            st.caption(
                f"粒度：{forecast.get('frequency', '-')} · "
                f"训练周期：{forecast.get('training_periods', '-')} · "
                f"独立留出：{forecast.get('holdout_periods', '-')} 个周期 · "
                f"MAE：{float(forecast.get('mae') or 0):,.2f} · "
                f"预测跨度：{int(forecast.get('horizon_days') or 0)} 天"
            )
            st.info(
                f"{forecast.get('validation_method', '')}。"
                f"选择规则：{forecast.get('selection_policy', '')}。"
                f"本次结果：{forecast.get('selection_reason', '')}。",
                title="评估口径",
            )
            candidate_details = forecast.get("candidate_details") or []
            if candidate_details:
                candidate_frame = pd.DataFrame(candidate_details)
                candidate_frame = candidate_frame[
                    [
                        "name",
                        "kind",
                        "complexity",
                        "wape",
                        "holdout_wape",
                        "selected",
                    ]
                ].rename(
                    columns={
                        "name": "候选模型",
                        "kind": "类型",
                        "complexity": "复杂度",
                        "wape": "滚动验证 WAPE",
                        "holdout_wape": "独立留出 WAPE",
                        "selected": "最终选择",
                    }
                )
                for column in ("滚动验证 WAPE", "独立留出 WAPE"):
                    candidate_frame[column] = candidate_frame[column].map(
                        lambda value: (
                            f"{float(value) * 100:.1f}%"
                            if pd.notna(value)
                            else "-"
                        )
                    )
                st.dataframe(
                    candidate_frame,
                    hide_index=True,
                    alt="候选模型滚动验证与独立留出测试误差对比",
                )
            backtest_frame = pd.DataFrame(forecast.get("backtest") or [])
            baseline_backtest = pd.DataFrame(
                forecast.get("baseline_backtest") or []
            )
            if not backtest_frame.empty and not baseline_backtest.empty:
                backtest_frame = backtest_frame.merge(
                    baseline_backtest[
                        ["date", "prediction"]
                    ].rename(columns={"prediction": "baseline"}),
                    on="date",
                    how="left",
                )
                with st.expander("独立留出测试明细"):
                    st.echarts_chart(
                        {
                            "tooltip": {"trigger": "axis"},
                            "legend": {},
                            "dataset": {"source": backtest_frame},
                            "xAxis": {"type": "time"},
                            "yAxis": {"type": "value"},
                            "series": [
                                {
                                    "type": "line",
                                    "name": "实际值",
                                    "encode": {"x": "date", "y": "actual"},
                                },
                                {
                                    "type": "line",
                                    "name": "选中模型",
                                    "encode": {
                                        "x": "date",
                                        "y": "prediction",
                                    },
                                },
                                {
                                    "type": "line",
                                    "name": "最佳基线",
                                    "lineStyle": {"type": "dashed"},
                                    "encode": {"x": "date", "y": "baseline"},
                                },
                            ],
                        },
                        alt="独立留出窗口中实际值、选中模型和最佳基线的对比",
                    )
                    st.dataframe(
                        backtest_frame,
                        hide_index=True,
                        alt="独立留出窗口的实际值、模型预测和基线预测明细",
                    )
            forecast_frame = pd.DataFrame(forecast.get("forecast") or [])
            if not forecast_frame.empty:
                st.echarts_chart(
                    {
                        "tooltip": {"trigger": "axis"},
                        "legend": {},
                        "dataset": {"source": forecast_frame},
                        "xAxis": {"type": "time"},
                        "yAxis": {"type": "value"},
                        "series": [
                            {
                                "type": "line",
                                "name": "预测值",
                                "encode": {
                                    "x": "forecast_date",
                                    "y": "forecast",
                                },
                            },
                            {
                                "type": "line",
                                "name": "预测下界",
                                "showSymbol": False,
                                "lineStyle": {"type": "dashed"},
                                "encode": {"x": "forecast_date", "y": "lower"},
                            },
                            {
                                "type": "line",
                                "name": "预测上界",
                                "showSymbol": False,
                                "lineStyle": {"type": "dashed"},
                                "encode": {"x": "forecast_date", "y": "upper"},
                            },
                        ],
                    },
                    alt="自动粒度的未来核心指标预测及近似预测区间",
                )
                st.dataframe(
                    forecast_frame,
                    hide_index=True,
                    alt="未来预测周期的预测值及近似上下界",
                )
    with generic_tabs[4]:
        for call in run_payload.get("tool_calls", []):
            with st.expander(
                f"{call['sequence']:02d} · {call['tool']} · "
                f"{float(call.get('duration_ms') or 0):.0f} ms",
                expanded=call["sequence"] <= 3,
            ):
                st.caption(call.get("input", {}).get("purpose", ""))
                if call.get("output"):
                    st.json(call["output"], expanded=False)
                if call.get("error"):
                    st.error(call["error"])
    with generic_tabs[5]:
        for artifact in run_payload.get("artifacts", []):
            content = httpx.get(
                f"{API}{artifact['url']}",
                headers=request_headers(),
                timeout=60,
            ).content
            st.download_button(
                f"下载 {artifact['name']}",
                data=content,
                file_name=artifact["name"],
                mime="application/octet-stream",
                width="stretch",
                key=f"generic_download_{artifact['id']}",
            )
    st.stop()

st.subheader("经营总览")
metrics = st.columns(6)
metrics[0].metric("近90天 GMV", money_compact(kpis.get("gmv")))
metrics[1].metric(
    "GMV 环比",
    f"{float(kpis.get('growth_rate') or 0) * 100:+.1f}%",
)
metrics[2].metric("订单量", f"{int(kpis.get('orders') or 0):,}")
metrics[3].metric("客单价", money(kpis.get("aov")))
metrics[4].metric(
    "平均评分",
    f"{float(kpis.get('avg_review') or 0):.2f}",
)
metrics[5].metric(
    "延迟交付率",
    f"{float(kpis.get('late_delivery_rate') or 0) * 100:.1f}%",
)

if run.get("summary"):
    with st.container(border=True):
        st.subheader("智能经营结论")
        st.markdown(run["summary"])

tabs = st.tabs(
    [
        "类目机会",
        "商品推荐",
        "经营趋势",
        "数据质量",
        "分析流程",
        "报告下载",
    ]
)

with tabs[0]:
    if categories.empty:
        st.info("没有类目分析结果。")
    else:
        scatter = categories[
            [
                "category",
                "growth_rate",
                "seller_density",
                "current_gmv",
                "avg_review",
                "opportunity_score",
            ]
        ].copy()
        scatter["growth_percent"] = scatter["growth_rate"] * 100
        st.echarts_chart(
            {
                "tooltip": {"trigger": "item"},
                "dataset": {"source": scatter},
                "xAxis": {
                    "type": "value",
                    "name": "每百单活跃卖家数",
                },
                "yAxis": {
                    "type": "value",
                    "name": "GMV 环比（%）",
                },
                "series": [
                    {
                        "type": "scatter",
                        "symbolSize": 16,
                        "encode": {
                            "x": "seller_density",
                            "y": "growth_percent",
                            "itemName": "category",
                            "tooltip": [
                                "current_gmv",
                                "avg_review",
                                "opportunity_score",
                            ],
                        },
                    }
                ],
            },
            alt="各类目的增长与卖家密度分布，右上区域代表高增长且供给相对分散",
        )
        category_view = categories[
            [
                "category",
                "current_gmv",
                "growth_rate",
                "current_orders",
                "current_sellers",
                "avg_review",
                "opportunity_score",
            ]
        ].copy()
        st.dataframe(
            category_view,
            hide_index=True,
            alt="类目 GMV、增长、订单、卖家数量、评分和机会评分排行",
        )

with tabs[1]:
    if products.empty:
        st.info("没有商品推荐结果。")
    else:
        st.dataframe(
            products,
            hide_index=True,
            alt="机会类目中按 GMV 排序的商品推荐明细",
        )

with tabs[2]:
    if trend.empty:
        st.info("没有趋势数据。")
    else:
        st.echarts_chart(
            {
                "tooltip": {"trigger": "axis"},
                "dataset": {"source": trend},
                "xAxis": {"type": "time"},
                "yAxis": {"type": "value", "name": "GMV"},
                "series": [
                    {
                        "type": "line",
                        "showSymbol": False,
                        "encode": {"x": "metric_date", "y": "gmv"},
                    }
                ],
            },
            alt="最近180天 GMV 日趋势",
        )

with tabs[3]:
    quality_columns = st.columns(4)
    quality_columns[0].metric(
        "质量评分",
        f"{float(quality.get('quality_score') or 0):.2f}",
    )
    quality_columns[1].metric(
        "重复订单",
        f"{int(quality.get('duplicate_orders') or 0):,}",
    )
    quality_columns[2].metric(
        "缺失类目",
        f"{int(quality.get('missing_product_categories') or 0):,}",
    )
    quality_columns[3].metric(
        "孤儿订单明细",
        f"{int(quality.get('orphan_order_items') or 0):,}",
    )
    st.json(quality, expanded=True)

with tabs[4]:
    for call in run_payload.get("tool_calls", []):
        icon = ":material/check_circle:" if call["status"] == "completed" else ":material/error:"
        with st.expander(
            f"{call['sequence']:02d} · {call['tool']} · "
            f"{float(call.get('duration_ms') or 0):.0f} ms",
            expanded=call["sequence"] <= 3,
        ):
            st.caption(call.get("input", {}).get("purpose", ""))
            if call.get("output"):
                st.json(call["output"], expanded=False)
            if call.get("error"):
                st.error(call["error"])

with tabs[5]:
    for artifact in run_payload.get("artifacts", []):
        try:
            content = httpx.get(
                f"{API}{artifact['url']}",
                headers=request_headers(),
                timeout=60,
            ).content
            st.download_button(
                f"下载 {artifact['name']}",
                data=content,
                file_name=artifact["name"],
                mime="application/octet-stream",
                width="stretch",
                key=f"download_{artifact['id']}",
            )
        except Exception as exc:
            st.caption(f"{artifact['name']} 暂不可下载：{exc}")

