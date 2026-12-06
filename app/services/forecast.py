from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.services.serialization import records


@dataclass(frozen=True)
class CandidateSpec:
    name: str
    kind: str
    complexity: int
    column: str | None = None
    columns: tuple[str, ...] = ()
    estimator: Any = None


def _feature_row(
    history: pd.Series,
    next_date: pd.Timestamp,
    lags: list[int],
    windows: list[int],
) -> dict[str, float]:
    values = history.to_numpy(dtype=float)
    features = {
        f"lag_{lag}": float(values[-lag]) for lag in lags
    }
    for window in windows:
        features[f"rolling_mean_{window}"] = float(
            np.mean(values[-window:])
        )
        features[f"rolling_std_{window}"] = float(
            np.std(values[-window:])
        )
    week_of_year = int(next_date.isocalendar().week)
    week_angle = 2 * math.pi * (week_of_year - 1) / 52.1775
    features.update(
        {
            "day_of_week": float(next_date.dayofweek),
            "day_of_month": float(next_date.day),
            "month": float(next_date.month),
            "quarter": float(next_date.quarter),
            "week_of_year": float(week_of_year),
            "week_sin": float(math.sin(week_angle)),
            "week_cos": float(math.cos(week_angle)),
            "is_weekend": float(next_date.dayofweek >= 5),
            "time_index": float(len(values)),
        }
    )
    for month in range(1, 13):
        features[f"month_{month}"] = float(next_date.month == month)
    return features


def _build_feature_frame(
    series: pd.Series,
    lags: list[int],
    windows: list[int],
) -> tuple[pd.DataFrame, pd.Series, pd.DatetimeIndex]:
    max_lag = max(lags)
    feature_rows: list[dict[str, float]] = []
    targets: list[float] = []
    dates: list[pd.Timestamp] = []
    for position in range(max_lag, len(series)):
        history = series.iloc[:position]
        next_date = pd.Timestamp(series.index[position])
        feature_rows.append(
            _feature_row(history, next_date, lags, windows)
        )
        targets.append(float(series.iloc[position]))
        dates.append(next_date)
    return (
        pd.DataFrame(feature_rows),
        pd.Series(targets, name="target"),
        pd.DatetimeIndex(dates),
    )


def _metrics(actual: np.ndarray, prediction: np.ndarray) -> dict[str, float]:
    actual = np.asarray(actual, dtype=float)
    prediction = np.asarray(prediction, dtype=float)
    denominator = float(np.abs(actual).sum())
    error = np.abs(actual - prediction)
    r2 = float(r2_score(actual, prediction)) if len(actual) > 1 else 0.0
    if not math.isfinite(r2):
        r2 = 0.0
    return {
        "wape": float(error.sum() / denominator) if denominator else 0.0,
        "mae": float(mean_absolute_error(actual, prediction)),
        "rmse": float(math.sqrt(mean_squared_error(actual, prediction))),
        "r2": r2,
    }


def _candidate_specs(
    feature_columns: list[str],
    seasonal_lag: int,
    primary_window: int,
    selection_rows: int,
) -> list[CandidateSpec]:
    month_columns = tuple(
        column for column in feature_columns if column.startswith("month_")
    )
    specs = [
        CandidateSpec(
            name=f"seasonal_naive_{seasonal_lag}",
            kind="baseline",
            complexity=0,
            column=f"lag_{seasonal_lag}",
        ),
        CandidateSpec(
            name=f"moving_average_{primary_window}",
            kind="baseline",
            complexity=0,
            column=f"rolling_mean_{primary_window}",
        ),
        CandidateSpec(
            name="trend_month_ridge",
            kind="model",
            complexity=1,
            columns=("time_index", *month_columns),
            estimator=make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
        ),
        CandidateSpec(
            name="ridge_all_features",
            kind="model",
            complexity=2,
            columns=tuple(feature_columns),
            estimator=make_pipeline(StandardScaler(), Ridge(alpha=5.0)),
        ),
    ]
    if selection_rows >= 100:
        specs.extend(
            [
                CandidateSpec(
                    name="random_forest",
                    kind="model",
                    complexity=3,
                    columns=tuple(feature_columns),
                    estimator=RandomForestRegressor(
                        n_estimators=220,
                        max_depth=7,
                        min_samples_leaf=4,
                        random_state=42,
                        n_jobs=1,
                    ),
                ),
                CandidateSpec(
                    name="hist_gradient_boosting",
                    kind="model",
                    complexity=3,
                    columns=tuple(feature_columns),
                    estimator=HistGradientBoostingRegressor(
                        learning_rate=0.05,
                        max_iter=220,
                        max_leaf_nodes=12,
                        min_samples_leaf=6,
                        l2_regularization=0.2,
                        random_state=42,
                    ),
                ),
            ]
        )
    return specs


