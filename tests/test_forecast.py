from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.forecast import train_forecast_model


def test_weekly_rolling_validation_and_holdout(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    dates = pd.date_range("2020-01-01", periods=1_600, freq="D")
    trend = np.linspace(900, 1_500, len(dates))
    yearly = 180 * np.sin(2 * math.pi * np.arange(len(dates)) / 365.25)
    weekly = 70 * np.sin(2 * math.pi * np.arange(len(dates)) / 7)
    noise = rng.normal(0, 35, len(dates))
    frame = pd.DataFrame(
        {
            "date": dates,
            "sales": np.maximum(0, trend + yearly + weekly + noise),
        }
    )

    result = train_forecast_model(
        frame,
        date_column="date",
        target_column="sales",
        horizon=0,
        model_path=tmp_path / "forecast.joblib",
    )

    assert result["frequency"] == "weekly"
    assert result["seasonal_lag"] == 52
    assert result["validation_folds"] == 13
    assert result["holdout_periods"] >= 13
    assert result["horizon_periods"] == 12
    assert result["horizon_days"] == 84
    assert result["best_baseline_name"].startswith(
        ("seasonal_naive_", "moving_average_")
    )
    candidate_names = {
        item["name"] for item in result["candidate_details"]
    }
    assert "random_forest" in candidate_names
    assert "hist_gradient_boosting" in candidate_names
    assert "seasonal_naive_52" in candidate_names
    assert len(result["forecast"]) == 12
    assert len(result["backtest"]) == result["holdout_periods"]
    assert result["forecast"][0]["forecast_date"] > result["backtest"][-1][
        "date"
    ]
    assert (tmp_path / "forecast.joblib").exists()
