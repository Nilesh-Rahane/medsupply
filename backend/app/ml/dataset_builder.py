"""Chronological train/validation/test dataset splitter (never random shuffle)."""

from dataclasses import dataclass
from typing import Any
import pandas as pd


@dataclass
class ChronologicalSplits:
    """Container for strictly chronological train, validation, and test partitions."""

    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame
    summary: dict[str, Any]


def chronological_split(
    df: pd.DataFrame,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
) -> ChronologicalSplits:
    """Split time-series dataset strictly chronologically without shuffling."""
    ordered = df.sort_values("date").reset_index(drop=True)
    n = len(ordered)

    if n < 10:
        empty = ordered.iloc[0:0].copy()
        return ChronologicalSplits(
            train=ordered,
            val=empty,
            test=empty,
            summary={
                "total_rows": n,
                "train_rows": n,
                "val_rows": 0,
                "test_rows": 0,
                "split_mode": "chronological_insufficient_for_holdout",
            },
        )

    train_end = max(1, int(n * train_ratio))
    val_end = max(train_end + 1, int(n * (train_ratio + val_ratio)))
    if val_end >= n:
        val_end = max(train_end + 1, n - 1)

    train_df = ordered.iloc[:train_end].copy()
    val_df = ordered.iloc[train_end:val_end].copy()
    test_df = ordered.iloc[val_end:].copy()

    summary = {
        "total_rows": n,
        "train_rows": len(train_df),
        "val_rows": len(val_df),
        "test_rows": len(test_df),
        "train_start": train_df["date"].min().isoformat() if not train_df.empty else None,
        "train_end": train_df["date"].max().isoformat() if not train_df.empty else None,
        "val_start": val_df["date"].min().isoformat() if not val_df.empty else None,
        "val_end": val_df["date"].max().isoformat() if not val_df.empty else None,
        "test_start": test_df["date"].min().isoformat() if not test_df.empty else None,
        "test_end": test_df["date"].max().isoformat() if not test_df.empty else None,
        "split_mode": "chronological_ordered",
    }
    return ChronologicalSplits(train=train_df, val=val_df, test=test_df, summary=summary)
