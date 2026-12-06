from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.services.serialization import records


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
    features.update(
        {
        "day_of_week": float(next_date.dayofweek),
        "day_of_month": float(next_date.day),
        "month": float(next_date.month),
        "quarter": float(next_date.quarter),
        "week_of_year": float(next_date.isocalendar().week),
        "is_weekend": float(next_date.dayofweek >= 5),
        "time_index": float(len(values)),
        }
    )
    return features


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
    if len(daily_series) >= 720:
        frequency = "monthly"
        series = (
            daily_series.resample("MS")
            .sum()
            .asfreq("MS", fill_value=0)
        )
        lags = [1, 2, 3, 6, 12]
        windows = [3, 6, 12]
        step = None
        periods = horizon or 3
        minimum_periods = 24
        minimum_test = 6
    elif len(daily_series) >= 180:
        frequency = "weekly"
        series = (
            daily_series.resample("W-SUN")
            .sum()
            .asfreq("W-SUN", fill_value=0)
        )
        lags = [1, 2, 4, 8]
        windows = [4, 12]
        step = pd.Timedelta(weeks=1)
        periods = horizon or 4
        minimum_periods = 24
        minimum_test = 8
    else:
        frequency = "daily"
        series = daily_series
        lags = [1, 7, 14, 28]
        windows = [7, 28]
        step = pd.Timedelta(days=1)
        periods = horizon or 30
        minimum_periods = 60
        minimum_test = 14
    if len(series) < minimum_periods:
        raise ValueError(
            f"至少需要 {minimum_periods} 个连续周期才能训练预测模型"
        )
    max_lag = max(lags)

    feature_rows = []
    targets = []
    for index in range(max_lag, len(series)):
        history = series.iloc[:index]
        next_date = series.index[index]
        feature_rows.append(
            _feature_row(history, next_date, lags, windows)
        )
        targets.append(float(series.iloc[index]))
    features = pd.DataFrame(feature_rows)
    target = pd.Series(targets)

    split = max(20, int(len(features) * 0.8))
    split = min(split, len(features) - minimum_test)
    x_train, x_test = features.iloc[:split], features.iloc[split:]
    y_train, y_test = target.iloc[:split], target.iloc[split:]

    primary_window = windows[0]
    seasonal_lag = 12 if frequency == "monthly" else 4 if frequency == "weekly" else 7
    candidates: list[dict[str, Any]] = [
        {
            "name": f"rolling_mean_{primary_window}",
            "kind": "baseline",
            "prediction": x_test[f"rolling_mean_{primary_window}"].to_numpy(),
        },
        {
            "name": f"seasonal_lag_{seasonal_lag}",
            "kind": "baseline",
            "prediction": x_test[f"lag_{seasonal_lag}"].to_numpy(),
        },
    ]
    fitted_candidates = {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=1.0)),
        "random_forest": RandomForestRegressor(
            n_estimators=250,
            max_depth=6,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=1,
        ),
        "hist_gradient_boosting": HistGradientBoostingRegressor(
            learning_rate=0.06,
            max_iter=250,
            max_leaf_nodes=15,
            l2_regularization=0.1,
            random_state=42,
        ),
    }
    for name, candidate in fitted_candidates.items():
        candidate.fit(x_train, y_train)
        candidates.append(
            {
                "name": name,
                "kind": "model",
                "model": candidate,
                "prediction": candidate.predict(x_test),
            }
        )

    test_values = y_test.to_numpy()
    for candidate in candidates:
        prediction = np.clip(candidate["prediction"], 0, None)
        denominator = float(np.abs(test_values).sum())
        candidate["wape"] = (
            float(np.abs(test_values - prediction).sum()) / denominator
            if denominator
            else 0
        )
        candidate["prediction"] = prediction
    selected = min(candidates, key=lambda item: item["wape"])
    backtest_prediction = selected["prediction"]
    model_name = selected["name"]
    mae = float(mean_absolute_error(y_test, backtest_prediction))
    rmse = float(math.sqrt(mean_squared_error(y_test, backtest_prediction)))
    r2 = float(r2_score(y_test, backtest_prediction)) if len(y_test) > 1 else 0
    actual_sum = float(np.abs(y_test).sum())
    wape = (
        float(np.abs(y_test.to_numpy() - backtest_prediction).sum()) / actual_sum
        if actual_sum
        else 0
    )
    residual_std = float(np.std(y_test.to_numpy() - backtest_prediction))

    future_history = series.copy()
    forecast_rows = []
    next_date = series.index[-1] + (
        pd.DateOffset(months=1) if frequency == "monthly" else step
    )
    for _ in range(periods):
        feature = _feature_row(future_history, next_date, lags, windows)
        if selected["kind"] == "baseline":
            prediction = float(max(0, feature[selected["name"]]))
        else:
            prediction = float(
                max(
                    0,
                    selected["model"].predict(pd.DataFrame([feature]))[0],
                )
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
        next_date += (
            pd.DateOffset(months=1) if frequency == "monthly" else step
        )

    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": selected.get("model"),
            "model_name": model_name,
            "date_column": date_column,
            "target_column": target_column,
            "frequency": frequency,
            "last_date": str(series.index[-1].date()),
        },
        model_path,
    )
    return {
        "model_name": model_name,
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
        "train_rows": len(x_train),
        "test_rows": len(x_test),
        "mae": mae,
        "rmse": rmse,
        "r2": r2,
        "wape": wape,
        "candidate_scores": {
            item["name"]: round(float(item["wape"]), 4)
            for item in candidates
        },
        "forecast": records(pd.DataFrame(forecast_rows)),
        "backtest": records(
            pd.DataFrame(
                {
                    "date": y_test.index.map(
                        lambda index: series.index[index + max_lag]
                    ),
                    "actual": y_test.to_numpy(),
                    "prediction": backtest_prediction,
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

