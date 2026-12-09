"""OR-Tools CP-SAT constraint definitions for medicine redistribution."""

from dataclasses import dataclass
from ortools.sat.python import cp_model

from app.optimization.config import OptimizationConfig
from app.optimization.input_builder import MedicineOptimizationProblem


@dataclass
class BuiltCPModel:
    model: cp_model.CpModel
    flow_vars: dict[int, cp_model.IntVar]
    lane_active_vars: dict[tuple[str, str], cp_model.IntVar]
    unmet_vars: dict[str, cp_model.IntVar]


def build_constraints(
    problem: MedicineOptimizationProblem,
    config: OptimizationConfig,
    require_full_satisfaction: bool = False,
) -> BuiltCPModel:
    """Construct CP-SAT variables and linear constraints for one medicine problem."""
    model = cp_model.CpModel()
    flow_vars: dict[int, cp_model.IntVar] = {}
    lane_active_vars: dict[tuple[str, str], cp_model.IntVar] = {}
    unmet_vars: dict[str, cp_model.IntVar] = {}

    for idx, lane in enumerate(problem.lanes):
        flow_vars[idx] = model.NewIntVar(0, lane.max_lane_units, f"x_{idx}")
        pair_key = (lane.donor.facility_id, lane.recipient.facility_id)
        if pair_key not in lane_active_vars:
            lane_active_vars[pair_key] = model.NewBoolVar(f"y_{pair_key[0]}_{pair_key[1]}")

    # 1. Batch usable quantity cap
    batch_groups: dict[str, list[int]] = {}
    donor_fac_groups: dict[str, list[int]] = {}
    donor_caps: dict[str, int] = {}
    recipient_groups: dict[str, list[int]] = {}
    pair_groups: dict[tuple[str, str], list[int]] = {}

    for idx, lane in enumerate(problem.lanes):
        batch_groups.setdefault(lane.donor.batch_id, []).append(idx)
        donor_fac_groups.setdefault(lane.donor.facility_id, []).append(idx)
        donor_caps[lane.donor.facility_id] = lane.donor.donor_total_surplus_cap
        recipient_groups.setdefault(lane.recipient.facility_id, []).append(idx)
        pair_groups.setdefault((lane.donor.facility_id, lane.recipient.facility_id), []).append(idx)

    batch_cap_map = {d.batch_id: d.batch_usable_qty for d in problem.donors}
    for batch_id, var_indices in batch_groups.items():
        model.Add(sum(flow_vars[i] for i in var_indices) <= batch_cap_map[batch_id])

    # 2. Donor total transferable surplus & safety stock protection
    for fac_id, var_indices in donor_fac_groups.items():
        model.Add(sum(flow_vars[i] for i in var_indices) <= donor_caps[fac_id])

    # 3. Recipient demand balance & receiving capacity cap
    for rec in problem.recipients:
        inflow_indices = recipient_groups.get(rec.facility_id, [])
        inflow_expr = sum(flow_vars[i] for i in inflow_indices) if inflow_indices else 0
        max_unmet = 0 if require_full_satisfaction else rec.demand_qty
        u_var = model.NewIntVar(0, max_unmet, f"unmet_{rec.facility_id}")
        unmet_vars[rec.facility_id] = u_var

        model.Add(inflow_expr + u_var == rec.demand_qty)
        model.Add(inflow_expr <= rec.receiving_capacity)

    # 4. Lane capacity & minimum transfer threshold linking
    rec_demand_map = {r.facility_id: r.demand_qty for r in problem.recipients}
    for pair_key, var_indices in pair_groups.items():
        y_var = lane_active_vars[pair_key]
        total_pair_flow = sum(flow_vars[i] for i in var_indices)
        model.Add(total_pair_flow <= config.max_lane_capacity_units * y_var)
        min_viable = min(config.min_transfer_quantity, rec_demand_map[pair_key[1]])
        if min_viable > 0:
            model.Add(total_pair_flow >= min_viable * y_var)

    return BuiltCPModel(
        model=model,
        flow_vars=flow_vars,
        lane_active_vars=lane_active_vars,
        unmet_vars=unmet_vars,
    )
