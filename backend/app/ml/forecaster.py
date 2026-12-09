"""Compatibility re-export for DemandForecastingEngine."""
from app.ml.forecasting import (
    DemandForecastingEngine,
    ExponentialSmoothingForecaster,
    MovingAverageForecaster,
    RandomForestDemandForecaster,
    TrainedForecastBundle,
)

__all__ = [
    "DemandForecastingEngine",
    "ExponentialSmoothingForecaster",
    "MovingAverageForecaster",
    "RandomForestDemandForecaster",
    "TrainedForecastBundle",
]
