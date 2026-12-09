# MedSupply Intelligence Engines & Domain Rules Reference

All intelligence outputs in MedSupply operate strictly on **SIMULATED** operational supply-chain data for decision support (never real clinical or patient data). Authoritative current inventory counts, dates, forecasts, transfers, and orders always come from backend services rather than document text.

## 1. Inventory Stock Classification & Safety Thresholds

- **Available Quantity Formula:** `available_quantity = max(0, quantity_on_hand - quantity_reserved)`. Reserved units are strictly excluded from usable and transferable stock.
- **Average Daily Consumption:** Computed over `consumption_lookback_days` (default `30` days). Zero-consumption series safely yield `days_of_inventory_remaining = None` (`avg_daily_consumption = 0`), never `NaN` or `Infinity`.
- **Days of Inventory Remaining:** `available_quantity / avg_daily_consumption`.
- **Configurable Stock Risk Thresholds (`StockRiskThresholds`):**
  - `CRITICAL`: `available_quantity <= 0` or `days_of_inventory_remaining < 3.0` (`stock_critical_days`).
  - `HIGH`: `3.0 <= days_of_inventory_remaining < 7.0` (`stock_high_days`).
  - `WATCH`: `7.0 <= days_of_inventory_remaining < 14.0` (`stock_watch_days`).
  - `HEALTHY`: `days_of_inventory_remaining >= 14.0`.

## 2. Predictive Stockout & Demand Forecasting Engine (`app/ml/`)

- **Chronological Splitting (No Data Leakage):** Time-series consumption history per `(facility_id, medicine_id)` is split strictly chronologically (`70%` train, `15%` validation, `15%` test) with shifted rolling statistics so future observations never leak into training or lag features (`7d`, `14d`, `30d` averages/std, trend growth, day-of-week calendar features).
- **Candidate Models & Selection:**
  1. `moving_average` (7-day rolling baseline, fallback for sparse history `< 21` days)
  2. `exponential_smoothing` (EWMA with `alpha = 0.30`)
  3. `random_forest` (`RandomForestRegressor`, `n_estimators = 60`, `max_depth = 8`, requires `>= 35` engineered rows)
  - Evaluated via MAE, RMSE, and safe zero-demand WAPE; the model with lowest validation RMSE is selected per series.
- **Multi-Horizon Forecasting & Stockout Risk:** Generates `7-day`, `14-day`, and `30-day` daily demand forecasts. Evaluates `expected_stock_after_lead_time = available_stock - (predicted_daily_demand * lead_time_days) + eligible_incoming_stock`, flagging `safety_stock_breach` and `procurement_lead_time_risk`.
- **Confidence Disclaimer:** Confidence scores (`confidence_score`) are **uncalibrated model reliability indicators** derived from historical data completeness, observation count, demand variability, and validation error — never calibrated probabilities.

## 3. Medicine Expiry Intelligence & FEFO (`ExpiryIntelligenceService`)

- **FEFO Prioritization (First Expiry, First Out):** Batches are ordered chronologically by earliest expiry date first.
- **Configurable Expiry Windows:**
  - `EXPIRED`: `days_until_expiry < 0` -> strictly quarantined/disposed (`QUARANTINE_AND_DISPOSE_DO_NOT_TRANSFER`), never transferable.
  - `CRITICAL`: `0 <= days_until_expiry <= 7` days (`expiry_critical_days`).
  - `WARNING`: `8 <= days_until_expiry <= 30` days (`expiry_warning_days`).
  - `UPCOMING`: `31 <= days_until_expiry <= 90` days (`expiry_upcoming_days`).
  - `HEALTHY`: `> 90` days remaining.
- Quarantined and expired batches are excluded from transferable donor supply and procurement usable stock.

## 4. Surplus Detection & OR-Tools Redistribution Optimization (`app/optimization/`)

- **Donor Safety Stock Protection (`SurplusDetectionService`):**
  `required_planning_stock = safety_stock + (avg_daily_consumption * surplus_planning_horizon_days)` (default horizon `14` days). Only non-expired, unreserved stock strictly exceeding `required_planning_stock` qualifies as transferable surplus; a transfer cannot reduce the donor below `safety_stock`.
- **OR-Tools CP-SAT Constraints (`OptimizationConfig`):**
  - Maximum donor outbound <= donor eligible surplus (after safety-stock protection and expired exclusion).
  - Minimum remaining shelf life at dispatch (`min_remaining_shelf_life_days = 14` days) so medicine reaches recipients before expiry.
  - Minimum transfer lot size (`min_transfer_quantity = 5` units), maximum lane distance (`250.0` km), and maximum lane capacity (`500` units).
  - Cold-chain compatibility required when medicine `requires_cold_chain=True`.
  - Recipient inbound capped at unmet horizon demand and available storage capacity (`max_capacity - quantity_on_hand`).
- **Objective Function Weights:** Balances stockout reduction (`100`), safety-stock breach reduction (`45`), expiry rescue (`60`), unmet demand penalty (`120`), transport cost (`2`, with `1.45x` cold-chain multiplier), and fixed transfer overhead (`25`).
- **Unmet Demand:** When network surplus is insufficient or constrained by shelf life, cold chain, or distance, OR-Tools reports explicit `unmet_demand` rather than violating donor safety stock; procurement planning covers remaining net deficits.
- **Human Approval Boundary:** Optimizer proposals are created as `pending` (`human_approved=false`, `transfer_executed=false`) and never modify inventory until explicitly approved, dispatched, and completed through Phase 4B workflows.

## 5. Intelligent Procurement Planning (`ProcurementService`)

- **Usable Stock:** `usable_available = min(available_quantity, usable_non_expired_batch_units)` excluding reserved and expired/quarantined batches.
- **Net Demand & Target Formula:**
  - `coverage_window_days = lead_time_days + planning_horizon_days`
  - `expected_demand_horizon = predicted_daily_demand * coverage_window_days`
  - `target_stock_level = safety_stock + expected_demand_horizon` (single safety-stock buffer)
  - `raw_deficit = target_stock_level - (usable_available + eligible_incoming_stock)` where `eligible_incoming_stock` includes only approved/ordered POs whose `expected_delivery_date` falls within `[reference_date, reference_date + coverage_window_days]`.
  - `recommended_qty = min(ceil(raw_deficit), max(0, max_capacity - quantity_on_hand))`.
- **Two Expected Stock Checkpoints:**
  - `expected_stock_on_delivery`: Projected stock immediately upon order arrival after `lead_time_days` (`usable_available + incoming_by_delivery + recommended_qty - demand_during_lead`).
  - `expected_stock_after_procurement`: Projected stock at the end of the full `lead_time_days + planning_horizon_days` coverage window (`usable_available + total_incoming + recommended_qty - expected_demand_horizon`).
- **Urgency Thresholds:**
  - `IMMEDIATE`: `usable_available <= safety_stock` or `days_remaining < lead_time_days`.
  - `URGENT`: `lead_time_days <= days_remaining < lead_time_days + 3`.
  - `PLANNED`: `days_remaining >= lead_time_days + 3` (or zero demand with safety deficit).
