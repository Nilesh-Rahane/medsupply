"""Explainability generator for OR-Tools redistribution recommendations."""

from typing import Any

from app.optimization.config import OptimizationConfig
from app.optimization.input_builder import CompatibleLane


def build_transfer_explanation(
    lane: CompatibleLane,
    quantity: int,
    solver_status: str,
    objective_score: float,
    constraints_valid: bool,
    assumptions: list[str],
    config: OptimizationConfig,
) -> tuple[str, dict[str, Any]]:
    """Produce a concise rationale and full structured explainability payload."""
    d = lane.donor
    r = lane.recipient
    daily_burn = max(r.predicted_daily_demand, r.avg_daily_consumption)
    days_added = round(quantity / daily_burn, 1) if daily_burn > 0 else None

    rationale = (
        f"Recommend transferring {quantity} units of {d.medicine_name} (Batch {d.batch_number}) "
        f"from {d.facility_name} (surplus {d.donor_total_surplus_cap}, safety {d.donor_safety_stock}) "
        f"to {r.facility_name} (risk {r.risk_level.upper()}, {r.available_stock} avail"
        + (f", ~{days_added}d relief added" if days_added is not None else "")
        + "). Pending human approval."
    )

    details = {
        "donor_reason": (
            f"{d.facility_name} holds {d.donor_available_stock} usable non-expired units with "
            f"{d.donor_total_surplus_cap} transferable surplus above safety stock ({d.donor_safety_stock}) "
            f"and {config.planning_horizon_days}-day consumption ({d.donor_avg_daily_consumption:.2f}/day)."
        ),
        "recipient_reason": (
            f"{r.facility_name} is at {r.risk_level.upper()} risk with {r.available_stock} available units "
            f"(safety stock {r.safety_stock}, 14d forecast {r.forecast_14d:.1f} units"
            + (f", ~{r.days_remaining:.1f} days remaining" if r.days_remaining is not None else "")
            + ")."
        ),
        "eligible_transferable_quantity": d.donor_total_surplus_cap,
        "recommended_quantity": quantity,
        "expected_shortage_reduction_days": days_added,
        "expiry_considerations": (
            f"Batch {d.batch_number} expires in {d.days_until_expiry} days; leaves {lane.post_transit_shelf_life_days} days "
            f"usable shelf life after {lane.transit_days}-day transit (FEFO near-expiry rescue={d.is_near_expiry})."
        ),
        "constraints_applied": [
            "Donor safety stock preserved",
            "Expired and reserved stock excluded",
            f"Post-transit shelf life >= {config.min_remaining_shelf_life_days} days",
            f"Distance {lane.distance_km}km <= {config.max_distance_km}km",
            "Cold-chain compatibility verified" if d.cold_chain_capable and r.cold_chain_capable else "Standard ambient courier",
            f"Post-solve validation={'PASSED' if constraints_valid else 'FAILED'}",
        ],
        "solver_status": solver_status,
        "objective_score": round(objective_score, 2),
        "assumptions_and_limitations": assumptions,
        "workflow_stage": {
            "optimizer_recommendation": True,
            "human_approved": False,
            "transfer_executed": False,
        },
    }
    return rationale[:500], details
