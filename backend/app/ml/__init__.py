"""Machine learning forecasting and stockout intelligence package."""

from app.ml.config import MLConfig
from app.ml.confidence import assess_prediction_confidence
from app.ml.dataset_builder import chronological_split
from app.ml.evaluation import compute_mae, compute_rmse, compute_wape, evaluate_predictions
from app.ml.explanations import build_stockout_explanation
from app.ml.feature_engineering import build_single_step_feature_row, build_time_series_features
from app.ml.forecasting import (
    DemandForecastingEngine,
    ExponentialSmoothingForecaster,
    MovingAverageForecaster,
    RandomForestDemandForecaster,
)
from app.ml.model_registry import ModelRegistry
from app.ml.preprocessing import preprocess_consumption_series
from app.ml.stockout_predictor import StockoutPredictor

__all__ = [
    "MLConfig",
    "ModelRegistry",
    "StockoutPredictor",
    "DemandForecastingEngine",
    "MovingAverageForecaster",
    "ExponentialSmoothingForecaster",
    "RandomForestDemandForecaster",
    "preprocess_consumption_series",
    "build_time_series_features",
    "build_single_step_feature_row",
    "chronological_split",
    "compute_mae",
    "compute_rmse",
    "compute_wape",
    "evaluate_predictions",
    "assess_prediction_confidence",
    "build_stockout_explanation",
]
