"""Transparent prediction confidence assessment (uncalibrated reliability indicator)."""

from typing import Any
import numpy as np
import pandas as pd


def assess_prediction_confidence(
    series_df: pd.DataFrame,
    data_quality: dict[str, Any],
    validation_metrics: dict[str, float],
    horizon_days: int,
    fallback_used: bool = False,
) -> dict[str, Any]:
    """
    Compute a transparent, uncalibrated model reliability indicator from data quality and validation error.

    Explicitly marks `is_calibrated_probability = False` so the score is never misrepresented
    as a statistically calibrated probability.
    """
    observed_days = int(data_quality.get("observed_days", 0))
    completeness = float(data_quality.get("completeness_ratio", 0.0))
    wape = float(validation_metrics.get("wape", 1.0))

    values = series_df["units_consumed"].astype(float).to_numpy() if not series_df.empty else np.asarray([0.0])
    mean_val = float(np.mean(values)) if values.size > 0 else 0.0
    std_val = float(np.std(values, ddof=1)) if values.size > 1 else 0.0
    cv = round(std_val / max(mean_val, 0.1), 4) if mean_val > 0 else 0.0

    # Weighted reliability components (0.0 to 1.0)
    history_factor = min(1.0, observed_days / 90.0)
    completeness_factor = max(0.0, min(1.0, completeness))
    validation_factor = max(0.0, min(1.0, 1.0 - min(wape, 1.0))) if not fallback_used else 0.45
    stability_factor = max(0.2, min(1.0, 1.0 - min(cv, 0.8)))
    horizon_factor = 1.0 if horizon_days <= 7 else (0.92 if horizon_days <= 14 else 0.82)

    raw_score = (
        0.30 * history_factor
        + 0.20 * completeness_factor
        + 0.25 * validation_factor
        + 0.15 * stability_factor
        + 0.10 * horizon_factor
    )
    score = round(max(0.05, min(0.99, raw_score)), 4)

    if observed_days < 21 or fallback_used or score < 0.50:
        category = "LOW"
    elif score >= 0.75 and observed_days >= 60:
        category = "HIGH"
    else:
        category = "MEDIUM"

    reasons: list[str] = []
    if observed_days < 30:
        reasons.append(f"Limited observation history ({observed_days} days).")
    else:
        reasons.append(f"{observed_days} historical days observed (completeness {round(completeness * 100, 1)}%).")
    if cv > 0.35:
        reasons.append(f"Elevated consumption variability (CV={cv:.2f}).")
    if fallback_used:
        reasons.append("Fallback baseline used due to insufficient history for ML training.")
    else:
        reasons.append(f"Validation WAPE={wape:.2%}, RMSE={validation_metrics.get('rmse', 0.0):.2f}.")
    if horizon_days >= 30:
        reasons.append("30-day multi-step rollout carries higher forecast uncertainty than 7-day window.")

    return {
        "confidence_category": category,
        "confidence_score": score,
        "is_calibrated_probability": False,
        "reliability_label": "Estimated Model Reliability Indicator (uncalibrated)",
        "data_quality_indicators": {
            **data_quality,
            "coefficient_of_variation": cv,
        },
        "uncertainty_explanation": " ".join(reasons),
    }
