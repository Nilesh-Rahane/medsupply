"""Multi-model demand forecasting engine with chronological model selection and recursive rollout."""

from dataclasses import dataclass
from datetime import date, timedelta
import logging
from typing import Any, Optional
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from app.ml.config import MLConfig
from app.ml.dataset_builder import chronological_split
from app.ml.evaluation import evaluate_predictions
from app.ml.feature_engineering import (
    FEATURE_COLUMNS,
    build_single_step_feature_row,
    build_time_series_features,
)

logger = logging.getLogger(__name__)


@dataclass
class TrainedForecastBundle:
    """Versioned trained model bundle selected from chronological validation."""

    selected_model_name: str
    model_version: str
    model_object: Any
    validation_metrics: dict[str, float]
    test_metrics: dict[str, float]
    all_model_comparison: dict[str, dict[str, dict[str, float]]]
    split_summary: dict[str, Any]
    residual_std: float
    inventory_context: dict[str, float]
    fallback_used: bool
    fallback_reason: Optional[str] = None


class MovingAverageForecaster:
    """MODEL A: Rolling moving average baseline."""

    name = "moving_average"

    def __init__(self, window: int = 7) -> None:
        self.window = window

    def predict_series_stepwise(self, history: list[float], steps: int) -> list[float]:
        buf = list(history) if history else [0.0]
        preds: list[float] = []
        for _ in range(steps):
            val = max(0.0, float(np.mean(buf[-self.window :])))
            preds.append(round(val, 2))
            buf.append(val)
        return preds


class ExponentialSmoothingForecaster:
    """MODEL B: Simple Exponential Smoothing with training-derived weekday factors."""

    name = "exponential_smoothing"

    def __init__(self, alpha: float = 0.30) -> None:
        self.alpha = alpha
        self.weekday_factors: dict[int, float] = {d: 1.0 for d in range(7)}

    def fit(self, train_df: pd.DataFrame) -> "ExponentialSmoothingForecaster":
        if train_df.empty:
            return self
        overall_mean = float(train_df["units_consumed"].mean())
        if overall_mean > 0:
            dates_dt = pd.to_datetime(train_df["date"])
            grouped = train_df.assign(dow=dates_dt.dt.weekday).groupby("dow")["units_consumed"].mean()
            for dow in range(7):
                if dow in grouped.index:
                    factor = float(grouped.loc[dow]) / overall_mean
                    self.weekday_factors[dow] = max(0.5, min(1.5, factor))
        return self

    def _smooth_level(self, values: list[float]) -> float:
        if not values:
            return 0.0
        level = float(values[0])
        for v in values[1:]:
            level = self.alpha * float(v) + (1.0 - self.alpha) * level
        return max(0.0, level)

    def predict_on_dates(self, seed_history: list[float], target_dates: list[date]) -> list[float]:
        level = self._smooth_level(seed_history)
        preds: list[float] = []
        for d in target_dates:
            factor = self.weekday_factors.get(d.weekday(), 1.0)
            pred = max(0.0, level * factor)
            preds.append(round(pred, 2))
            level = self.alpha * pred + (1.0 - self.alpha) * level
        return preds


class RandomForestDemandForecaster:
    """MODEL C: Supervised Random Forest Regressor trained on engineered lag/trend/calendar features."""

    name = "random_forest"

    def __init__(self, config: MLConfig) -> None:
        self.config = config
        self.estimator = RandomForestRegressor(
            n_estimators=config.rf_n_estimators,
            max_depth=config.rf_max_depth,
            random_state=config.random_state,
            n_jobs=1,
        )

    def fit(self, train_feat_df: pd.DataFrame) -> "RandomForestDemandForecaster":
        X = train_feat_df[FEATURE_COLUMNS]
        y = train_feat_df["target"].astype(float)
        self.estimator.fit(X, y)
        return self

    def predict_features(self, feat_df: pd.DataFrame) -> list[float]:
        preds = self.estimator.predict(feat_df[FEATURE_COLUMNS])
        return [round(max(0.0, float(p)), 2) for p in preds]

    def predict_recursive(
        self,
        past_values: list[float],
        start_date: date,
        horizon_days: int,
        inventory_context: dict[str, float],
    ) -> list[float]:
        buf = list(past_values)
        preds: list[float] = []
        for step in range(horizon_days):
            target_d = start_date + timedelta(days=step)
            row_df = build_single_step_feature_row(buf, target_d, inventory_context)
            pred = max(0.0, float(self.estimator.predict(row_df)[0]))
            pred_rounded = round(pred, 2)
            preds.append(pred_rounded)
            buf.append(pred_rounded)
        return preds