def _fit_predict(
    spec: CandidateSpec,
    train_features: pd.DataFrame,
    train_target: pd.Series,
    test_features: pd.DataFrame,
) -> tuple[np.ndarray, Any]:
    if spec.kind == "baseline":
        if not spec.column:
            raise ValueError(f"Baseline {spec.name} 缺少预测列")
        prediction = test_features[spec.column].to_numpy(dtype=float)
        return np.clip(prediction, 0, None), None
    if spec.estimator is None:
        raise ValueError(f"模型 {spec.name} 缺少估计器")
    estimator = clone(spec.estimator)
    columns = list(spec.columns)
    estimator.fit(train_features.loc[:, columns], train_target)
    prediction = estimator.predict(test_features.loc[:, columns])
    return np.clip(np.asarray(prediction, dtype=float), 0, None), estimator


def train_forecast_model(
    frame: pd.DataFrame,
    *,
    date_column: str,
    target_column: str,
    horizon: int = 0,
    model_path: Path,
) -> dict[str, Any]:
    working = frame[[date_column, target_column]].copy()
    working[date_column] = pd.to_datetime(
        working[date_column], errors="coerce"
    )
    working[target_column] = pd.to_numeric(
        working[target_column], errors="coerce"
    )
    working = working.dropna(subset=[date_column, target_column])
    if working.empty:
        raise ValueError("日期或目标指标没有有效数据")
    daily_series = (
        working.groupby(working[date_column].dt.floor("D"))[target_column]
        .sum()
        .sort_index()
        .asfreq("D", fill_value=0)
    )
    history_days = int((daily_series.index[-1] - daily_series.index[0]).days + 1)
    if history_days >= 300 and len(daily_series) >= 180:
        frequency = "weekly"
        series = (
            daily_series.resample("W-SUN")
            .sum()
            .asfreq("W-SUN", fill_value=0)
        )
        step = pd.Timedelta(weeks=1)
        periods = horizon or 12
        minimum_periods = 40
        if len(series) >= 78:
            lags = [1, 2, 4, 8, 52]
            windows = [4, 13, 26]
            seasonal_lag = 52
        else:
            lags = [1, 2, 4, 8]
            windows = [4, 8, 13]
            seasonal_lag = 4
    else:
        frequency = "daily"
        series = daily_series
        lags = [1, 7, 14, 28]
        windows = [7, 14, 28]
        step = pd.Timedelta(days=1)
        periods = horizon or 30
        minimum_periods = 60
        seasonal_lag = 7
    if len(series) < minimum_periods:
        raise ValueError(
            f"至少需要 {minimum_periods} 个连续周期才能训练预测模型"
        )
    features, target, feature_dates = _build_feature_frame(
        series, lags, windows
    )
    if len(features) < 28:
        raise ValueError("有效历史周期不足，无法完成滚动验证")

    holdout_periods = max(6, min(26, round(len(features) * 0.15)))
    split = len(features) - holdout_periods
    x_selection = features.iloc[:split].reset_index(drop=True)
    y_selection = target.iloc[:split].reset_index(drop=True)
    x_holdout = features.iloc[split:].reset_index(drop=True)
    y_holdout = target.iloc[split:].reset_index(drop=True)
    holdout_dates = feature_dates[split:]

    rolling_folds = min(13, max(4, len(x_selection) // 8))
    minimum_train = max(18, len(x_selection) - rolling_folds)
    candidate_specs = _candidate_specs(
        list(features.columns),
        seasonal_lag,
        windows[0],
        len(x_selection),
    )

    rolling_predictions: dict[str, np.ndarray] = {
        spec.name: np.zeros(rolling_folds, dtype=float)
        for spec in candidate_specs
    }
    candidate_errors: dict[str, str] = {}
    origins = range(minimum_train, minimum_train + rolling_folds)
    for fold_index, origin in enumerate(origins):
        fold_train_x = x_selection.iloc[:origin]
        fold_train_y = y_selection.iloc[:origin]
        fold_test_x = x_selection.iloc[origin : origin + 1]
        for spec in candidate_specs:
            if spec.name in candidate_errors:
                continue
            try:
                prediction, _ = _fit_predict(
                    spec, fold_train_x, fold_train_y, fold_test_x
                )
                rolling_predictions[spec.name][fold_index] = prediction[0]
            except Exception as exc:
                candidate_errors[spec.name] = str(exc)

    validation_actual = y_selection.iloc[
        minimum_train : minimum_train + rolling_folds
    ].to_numpy(dtype=float)
    candidate_records: list[dict[str, Any]] = []
    for spec in candidate_specs:
        error = candidate_errors.get(spec.name)
        if error:
            candidate_records.append(
                {
                    "name": spec.name,
                    "kind": spec.kind,
                    "complexity": spec.complexity,
                    "eligible": False,
                    "reason": error,
                    "rolling_wape": None,
                }
            )
            continue
        validation_metrics = _metrics(
            validation_actual, rolling_predictions[spec.name]
        )
        candidate_records.append(
            {
                "name": spec.name,
                "kind": spec.kind,
                "complexity": spec.complexity,
                "eligible": True,
                "reason": "",
                **validation_metrics,
            }
        )

    eligible_records = [
        item for item in candidate_records if item["eligible"]
    ]
    baseline_records = [
        item for item in eligible_records if item["kind"] == "baseline"
    ]
    best_baseline = min(baseline_records, key=lambda item: item["wape"])
    best_overall = min(eligible_records, key=lambda item: item["wape"])
    tolerance_records = [
        item
        for item in eligible_records
        if item["wape"] <= best_overall["wape"] * 1.05
    ]
    selected_record = min(
        tolerance_records,
        key=lambda item: (item["complexity"], item["wape"]),
    )
    if selected_record["kind"] == "baseline":
        selection_reason = "最佳候选落在基线附近，按简洁性原则选择基线"
    else:
        improvement = (
            best_baseline["wape"] - selected_record["wape"]
        ) / best_baseline["wape"] if best_baseline["wape"] else 0.0
        if improvement >= 0.02:
            selection_reason = (
                f"{selected_record['name']} 比最佳基线降低 "
                f"{improvement * 100:.1f}% WAPE"
            )
        else:
            selected_record = best_baseline
            selection_reason = (
                "模型相对最佳基线的改善不足 2%，按简洁性原则选择基线"
            )
    selected_spec = next(
        spec for spec in candidate_specs if spec.name == selected_record["name"]
    )

    holdout_predictions: dict[str, np.ndarray] = {}
    holdout_scores: dict[str, float] = {}
    for spec in candidate_specs:
        if not next(
            item["eligible"]
            for item in candidate_records
            if item["name"] == spec.name
        ):
            continue
        prediction, _ = _fit_predict(
            spec, x_selection, y_selection, x_holdout
        )
        holdout_predictions[spec.name] = prediction
        holdout_scores[spec.name] = _metrics(
            y_holdout.to_numpy(dtype=float), prediction
        )["wape"]

    selected_prediction = holdout_predictions[selected_spec.name]
    selected_metrics = _metrics(
        y_holdout.to_numpy(dtype=float), selected_prediction
    )
    baseline_prediction = holdout_predictions[best_baseline["name"]]
    baseline_metrics = _metrics(
        y_holdout.to_numpy(dtype=float), baseline_prediction
    )
    improvement_over_baseline = (
        baseline_metrics["wape"] - selected_metrics["wape"]
    ) / baseline_metrics["wape"] if baseline_metrics["wape"] else 0.0
    residual_std = float(
        np.std(y_holdout.to_numpy(dtype=float) - selected_prediction)
    )
    if not math.isfinite(residual_std):
        residual_std = selected_metrics["rmse"]

    for candidate in candidate_records:
        candidate["holdout_wape"] = holdout_scores.get(candidate["name"])
        candidate["selected"] = candidate["name"] == selected_spec.name

    future_history = series.copy()
    forecast_rows = []
    final_model = None
    if selected_spec.kind == "model":
        final_model = clone(selected_spec.estimator)
        columns = list(selected_spec.columns)
        final_model.fit(features.loc[:, columns], target)
    next_date = pd.Timestamp(series.index[-1]) + step
    for _ in range(periods):
        feature = _feature_row(future_history, next_date, lags, windows)
        if selected_spec.kind == "baseline":
            prediction = float(max(0, feature[selected_spec.column or ""]))
        else:
            row = pd.DataFrame([feature])
            prediction = float(
                max(0, final_model.predict(row.loc[:, columns])[0])
            )
        forecast_rows.append(
            {
                "forecast_date": next_date,
                "forecast": prediction,
                "lower": max(0, prediction - 1.96 * residual_std),
                "upper": prediction + 1.96 * residual_std,
            }
        )
        future_history.loc[next_date] = prediction
        next_date += step

    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": final_model,
            "model_name": selected_spec.name,
            "date_column": date_column,
            "target_column": target_column,
            "frequency": frequency,
            "last_date": str(series.index[-1].date()),
            "seasonal_lag": seasonal_lag,
            "lags": lags,
            "windows": windows,
        },
        model_path,
    )
    return {
        "model_name": selected_spec.name,
        "target": target_column,
        "frequency": frequency,
        "horizon_periods": periods,
        "horizon_days": periods * (
            30 if frequency == "monthly" else 7 if frequency == "weekly" else 1
        ),
        "training_periods": len(series),
        "training_days": int(
            (series.index[-1] - series.index[0]).days + 1
        ),
        "train_rows": len(x_selection),
        "test_rows": len(x_holdout),
        "validation_folds": rolling_folds,
        "holdout_periods": holdout_periods,
        "seasonal_lag": seasonal_lag,
        "validation_method": (
            f"扩展窗口滚动验证 {rolling_folds} 折；"
            f"最后 {holdout_periods} 个周期作为独立留出测试"
        ),
        "selection_policy": (
            "滚动验证最佳 WAPE 的 5% 内选择最简结构；"
            "模型改善不足 2% 时选择基线"
        ),
        "selection_reason": selection_reason,
        "best_baseline_name": best_baseline["name"],
        "best_baseline_validation_wape": best_baseline["wape"],
        "best_baseline_wape": baseline_metrics["wape"],
        "selected_validation_wape": selected_record["wape"],
        "improvement_over_baseline": improvement_over_baseline,
        "mae": selected_metrics["mae"],
        "rmse": selected_metrics["rmse"],
        "r2": selected_metrics["r2"],
        "wape": selected_metrics["wape"],
        "candidate_scores": {
            item["name"]: round(float(item["wape"]), 4)
            for item in eligible_records
        },
        "candidate_details": candidate_records,
        "forecast": records(pd.DataFrame(forecast_rows)),
        "backtest": records(
            pd.DataFrame(
                {
                    "date": holdout_dates,
                    "actual": y_holdout.to_numpy(),
                    "prediction": selected_prediction,
                }
            )
        ),
        "baseline_backtest": records(
            pd.DataFrame(
                {
                    "date": holdout_dates,
                    "actual": y_holdout.to_numpy(),
                    "prediction": baseline_prediction,
                }
            )
        ),
        "history": records(
            pd.DataFrame(
                {
                    "date": series.index,
                    "actual": series.to_numpy(),
                }
            ).tail(120)
        ),
        "model_path": str(model_path),
    }

