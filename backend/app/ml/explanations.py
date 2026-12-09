"""Deterministic plain-language explanation builder for stockout predictions."""

from typing import Any, Optional

from app.models.common import RiskLevel


def build_stockout_explanation(
    facility_name: str,
    medicine_name: str,
    unit: str,
    available_stock: int,
    historical_avg_consumption: float,
    predicted_daily_demand: float,
    estimated_stockout_days: Optional[float],
    safety_stock: int,
    lead_time_days: int,
    eligible_incoming_stock: int,
    risk_level: RiskLevel,
    safety_stock_breach: bool,
    procurement_lead_time_risk: bool,
) -> tuple[str, list[str], str]:
    """Generate human-readable explanation, contributing drivers, and operational recommendation."""
    drivers: list[str] = []

    if estimated_stockout_days is None:
        depletion_text = "No immediate depletion projected due to zero predicted daily demand."
        drivers.append("Predicted daily demand is 0.0 units/day.")
    else:
        low_day = max(0, int(estimated_stockout_days))
        high_day = low_day + 1
        depletion_text = (
            f"The forecast indicates potential inventory depletion within approximately "
            f"{estimated_stockout_days:.1f} days ({low_day}-{high_day} days)."
        )
        drivers.append(f"Estimated stockout window: ~{estimated_stockout_days:.1f} days at {predicted_daily_demand:.2f} {unit}/day.")

    if historical_avg_consumption > 0 and predicted_daily_demand > historical_avg_consumption * 1.10:
        pct = ((predicted_daily_demand - historical_avg_consumption) / historical_avg_consumption) * 100.0
        drivers.append(f"Predicted demand is +{pct:.1f}% above historical average ({historical_avg_consumption:.2f}/day).")
    else:
        drivers.append(f"Recent historical consumption averages {historical_avg_consumption:.2f} {unit}/day.")

    if safety_stock_breach:
        drivers.append(f"Safety-stock breach indicator: available/projected stock is below safety threshold ({safety_stock} {unit}).")
    if procurement_lead_time_risk:
        drivers.append(f"Lead-time risk: depletion may occur within the {lead_time_days}-day replenishment lead time.")
    if eligible_incoming_stock > 0:
        drivers.append(f"Includes {eligible_incoming_stock} {unit} from reliably dated incoming procurement orders.")

    if risk_level == RiskLevel.CRITICAL:
        action = "Review immediate inter-facility redistribution availability and expedited procurement requirements."
    elif risk_level == RiskLevel.HIGH:
        action = "Review redistribution options and prepare replenishment order ahead of lead time."
    elif risk_level == RiskLevel.WATCH:
        action = "Monitor daily consumption closely and verify upcoming replenishment schedule."
    else:
        action = "Maintain routine inventory monitoring; stock covers projected horizon."

    narrative = (
        f"{facility_name} has {available_stock} available {unit} of {medicine_name}. "
        f"Recent average consumption is approximately {historical_avg_consumption:.2f} {unit} per day "
        f"(forecasted {predicted_daily_demand:.2f} {unit}/day). "
        f"{depletion_text} "
        f"The projected shortage risk is {risk_level.value.upper()}. "
        f"Recommended operational review: {action}"
    )
    return narrative, drivers, action
