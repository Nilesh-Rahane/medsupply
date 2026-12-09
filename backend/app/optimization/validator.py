"""Post-solve deterministic constraint validator."""

from dataclasses import dataclass
from typing import Any

from app.optimization.config import OptimizationConfig
from app.optimization.input_builder import CompatibleLane, MedicineOptimizationProblem


@dataclass
class ProposedTransferItem:
    lane: CompatibleLane
    quantity: int


def validate_solution(
    problem: MedicineOptimizationProblem,
    transfers: list[ProposedTransferItem],
    config: OptimizationConfig,
) -> tuple[bool, list[str]]:
    """Independently verify that solver output satisfies all safety, expiry, and capacity invariants."""
    violations: list[str] = []
    batch_used: dict[str, int] = {}
    donor_used: dict[str, int] = {}
    recipient_received: dict[str, int] = {}

    donor_caps = {d.facility_id: d.donor_total_surplus_cap for d in problem.donors}
    batch_caps = {d.batch_id: d.batch_usable_qty for d in problem.donors}
    rec_map = {r.facility_id: r for r in problem.recipients}

    for t in transfers:
        qty = t.quantity
        lane = t.lane
        if qty <= 0:
            violations.append(f"Non-positive transfer quantity ({qty}) on {lane.donor.batch_number}.")
        if lane.donor.facility_id == lane.recipient.facility_id:
            violations.append(f"Self-transfer detected for facility {lane.donor.facility_code}.")
        if lane.post_transit_shelf_life_days < config.min_remaining_shelf_life_days:
            violations.append(
                f"Batch {lane.donor.batch_number} fails minimum post-transit shelf life ({lane.post_transit_shelf_life_days}d)."
            )
        if lane.donor.days_until_expiry < 0:
            violations.append(f"Expired batch {lane.donor.batch_number} included in transfer.")

        batch_used[lane.donor.batch_id] = batch_used.get(lane.donor.batch_id, 0) + qty
        donor_used[lane.donor.facility_id] = donor_used.get(lane.donor.facility_id, 0) + qty
        recipient_received[lane.recipient.facility_id] = recipient_received.get(lane.recipient.facility_id, 0) + qty

    for batch_id, used in batch_used.items():
        if used > batch_caps.get(batch_id, 0):
            violations.append(f"Batch {batch_id} over-allocated ({used} > {batch_caps.get(batch_id, 0)}).")

    for fac_id, used in donor_used.items():
        if used > donor_caps.get(fac_id, 0):
            violations.append(f"Donor {fac_id} exceeds transferable surplus ({used} > {donor_caps.get(fac_id, 0)}).")

    for fac_id, recvd in recipient_received.items():
        rec = rec_map.get(fac_id)
        if not rec:
            violations.append(f"Unknown recipient {fac_id}.")
            continue
        if recvd > rec.demand_qty:
            violations.append(f"Recipient {rec.facility_code} exceeds demand ({recvd} > {rec.demand_qty}).")
        if recvd > rec.receiving_capacity:
            violations.append(f"Recipient {rec.facility_code} exceeds capacity ({recvd} > {rec.receiving_capacity}).")

    return len(violations) == 0, violations
