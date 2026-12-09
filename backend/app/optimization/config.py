"""Configurable parameters, objective weights, and constraints for OR-Tools redistribution."""

from dataclasses import dataclass


@dataclass(frozen=True)
class OptimizationConfig:
    """Configurable weights and physical/policy constraints for simulated optimization."""

    # Objective weights (integer scaled for CP-SAT linear objective)
    weight_stockout_reduction: int = 100
    weight_safety_breach_reduction: int = 45
    weight_expiry_rescue: int = 60
    weight_unmet_demand_penalty: int = 120
    weight_transport_cost: int = 2
    weight_transfer_fixed_overhead: int = 25

    # Constraint parameters
    min_remaining_shelf_life_days: int = 14
    min_transfer_quantity: int = 5
    max_distance_km: float = 250.0
    max_lane_capacity_units: int = 500
    recipient_coverage_days: int = 14
    planning_horizon_days: int = 14

    # Transport simulation assumptions (explicitly disclosed in outputs)
    average_speed_kmh: float = 45.0
    cost_per_km_base: float = 0.85
    cold_chain_cost_multiplier: float = 1.45
    solver_time_limit_seconds: float = 5.0

    def to_weights_dict(self) -> dict[str, int]:
        return {
            "stockout_reduction": self.weight_stockout_reduction,
            "safety_breach_reduction": self.weight_safety_breach_reduction,
            "expiry_rescue": self.weight_expiry_rescue,
            "unmet_demand_penalty": self.weight_unmet_demand_penalty,
            "transport_cost": self.weight_transport_cost,
            "transfer_fixed_overhead": self.weight_transfer_fixed_overhead,
        }
