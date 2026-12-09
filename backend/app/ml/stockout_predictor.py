"""Deterministic StockoutPredictor translating demand forecasts into operational risk indicators."""

import math
from typing import Any, Optional

from app.models.common import RiskLevel


class StockoutPredictor:
    """Evaluates stockout days, safety-stock breach, and procurement lead-time risk."""

    def __init__(
        self,
        critical_days: float = 3.0,
        high_days: float = 7.0,
        watch_days: float = 14.0,
    ) -> None:
        self.critical_days = critical_days
        self.high_days = high_days
        self.watch_days = watch_days

    def evaluate(
        self,
        available_stock: int,
        predicted_daily_demand: float,
        historical_avg_consumption: float,
        safety_stock: int,
        lead_time_days: int,
        eligible_incoming_stock: int = 0,
        is_critical_medicine: bool = False,
    ) -> dict[str, Any]:
        """Compute deterministic stockout & lead-time metrics without treating estimates as certainty."""
        demand = max(0.0, float(predicted_daily_demand))
        if demand <= 0.0 or math.isnan(demand) or math.isinf(demand):
            estimated_stockout_days: Optional[float] = None
        else:
            estimated_stockout_days = round(max(0, available_stock) / demand, 2)

        demand_during_lead_time = round(demand * max(1, lead_time_days), 2)
        expected_stock_after_lead_time = round(
            available_stock - demand_during_lead_time + max(0, eligible_incoming_stock),
            2,
        )

        # Risk classification using configurable day thresholds
        if available_stock <= 0:
            risk_level = RiskLevel.CRITICAL
        elif estimated_stockout_days is not None:
            if estimated_stockout_days < self.critical_days:
                risk_level = RiskLevel.CRITICAL
            elif estimated_stockout_days < self.high_days:
                risk_level = RiskLevel.HIGH
            elif estimated_stockout_days < self.watch_days:
                risk_level = RiskLevel.WATCH
            else:
                risk_level = RiskLevel.HEALTHY
        else:
            # Zero predicted demand fallback
            risk_level = RiskLevel.HIGH if available_stock <= safety_stock else RiskLevel.HEALTHY

        safety_stock_breach = bool(
            available_stock <= safety_stock or expected_stock_after_lead_time < safety_stock
        )
        procurement_lead_time_risk = bool(
            estimated_stockout_days is not None
            and estimated_stockout_days <= lead_time_days
            and expected_stock_after_lead_time <= safety_stock
        )
        stockout_risk = risk_level in (RiskLevel.CRITICAL, RiskLevel.HIGH, RiskLevel.WATCH)

        # Deterministic 0-100 risk score
        if available_stock <= 0:
            score = 100.0
        elif estimated_stockout_days is None:
            score = 35.0 if safety_stock_breach else 10.0
        else:
            horizon_cap = max(self.watch_days * 2.0, 28.0)
            depletion_component = max(0.0, 1.0 - min(estimated_stockout_days, horizon_cap) / horizon_cap) * 70.0
            safety_component = 15.0 if safety_stock_breach else 0.0
            lead_component = 10.0 if procurement_lead_time_risk else 0.0
            criticality_component = 5.0 if is_critical_medicine else 0.0
            score = round(min(100.0, depletion_component + safety_component + lead_component + criticality_component), 2)

        return {
            "estimated_stockout_days": estimated_stockout_days,
            "demand_during_lead_time": demand_during_lead_time,
            "eligible_incoming_stock": max(0, eligible_incoming_stock),
            "expected_stock_after_lead_time": expected_stock_after_lead_time,
            "risk_level": risk_level,
            "risk_score": score,
            "stockout_risk": stockout_risk,
            "safety_stock_breach": safety_stock_breach,
            "procurement_lead_time_risk": procurement_lead_time_risk,
            "historical_avg_consumption": round(max(0.0, historical_avg_consumption), 2),
            "is_estimate_disclaimer": "Estimated depletion timeline based on simulated historical patterns; not a guaranteed event.",
        }
