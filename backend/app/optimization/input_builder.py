"""Prepares verified donor batches, recipient deficits, and compatible transport lanes."""

from dataclasses import dataclass, field
import math
from typing import Any, Optional

from app.optimization.config import OptimizationConfig


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two geographic coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return round(2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)), 2)


@dataclass
class DonorBatchSupply:
    facility_id: str
    facility_code: str
    facility_name: str
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    batch_id: str
    batch_number: str
    batch_usable_qty: int
    donor_total_surplus_cap: int
    donor_available_stock: int
    donor_safety_stock: int
    donor_avg_daily_consumption: float
    days_until_expiry: int
    is_near_expiry: bool
    unit_cost: float
    cold_chain_capable: bool
    lat: Optional[float]
    lng: Optional[float]


@dataclass
class RecipientDemand:
    facility_id: str
    facility_code: str
    facility_name: str
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    available_stock: int
    safety_stock: int
    receiving_capacity: int
    avg_daily_consumption: float
    predicted_daily_demand: float
    forecast_7d: float
    forecast_14d: float
    forecast_30d: float
    days_remaining: Optional[float]
    lead_time_days: int
    eligible_incoming_stock: int
    risk_level: str
    safety_stock_breach: bool
    procurement_lead_time_risk: bool
    demand_qty: int
    urgency_weight: int
    cold_chain_capable: bool
    lat: Optional[float]
    lng: Optional[float]


@dataclass
class CompatibleLane:
    donor: DonorBatchSupply
    recipient: RecipientDemand
    distance_km: float
    estimated_transit_hours: float
    transit_days: int
    transport_cost: float
    transport_mode: str
    max_lane_units: int
    post_transit_shelf_life_days: int


@dataclass
class MedicineOptimizationProblem:
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    unit: str
    requires_cold_chain: bool
    donors: list[DonorBatchSupply]
    recipients: list[RecipientDemand]
    lanes: list[CompatibleLane]
    limitations: list[str] = field(default_factory=list)


