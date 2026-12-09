"""Configuration for MedSupply ML forecasting and stockout prediction pipeline."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MLConfig:
    """Reproducible hyperparameters and split settings for demand forecasting."""

    horizons: tuple[int, ...] = (7, 14, 30)
    default_horizon: int = 14
    train_ratio: float = 0.70
    val_ratio: float = 0.15
    test_ratio: float = 0.15
    min_history_days: int = 21
    min_rf_training_rows: int = 35
    ma_window: int = 7
    ewma_alpha: float = 0.30
    rf_n_estimators: int = 60
    rf_max_depth: int = 8
    random_state: int = 42
    model_version: str = "1.0.0"
    artifacts_dir: Path = Path(__file__).resolve().parent / "artifacts"
