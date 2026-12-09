"""Forecasting evaluation metrics (MAE, RMSE, WAPE) with safe zero-demand handling."""

import math
from typing import Iterable
import numpy as np


def compute_mae(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    if yt.size == 0:
        return 0.0
    return round(float(np.mean(np.abs(yt - yp))), 4)


def compute_rmse(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    if yt.size == 0:
        return 0.0
    return round(float(np.sqrt(np.mean((yt - yp) ** 2))), 4)


def compute_wape(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    """
    Compute Weighted Absolute Percentage Error safely when total actual demand is zero.

    Returns 0.0 when both total actual and total predicted demand are zero, or 1.0 when
    actual demand is zero while predicted demand is positive (avoids division by zero).
    """
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    if yt.size == 0:
        return 0.0
    denom = float(np.sum(np.abs(yt)))
    num = float(np.sum(np.abs(yt - yp)))
    if denom == 0.0:
        return 0.0 if num == 0.0 else 1.0
    val = num / denom
    if math.isnan(val) or math.isinf(val):
        return 1.0
    return round(val, 4)


def evaluate_predictions(y_true: Iterable[float], y_pred: Iterable[float]) -> dict[str, float]:
    """Return MAE, RMSE, and WAPE metrics for an actual vs predicted series."""
    yt = list(y_true)
    yp = list(y_pred)
    return {
        "mae": compute_mae(yt, yp),
        "rmse": compute_rmse(yt, yp),
        "wape": compute_wape(yt, yp),
    }