def build_medicine_problems(
    surplus_items: list[Any],
    enriched_inventory: list[Any],
    batches: list[Any],
    facilities_map: dict[str, dict[str, Any]],
    medicines_map: dict[str, dict[str, Any]],
    predictions_by_pair: dict[tuple[str, str], dict[int, dict[str, Any]]],
    incoming_po_qty_map: dict[tuple[str, str], int],
    config: OptimizationConfig,
    medicine_id_filter: Optional[str] = None,
) -> list[MedicineOptimizationProblem]:
    """Assemble per-medicine optimization problems from verified service outputs."""
    surplus_by_pair = {(s.facility_id, s.medicine_id): s for s in surplus_items}
    batches_by_pair: dict[tuple[str, str], list[Any]] = {}
    for b in batches:
        if b.is_transferable and b.available_quantity > 0:
            batches_by_pair.setdefault((b.facility_id, b.medicine_id), []).append(b)
    for b_list in batches_by_pair.values():
        b_list.sort(key=lambda x: x.days_until_expiry)

    inv_by_med: dict[str, list[Any]] = {}
    for item in enriched_inventory:
        if medicine_id_filter and item.medicine_id != medicine_id_filter:
            continue
        inv_by_med.setdefault(item.medicine_id, []).append(item)

    problems: list[MedicineOptimizationProblem] = []
    for med_id, items in sorted(inv_by_med.items()):
        med = medicines_map.get(med_id)
        if not med:
            continue

        requires_cold = bool(med.get("requires_cold_chain", False))
        donors: list[DonorBatchSupply] = []
        recipients: list[RecipientDemand] = []
        limitations: list[str] = []

        for inv in items:
            fac = facilities_map.get(inv.facility_id)
            if not fac or fac.get("status", "active") != "active":
                continue

            coords = fac.get("coordinates") or {}
            lat = coords.get("lat")
            lng = coords.get("lng")
            if lat is None or lng is None:
                limitations.append(f"Missing coordinates for facility {fac['code']}; distance constraint cannot evaluate lanes for this facility.")

            cold_ok = bool(fac.get("cold_chain_capable", False))
            pair_key = (inv.facility_id, med_id)
            s_item = surplus_by_pair.get(pair_key)

            # Donor identification: strictly positive transferable surplus above safety stock
            if s_item and s_item.transferable_surplus_units > 0:
                eligible_batches = batches_by_pair.get(pair_key, [])
                if not eligible_batches:
                    limitations.append(
                        f"No transferable non-expired batch records found for donor {fac['code']} / {med['sku']}."
                    )
                else:
                    for b in eligible_batches:
                        donors.append(
                            DonorBatchSupply(
                                facility_id=inv.facility_id,
                                facility_code=fac["code"],
                                facility_name=fac["name"],
                                medicine_id=med_id,
                                medicine_sku=med["sku"],
                                medicine_name=med["name"],
                                batch_id=b.batch_id,
                                batch_number=b.batch_number,
                                batch_usable_qty=b.available_quantity,
                                donor_total_surplus_cap=s_item.transferable_surplus_units,
                                donor_available_stock=s_item.usable_non_expired_stock,
                                donor_safety_stock=s_item.safety_stock,
                                donor_avg_daily_consumption=s_item.avg_daily_consumption,
                                days_until_expiry=b.days_until_expiry,
                                is_near_expiry=(0 <= b.days_until_expiry <= 30),
                                unit_cost=float(b.unit_cost),
                                cold_chain_capable=cold_ok,
                                lat=lat,
                                lng=lng,
                            )
                        )
                continue  # A facility with surplus is not simultaneously a deficit recipient

            # Recipient identification: critical/high/watch or safety-stock breach
            preds = predictions_by_pair.get(pair_key, {})
            p7 = preds.get(7)
            p14 = preds.get(14)
            p30 = preds.get(30)
            primary_pred = p14 or p7 or p30

            if primary_pred:
                pred_daily = float(primary_pred.get("predicted_daily_demand", inv.avg_daily_consumption))
                days_rem = primary_pred.get("days_of_inventory_remaining")
                risk_lvl = str(primary_pred.get("risk_level", inv.stock_status.value))
                safety_breach = bool(primary_pred.get("safety_stock_breach", inv.available_quantity <= inv.safety_stock))
                lead_risk = bool(primary_pred.get("procurement_lead_time_risk", False))
                incoming_qty = int(primary_pred.get("eligible_incoming_stock", incoming_po_qty_map.get(pair_key, 0)))
                f7 = float(p7["total_predicted_demand"]) if p7 else round(pred_daily * 7, 2)
                f14 = float(p14["total_predicted_demand"]) if p14 else round(pred_daily * 14, 2)
                f30 = float(p30["total_predicted_demand"]) if p30 else round(pred_daily * 30, 2)
            else:
                pred_daily = float(inv.avg_daily_consumption)
                days_rem = inv.days_of_inventory_remaining
                risk_lvl = inv.stock_status.value
                safety_breach = inv.available_quantity <= inv.safety_stock
                lead_risk = bool(days_rem is not None and days_rem <= inv.lead_time_days)
                incoming_qty = incoming_po_qty_map.get(pair_key, 0)
                f7 = round(pred_daily * 7, 2)
                f14 = round(pred_daily * 14, 2)
                f30 = round(pred_daily * 30, 2)
                limitations.append(
                    f"No ML prediction persisted for {fac['code']} / {med['sku']}; using historical average consumption ({pred_daily:.2f}/day)."
                )

            is_at_risk = risk_lvl in ("critical", "high", "watch") or safety_breach
            if not is_at_risk:
                continue

            target_coverage = inv.safety_stock + math.ceil(pred_daily * config.recipient_coverage_days)
            net_deficit = max(0, target_coverage - (inv.available_quantity + incoming_qty))
            receiving_cap = max(0, inv.max_capacity - inv.quantity_on_hand)
            demand_qty = min(net_deficit, receiving_cap)
            if demand_qty <= 0:
                continue

            urgency_weight = 3 if risk_lvl == "critical" else (2 if risk_lvl == "high" else 1)
            recipients.append(
                RecipientDemand(
                    facility_id=inv.facility_id,
                    facility_code=fac["code"],
                    facility_name=fac["name"],
                    medicine_id=med_id,
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    available_stock=inv.available_quantity,
                    safety_stock=inv.safety_stock,
                    receiving_capacity=receiving_cap,
                    avg_daily_consumption=inv.avg_daily_consumption,
                    predicted_daily_demand=pred_daily,
                    forecast_7d=f7,
                    forecast_14d=f14,
                    forecast_30d=f30,
                    days_remaining=days_rem,
                    lead_time_days=inv.lead_time_days,
                    eligible_incoming_stock=incoming_qty,
                    risk_level=risk_lvl,
                    safety_stock_breach=safety_breach,
                    procurement_lead_time_risk=lead_risk,
                    demand_qty=demand_qty,
                    urgency_weight=urgency_weight,
                    cold_chain_capable=cold_ok,
                    lat=lat,
                    lng=lng,
                )
            )

        # Build compatible lanes enforcing cold-chain, distance, and shelf-life rules
        lanes: list[CompatibleLane] = []
        for d in donors:
            for r in recipients:
                if d.facility_id == r.facility_id:
                    continue
                if requires_cold and (not d.cold_chain_capable or not r.cold_chain_capable):
                    limitations.append(
                        f"Excluded lane {d.facility_code}->{r.facility_code} for {med['sku']}: cold-chain capability missing."
                    )
                    continue
                if d.lat is None or d.lng is None or r.lat is None or r.lng is None:
                    continue

                dist_km = haversine_km(d.lat, d.lng, r.lat, r.lng)
                if dist_km > config.max_distance_km:
                    limitations.append(
                        f"Excluded lane {d.facility_code}->{r.facility_code} for {med['sku']}: distance {dist_km}km exceeds max {config.max_distance_km}km."
                    )
                    continue

                transit_hours = round(max(0.5, dist_km / max(1.0, config.average_speed_kmh)), 2)
                transit_days = max(1, math.ceil(transit_hours / 24.0))
                post_transit_life = d.days_until_expiry - transit_days
                if post_transit_life < config.min_remaining_shelf_life_days:
                    limitations.append(
                        f"Excluded batch {d.batch_number} for {d.facility_code}->{r.facility_code}: remaining shelf life after transit ({post_transit_life}d) < minimum {config.min_remaining_shelf_life_days}d."
                    )
                    continue

                cost_mult = config.cold_chain_cost_multiplier if requires_cold else 1.0
                transport_cost = round(max(5.0, dist_km * config.cost_per_km_base * cost_mult), 2)
                mode = "refrigerated_van" if requires_cold else "standard_medical_courier"
                max_units = min(
                    d.batch_usable_qty,
                    d.donor_total_surplus_cap,
                    r.demand_qty,
                    config.max_lane_capacity_units,
                )
                if max_units <= 0:
                    continue

                lanes.append(
                    CompatibleLane(
                        donor=d,
                        recipient=r,
                        distance_km=dist_km,
                        estimated_transit_hours=transit_hours,
                        transit_days=transit_days,
                        transport_cost=transport_cost,
                        transport_mode=mode,
                        max_lane_units=max_units,
                        post_transit_shelf_life_days=post_transit_life,
                    )
                )

        if donors or recipients:
            problems.append(
                MedicineOptimizationProblem(
                    medicine_id=med_id,
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    unit=med["unit"],
                    requires_cold_chain=requires_cold,
                    donors=donors,
                    recipients=recipients,
                    lanes=lanes,
                    limitations=sorted(set(limitations)),
                )
            )
    return problems
