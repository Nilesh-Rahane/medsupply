"""Transparent multi-objective function builder for OR-Tools CP-SAT."""

from ortools.sat.python import cp_model

from app.optimization.config import OptimizationConfig
from app.optimization.constraints import BuiltCPModel
from app.optimization.input_builder import MedicineOptimizationProblem


def apply_objective(
    built: BuiltCPModel,
    problem: MedicineOptimizationProblem,
    config: OptimizationConfig,
) -> None:
    """
    Maximize simulated net supply-chain benefit balancing stockout reduction,
    safety-stock breach relief, FEFO expiry rescue, transport cost, and unmet demand.
    """
    terms: list[cp_model.LinearExpr] = []

    for idx, lane in enumerate(problem.lanes):
        x_var = built.flow_vars[idx]
        stockout_reward = config.weight_stockout_reduction * lane.recipient.urgency_weight
        safety_reward = config.weight_safety_breach_reduction if lane.recipient.safety_stock_breach else 0
        expiry_reward = config.weight_expiry_rescue if lane.donor.is_near_expiry else 0
        # Scaled per-unit transport penalty derived from route distance
        unit_transport_penalty = config.weight_transport_cost * max(1, int(round(lane.distance_km / 10.0)))

        net_unit_score = stockout_reward + safety_reward + expiry_reward - unit_transport_penalty
        terms.append(net_unit_score * x_var)

    for y_var in built.lane_active_vars.values():
        terms.append(-config.weight_transfer_fixed_overhead * y_var)

    rec_map = {r.facility_id: r for r in problem.recipients}
    for rec_id, u_var in built.unmet_vars.items():
        urgency = rec_map[rec_id].urgency_weight
        terms.append(-(config.weight_unmet_demand_penalty * urgency) * u_var)

    built.model.Maximize(sum(terms) if terms else 0)
