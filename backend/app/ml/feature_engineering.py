"""Leak-free time-series, trend, calendar, and inventory feature engineering."""

from datetime import date
from typing import Any, Optional
import numpy as np
import pandas as pd

FEATURE_COLUMNS: list[str] = [
    "rolling_mean_7",
    "rolling_mean_14",
    "rolling_mean_30",
    "rolling_std_7",
    "rolling_std_30",
    "lag_1",
    "lag_7",
    "lag_14",
    "lag_30",
    "recent_demand_growth",
    "consumption_variability",
    "trend_direction",
    "weekly_seasonality",
    "day_of_week",
    "day_of_month",
    "month",
    "is_weekend",
    "available_stock",
    "reserved_quantity",
    "avg_daily_consumption_ctx",
    "safety_stock",
    "lead_time_days",
]


def _compute_features_from_history_window(
    past_values: list[float],
    target_date: date,
    inventory_context: Optional[dict[str, float]] = None,
) -> dict[str, float]:
    """Compute strictly past-only features for a single target date (zero future leakage)."""
    ctx = inventory_context or {}
    n = len(past_values)
    arr = np.asarray(past_values, dtype=float) if n > 0 else np.asarray([0.0], dtype=float)

    w7 = arr[-7:]
    w14 = arr[-14:]
    w30 = arr[-30:]

    r_mean_7 = float(np.mean(w7))
    r_mean_14 = float(np.mean(w14))
    r_mean_30 = float(np.mean(w30))
    r_std_7 = float(np.std(w7, ddof=1)) if len(w7) > 1 else 0.0
    r_std_30 = float(np.std(w30, ddof=1)) if len(w30) > 1 else 0.0

    lag_1 = float(arr[-1]) if n >= 1 else 0.0
    lag_7 = float(arr[-7]) if n >= 7 else r_mean_7
    lag_14 = float(arr[-14]) if n >= 14 else r_mean_14
    lag_30 = float(arr[-30]) if n >= 30 else r_mean_30

    recent_growth = (r_mean_7 - r_mean_30) / max(r_mean_30, 0.1)
    variability = r_std_7 / max(r_mean_7, 0.1)
    trend_dir = r_mean_7 - r_mean_14
    weekly_seasonality = lag_7 / max(r_mean_30, 0.1)

    dow = float(target_date.weekday())
    return {
        "rolling_mean_7": round(r_mean_7, 4),
        "rolling_mean_14": round(r_mean_14, 4),
        "rolling_mean_30": round(r_mean_30, 4),
        "rolling_std_7": round(r_std_7, 4),
        "rolling_std_30": round(r_std_30, 4),
        "lag_1": round(lag_1, 4),
        "lag_7": round(lag_7, 4),
        "lag_14": round(lag_14, 4),
        "lag_30": round(lag_30, 4),
        "recent_demand_growth": round(recent_growth, 4),
        "consumption_variability": round(variability, 4),
        "trend_direction": round(trend_dir, 4),
        "weekly_seasonality": round(weekly_seasonality, 4),
        "day_of_week": dow,
        "day_of_month": float(target_date.day),
        "month": float(target_date.month),
        "is_weekend": 1.0 if dow >= 5 else 0.0,
        "available_stock": float(ctx.get("available_stock", 0.0)),
        "reserved_quantity": float(ctx.get("reserved_quantity", 0.0)),
        "avg_daily_consumption_ctx": float(ctx.get("avg_daily_consumption", r_mean_30)),
        "safety_stock": float(ctx.get("safety_stock", 0.0)),
        "lead_time_days": float(ctx.get("lead_time_days", 5.0)),
    }


def build_time_series_features(
    series_df: pd.DataFrame,
    inventory_context: Optional[dict[str, float]] = None,
) -> pd.DataFrame:
    """
    Generate shifted rolling, lag, trend, calendar, and inventory features without target leakage.

    Row i uses only observations strictly prior to index i (`series[:i]`).
    """
    if series_df.empty:
        return pd.DataFrame(columns=["date", "target", *FEATURE_COLUMNS])

    df = series_df.sort_values("date").reset_index(drop=True)
    ctx = inventory_context or {}

    # Shifted historical consumption series (strictly t-1 and earlier)
    shifted = df["units_consumed"].shift(1)

    feat = pd.DataFrame()
    feat["date"] = df["date"]
    feat["target"] = df["units_consumed"].astype(float)

    feat["rolling_mean_7"] = shifted.rolling(7, min_periods=1).mean()
    feat["rolling_mean_14"] = shifted.rolling(14, min_periods=1).mean()
    feat["rolling_mean_30"] = shifted.rolling(30, min_periods=1).mean()
    feat["rolling_std_7"] = shifted.rolling(7, min_periods=2).std().fillna(0.0)
    feat["rolling_std_30"] = shifted.rolling(30, min_periods=2).std().fillna(0.0)

    feat["lag_1"] = shifted
    feat["lag_7"] = df["units_consumed"].shift(7).fillna(feat["rolling_mean_7"])
    feat["lag_14"] = df["units_consumed"].shift(14).fillna(feat["rolling_mean_14"])
    feat["lag_30"] = df["units_consumed"].shift(30).fillna(feat["rolling_mean_30"])

    feat["recent_demand_growth"] = (feat["rolling_mean_7"] - feat["rolling_mean_30"]) / feat["rolling_mean_30"].clip(lower=0.1)
    feat["consumption_variability"] = feat["rolling_std_7"] / feat["rolling_mean_7"].clip(lower=0.1)
    feat["trend_direction"] = feat["rolling_mean_7"] - feat["rolling_mean_14"]
    feat["weekly_seasonality"] = feat["lag_7"] / feat["rolling_mean_30"].clip(lower=0.1)

    dates_dt = pd.to_datetime(feat["date"])
    feat["day_of_week"] = dates_dt.dt.weekday.astype(float)
    feat["day_of_month"] = dates_dt.dt.day.astype(float)
    feat["month"] = dates_dt.dt.month.astype(float)
    feat["is_weekend"] = (feat["day_of_week"] >= 5).astype(float)

    feat["available_stock"] = float(ctx.get("available_stock", 0.0))
    feat["reserved_quantity"] = float(ctx.get("reserved_quantity", 0.0))
    feat["avg_daily_consumption_ctx"] = float(ctx.get("avg_daily_consumption", 0.0))
    feat["safety_stock"] = float(ctx.get("safety_stock", 0.0))
    feat["lead_time_days"] = float(ctx.get("lead_time_days", 5.0))

    # Drop the very first row (t=0) where shifted lag_1 is NaN (no prior observation exists)
    feat = feat.dropna(subset=["lag_1"]).reset_index(drop=True)
    return feat


def build_single_step_feature_row(
    past_values: list[float],
    target_date: date,
    inventory_context: Optional[dict[str, float]] = None,
) -> pd.DataFrame:
    """Create a 1-row DataFrame aligned with FEATURE_COLUMNS for recursive inference."""
    row = _compute_features_from_history_window(past_values, target_date, inventory_context)
    return pd.DataFrame([[row[col] for col in FEATURE_COLUMNS]], columns=FEATURE_COLUMNS)
