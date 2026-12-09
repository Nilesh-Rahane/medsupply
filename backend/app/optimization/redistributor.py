"""OR-Tools CP-SAT redistribution optimizer orchestrating input, solve, validation, and explanations."""

from dataclasses import dataclass
from typing import Any
from ortools.sat.python import cp_model

from app.optimization.config import OptimizationConfig
from app.optimization.constraints import build_constraints
from app.optimization.explanations import build_transfer_explanation
from app.optimization.input_builder import MedicineOptimizationProblem
from app.optimization.objective import apply_objective
from app.optimization.validator import ProposedTransferItem, validate_solution

_STATUS_MAP = {
    cp_model.OPTIMAL: "OPTIMAL",
    cp_model.FEASIBLE: "FEASIBLE",
    cp_model.INFEASIBLE: "INFEASIBLE",
    cp_model.MODEL_INVALID: "MODEL_INVALID",
    cp_model.UNKNOWN: "UNKNOWN",
}


@dataclass
class MedicineOptimizationResult:
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    solver_status: str
    objective_score: float
    constraints_valid: bool
    constraint_violations: list[str]
    total_units_proposed: int
    total_demand_evaluated: int
    total_unmet_demand: int
    proposals: list[dict[str, Any]]
    limitations: list[str]


class RedistributionOptimizer:
    """Solves surplus-to-shortage redistribution problems deterministically using Google OR-Tools CP-SAT."""

    def __init__(self, config: OptimizationConfig | None = None) -> None:
        self.config = config or OptimizationConfig()

    def solve_medicine(
        self,
        problem: MedicineOptimizationProblem,
        require_full_satisfaction: bool = False,
    ) -> MedicineOptimizationResult:
        total_demand = sum(r.demand_qty for r in problem.recipients)
        if not problem.recipients or not problem.lanes:
            status = "INFEASIBLE" if (require_full_satisfaction and total_demand > 0) else "NO_ELIGIBLE_LANES"
            return MedicineOptimizationResult(
                medicine_id=problem.medicine_id,
                medicine_sku=problem.medicine_sku,
                medicine_name=problem.medicine_name,
                solver_status=status,
                objective_score=0.0,
                constraints_valid=True,
                constraint_violations=[],
                total_units_proposed=0,
                total_demand_evaluated=total_demand,
                total_unmet_demand=total_demand,
                proposals=[],
                limitations=problem.limitations,
            )

        built = build_constraints(problem, self.config, require_full_satisfaction=require_full_satisfaction)
        apply_objective(built, problem, self.config)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.config.solver_time_limit_seconds
        solver.parameters.num_search_workers = 1  # Deterministic single-worker execution
        solver.parameters.random_seed = 42

        raw_status = solver.Solve(built.model)
        solver_status = _STATUS_MAP.get(raw_status, "UNKNOWN")

        if raw_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return MedicineOptimizationResult(
                medicine_id=problem.medicine_id,
                medicine_sku=problem.medicine_sku,
                medicine_name=problem.medicine_name,
                solver_status=solver_status,
                objective_score=0.0,
                constraints_valid=False if solver_status == "INFEASIBLE" else True,
                constraint_violations=["No feasible redistribution plan satisfies all active constraints."],
                total_units_proposed=0,
                total_demand_evaluated=total_demand,
                total_unmet_demand=total_demand,
                proposals=[],
                limitations=problem.limitations,
            )

        transfers: list[ProposedTransferItem] = []
        for idx, lane in enumerate(problem.lanes):
            qty = int(solver.Value(built.flow_vars[idx]))
            if qty > 0:
                transfers.append(ProposedTransferItem(lane=lane, quantity=qty))

        valid, violations = validate_solution(problem, transfers, self.config)
        unmet = sum(int(solver.Value(u)) for u in built.unmet_vars.values())
        obj_score = round(float(solver.ObjectiveValue()), 2)

        assumptions = [
            f"Simulated transport speed {self.config.average_speed_kmh} km/h and base rate ${self.config.cost_per_km_base}/km.",
            "Results reflect simulated optimization inputs and configured weights, not real-world cost validation.",
            *problem.limitations,
        ]

        proposals: list[dict[str, Any]] = []
        for item in transfers:
            lane = item.lane
            rationale, exp_details = build_transfer_explanation(
                lane=lane,
                quantity=item.quantity,
                solver_status=solver_status,
                objective_score=obj_score,
                constraints_valid=valid,
                assumptions=assumptions,
                config=self.config,
            )
            expiry_saved = (
                round(item.quantity * lane.donor.unit_cost, 2) if lane.donor.is_near_expiry else 0.0
            )
            proposals.append(
                {
                    "source_facility_id": lane.donor.facility_id,
                    "source_facility_code": lane.donor.facility_code,
                    "source_facility_name": lane.donor.facility_name,
                    "target_facility_id": lane.recipient.facility_id,
                    "target_facility_code": lane.recipient.facility_code,
                    "target_facility_name": lane.recipient.facility_name,
                    "medicine_id": problem.medicine_id,
                    "medicine_sku": problem.medicine_sku,
                    "medicine_name": problem.medicine_name,
                    "batch_id": lane.donor.batch_id,
                    "batch_number": lane.donor.batch_number,
                    "quantity": item.quantity,
                    "transport_mode": lane.transport_mode,
                    "distance_km": lane.distance_km,
                    "estimated_transit_hours": lane.estimated_transit_hours,
                    "transport_cost": lane.transport_cost,
                    "expiry_risk_saved": expiry_saved,
                    "optimization_score": obj_score,
                    "solver_status": solver_status,
                    "constraint_validation_status": "PASSED" if valid else "FAILED",
                    "rationale": rationale,
                    "explanation_details": exp_details,
                }
            )

        return MedicineOptimizationResult(
            medicine_id=problem.medicine_id,
            medicine_sku=problem.medicine_sku,
            medicine_name=problem.medicine_name,
            solver_status=solver_status,
            objective_score=obj_score,
            constraints_valid=valid,
            constraint_violations=violations,
            total_units_proposed=sum(t.quantity for t in transfers),
            total_demand_evaluated=total_demand,
            total_unmet_demand=unmet,
            proposals=proposals,
            limitations=problem.limitations,
        )