class DemandForecastingEngine:
    """Trains, evaluates chronologically, selects best model, and runs multi-horizon inference."""

    def __init__(self, config: Optional[MLConfig] = None) -> None:
        self.config = config or MLConfig()

    def train_and_select(
        self,
        series_df: pd.DataFrame,
        inventory_context: Optional[dict[str, float]] = None,
    ) -> TrainedForecastBundle:
        ctx = inventory_context or {}
        if series_df.empty or len(series_df) < self.config.min_history_days:
            values = series_df["units_consumed"].tolist() if not series_df.empty else [0.0]
            residual_std = float(np.std(values, ddof=1)) if len(values) > 1 else 0.5
            ma_model = MovingAverageForecaster(window=self.config.ma_window)
            zero_metrics = {"mae": 0.0, "rmse": 0.0, "wape": 0.0}
            return TrainedForecastBundle(
                selected_model_name=ma_model.name,
                model_version=self.config.model_version,
                model_object=ma_model,
                validation_metrics=zero_metrics,
                test_metrics=zero_metrics,
                all_model_comparison={ma_model.name: {"validation": zero_metrics, "test": zero_metrics}},
                split_summary={
                    "total_rows": len(series_df),
                    "train_rows": len(series_df),
                    "val_rows": 0,
                    "test_rows": 0,
                    "split_mode": "insufficient_history_baseline_fallback",
                },
                residual_std=round(max(0.1, residual_std), 4),
                inventory_context=ctx,
                fallback_used=True,
                fallback_reason=f"Insufficient historical days ({len(series_df)} < {self.config.min_history_days}); using Moving Average baseline.",
            )

        splits = chronological_split(
            series_df,
            train_ratio=self.config.train_ratio,
            val_ratio=self.config.val_ratio,
        )
        train_vals = splits.train["units_consumed"].astype(float).tolist()
        val_vals = splits.val["units_consumed"].astype(float).tolist()
        test_vals = splits.test["units_consumed"].astype(float).tolist()
        val_dates = splits.val["date"].tolist()
        test_dates = splits.test["date"].tolist()

        candidates: dict[str, dict[str, Any]] = {}

        # Model A: Moving Average (evaluate one-step-ahead rolling window on val & test without leakage)
        ma_model = MovingAverageForecaster(window=self.config.ma_window)
        ma_val_preds = self._walk_forward_ma(train_vals, val_vals, ma_model.window)
        ma_test_preds = self._walk_forward_ma(train_vals + val_vals, test_vals, ma_model.window)
        candidates[ma_model.name] = {
            "model": ma_model,
            "validation": evaluate_predictions(val_vals, ma_val_preds),
            "test": evaluate_predictions(test_vals, ma_test_preds),
            "val_preds": ma_val_preds,
        }

        # Model B: Exponential Smoothing
        es_model = ExponentialSmoothingForecaster(alpha=self.config.ewma_alpha).fit(splits.train)
        es_val_preds = self._walk_forward_es(train_vals, val_vals, val_dates, es_model)
        es_test_preds = self._walk_forward_es(train_vals + val_vals, test_vals, test_dates, es_model)
        candidates[es_model.name] = {
            "model": es_model,
            "validation": evaluate_predictions(val_vals, es_val_preds),
            "test": evaluate_predictions(test_vals, es_test_preds),
            "val_preds": es_val_preds,
        }

        # Model C: Random Forest Regressor (strictly trained on chronological train split only)
        feat_df = build_time_series_features(series_df, inventory_context=ctx)
        feat_splits = chronological_split(
            feat_df,
            train_ratio=self.config.train_ratio,
            val_ratio=self.config.val_ratio,
        )
        if len(feat_splits.train) >= self.config.min_rf_training_rows and not feat_splits.val.empty:
            try:
                rf_model = RandomForestDemandForecaster(self.config).fit(feat_splits.train)
                rf_val_preds = rf_model.predict_features(feat_splits.val)
                rf_val_true = feat_splits.val["target"].tolist()
                rf_test_preds = rf_model.predict_features(feat_splits.test) if not feat_splits.test.empty else []
                rf_test_true = feat_splits.test["target"].tolist() if not feat_splits.test.empty else []
                candidates[rf_model.name] = {
                    "model": rf_model,
                    "validation": evaluate_predictions(rf_val_true, rf_val_preds),
                    "test": evaluate_predictions(rf_test_true, rf_test_preds),
                    "val_preds": rf_val_preds,
                    "val_true": rf_val_true,
                }
            except Exception as exc:
                logger.warning("Random Forest training failed; falling back to statistical baselines: %s", exc)

        # Select best model strictly by lowest validation RMSE, then MAE
        best_name = min(
            candidates.keys(),
            key=lambda name: (
                candidates[name]["validation"]["rmse"],
                candidates[name]["validation"]["mae"],
                0 if name == "moving_average" else (1 if name == "exponential_smoothing" else 2),
            ),
        )
        best_entry = candidates[best_name]
        best_val_true = best_entry.get("val_true", val_vals)
        best_val_preds = best_entry["val_preds"]
        residuals = np.asarray(best_val_true, dtype=float) - np.asarray(best_val_preds, dtype=float)
        residual_std = float(np.std(residuals, ddof=1)) if len(residuals) > 1 else 0.5

        comparison = {
            name: {"validation": entry["validation"], "test": entry["test"]}
            for name, entry in candidates.items()
        }

        return TrainedForecastBundle(
            selected_model_name=best_name,
            model_version=self.config.model_version,
            model_object=best_entry["model"],
            validation_metrics=best_entry["validation"],
            test_metrics=best_entry["test"],
            all_model_comparison=comparison,
            split_summary=splits.summary,
            residual_std=round(max(0.1, residual_std), 4),
            inventory_context=ctx,
            fallback_used=False,
        )

    @staticmethod
    def _walk_forward_ma(history: list[float], future_actuals: list[float], window: int) -> list[float]:
        buf = list(history) if history else [0.0]
        preds: list[float] = []
        for actual in future_actuals:
            preds.append(round(max(0.0, float(np.mean(buf[-window:]))), 2))
            buf.append(float(actual))
        return preds

    @staticmethod
    def _walk_forward_es(
        history: list[float],
        future_actuals: list[float],
        future_dates: list[date],
        model: ExponentialSmoothingForecaster,
    ) -> list[float]:
        level = model._smooth_level(history)
        preds: list[float] = []
        for actual, d in zip(future_actuals, future_dates):
            factor = model.weekday_factors.get(d.weekday(), 1.0)
            preds.append(round(max(0.0, level * factor), 2))
            level = model.alpha * float(actual) + (1.0 - model.alpha) * level
        return preds

    def generate_forecast(
        self,
        bundle: TrainedForecastBundle,
        series_df: pd.DataFrame,
        horizon_days: int,
        start_date: Optional[date] = None,
    ) -> list[dict[str, Any]]:
        """Run multi-step forecast using trained model without retraining or future leakage."""
        history = series_df["units_consumed"].astype(float).tolist() if not series_df.empty else [0.0]
        last_hist_date = series_df["date"].max() if not series_df.empty else date.today()
        forecast_start = start_date or (last_hist_date + timedelta(days=1))
        target_dates = [forecast_start + timedelta(days=i) for i in range(horizon_days)]

        model = bundle.model_object
        if isinstance(model, RandomForestDemandForecaster):
            point_preds = model.predict_recursive(
                past_values=history,
                start_date=forecast_start,
                horizon_days=horizon_days,
                inventory_context=bundle.inventory_context,
            )
        elif isinstance(model, ExponentialSmoothingForecaster):
            point_preds = model.predict_on_dates(seed_history=history, target_dates=target_dates)
        else:
            point_preds = MovingAverageForecaster(window=self.config.ma_window).predict_series_stepwise(
                history=history, steps=horizon_days
            )

        # Widen prediction interval mildly over horizon to reflect multi-step uncertainty
        points: list[dict[str, Any]] = []
        for step_idx, (d, yhat) in enumerate(zip(target_dates, point_preds), start=1):
            spread = 1.28 * bundle.residual_std * (1.0 + 0.03 * (step_idx - 1))
            lower = round(max(0.0, yhat - spread), 2)
            upper = round(max(yhat, yhat + spread), 2)
            points.append(
                {
                    "date": d,
                    "predicted_units": round(max(0.0, yhat), 2),
                    "lower_bound": lower,
                    "upper_bound": upper,
                }
            )
        return points
