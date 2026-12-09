"""Chronological historical consumption preprocessing and data quality checks."""

from datetime import date, datetime, timezone
from typing import Any, Optional
import pandas as pd

from app.core.exceptions import ValidationDomainError


def _to_date(val: Any) -> date:
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc).date() if val.tzinfo else val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        return date.fromisoformat(val[:10])
    raise ValidationDomainError(f"Invalid consumption date value: {val!r}")


def preprocess_consumption_series(
    records: list[dict[str, Any]],
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Clean, validate, deduplicate, and chronologically align daily consumption records.

    Missing calendar dates between the earliest and latest observation are explicitly filled
    with 0.0 and flagged as `is_synthetic_zero_fill=True` so missing data is transparent.
    """
    if not records:
        empty_df = pd.DataFrame(columns=["date", "units_consumed", "is_synthetic_zero_fill"])
        return empty_df, {
            "observed_days": 0,
            "total_span_days": 0,
            "missing_dates_filled": 0,
            "duplicate_records_merged": 0,
            "zero_consumption_days": 0,
            "completeness_ratio": 0.0,
            "has_sufficient_history": False,
        }

    parsed_rows: list[dict[str, Any]] = []
    for rec in records:
        units = float(rec.get("units_consumed", 0.0))
        if units < 0:
            raise ValidationDomainError(
                f"Negative consumption value detected ({units}) on date {rec.get('date')!r}."
            )
        rec_date = _to_date(rec["date"])
        if start_date and rec_date < start_date:
            continue
        if end_date and rec_date > end_date:
            continue
        parsed_rows.append({"date": rec_date, "units_consumed": units})

    if not parsed_rows:
        empty_df = pd.DataFrame(columns=["date", "units_consumed", "is_synthetic_zero_fill"])
        return empty_df, {
            "observed_days": 0,
            "total_span_days": 0,
            "missing_dates_filled": 0,
            "duplicate_records_merged": 0,
            "zero_consumption_days": 0,
            "completeness_ratio": 0.0,
            "has_sufficient_history": False,
        }

    raw_df = pd.DataFrame(parsed_rows)
    raw_count = len(raw_df)

    # Deterministically merge duplicate dates by summing daily consumption and sorting chronologically
    dedup_df = (
        raw_df.groupby("date", as_index=False)["units_consumed"]
        .sum()
        .sort_values("date")
        .reset_index(drop=True)
    )
    duplicate_count = raw_count - len(dedup_df)
    observed_days = len(dedup_df)

    min_d = dedup_df["date"].min()
    max_d = dedup_df["date"].max()
    full_dates = pd.date_range(start=min_d, end=max_d, freq="D").date
    full_df = pd.DataFrame({"date": full_dates})
    merged = full_df.merge(dedup_df, on="date", how="left")
    merged["is_synthetic_zero_fill"] = merged["units_consumed"].isna()
    merged["units_consumed"] = merged["units_consumed"].fillna(0.0).astype(float)
    merged = merged.sort_values("date").reset_index(drop=True)

    total_span_days = len(merged)
    missing_filled = int(merged["is_synthetic_zero_fill"].sum())
    zero_days = int((merged["units_consumed"] == 0.0).sum())
    completeness = round(observed_days / total_span_days, 4) if total_span_days > 0 else 0.0

    quality = {
        "observed_days": observed_days,
        "total_span_days": total_span_days,
        "missing_dates_filled": missing_filled,
        "duplicate_records_merged": int(duplicate_count),
        "zero_consumption_days": zero_days,
        "completeness_ratio": completeness,
        "start_date": min_d.isoformat(),
        "end_date": max_d.isoformat(),
    }
    return merged, quality
