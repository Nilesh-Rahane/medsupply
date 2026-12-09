# Phase 5C.2.4 — Operational Intelligence Dashboard API Mapping

All dashboard calls are strictly **read-only (`GET`)** using the existing Axios `apiClient` (`withCredentials: true`, HttpOnly session cookie + CSRF interceptor). No mutation endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) are called from the dashboard.

## 1. Executive KPI Cards

| KPI Card | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Total Facilities | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `total_facilities` |
| Total Medicines | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `total_medicines_tracked` |
| Inventory Records | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `total_inventory_records` |
| Total Available Units | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `total_available_units` |
| Critical Stockout Records | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `status_distribution.critical` |
| Near-Expiry Batches (≤30d) | `GET /api/v1/expiry/overview` | `ExpiryOverviewResponse` | `expiring_within_30_days.batch_count`, `expiring_within_30_days.available_units` |
| Transferable Surplus Units | `GET /api/v1/surplus/overview` | `SurplusOverviewResponse` | `total_transferable_surplus_units` |
| Procurement Recommendations | `GET /api/v1/procurement/summary` | `ProcurementSummaryResponse` | `total_recommendations` |

## 2. Stockout Risk Intelligence & Filters

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Risk Counts & Facility Risk Distribution | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `status_distribution` (`critical`, `high`, `watch`, `healthy`), `facility_summaries[]` |
| Medicine-Wise / Filtered Inventory Table | `GET /api/v1/analytics/inventory` | `PaginatedResponse[InventoryEnrichedItem]` | `items[]` (`facility_id`, `facility_name`, `medicine_id`, `medicine_name`, `medicine_sku`, `quantity_available`, `safety_stock`, `days_of_inventory_remaining`, `stock_status`) |
| Facility Filter Options | `GET /api/v1/facilities` | `PaginatedResponse[FacilityResponse]` | `items[]` (`id`, `code`, `name`, `region`) |
| Medicine Filter Options | `GET /api/v1/medicines` | `PaginatedResponse[MedicineResponse]` | `items[]` (`id`, `sku`, `name`, `unit`) |
| Forecast Risk Overview (when persisted) | `GET /api/v1/predictions/overview?horizon_days={7\|14\|30}` | `PredictionOverviewResponse` | `horizon_days`, `total_predictions`, `critical_count`, `high_count`, `watch_count`, `healthy_count`, `average_confidence_score`, `top_critical_predictions[]` |

## 3. Demand Forecast & Model Comparison Visualization

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Historical Consumption Trend | `GET /api/v1/analytics/consumption` | `ConsumptionAnalyticsResponse` | `trends[]` (`date`, `total_units`), `top_medicines[]`, `average_daily_network_consumption` |
| Multi-Horizon Pair Forecast & Model Comparison | `GET /api/v1/predictions/forecast/{facility_id}/{medicine_id}` | `MultiHorizonForecastResponse` | `model_name`, `evaluation_metrics` (`mae`, `rmse`, `wape`), `all_model_comparison` (`moving_average`, `exponential_smoothing`, `random_forest`), `forecasts_by_horizon` (`7d`, `14d`, `30d` -> `forecast_series[]`, `confidence`, `confidence_details.is_calibrated_probability`) |
| Network Model Performance Summary | `GET /api/v1/predictions/model-performance` | `ModelPerformanceResponse` | `models[]`, `selection_counts` |

> **Note:** If `prediction_results` has no persisted forecasts yet (`total_predictions === 0` or `404`), the dashboard displays historical consumption and deterministic inventory risk without triggering `POST /api/v1/predictions/run`.

## 4. Expiry Intelligence

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Expiry Window Summary | `GET /api/v1/expiry/overview` | `ExpiryOverviewResponse` | `total_batches_analyzed`, `expired_batches_count`, `expiring_within_7_days`, `expiring_within_30_days`, `expiring_within_60_days`, `expiring_within_90_days` |
| FEFO Batch Table | `GET /api/v1/expiry/batches` | `PaginatedResponse[ExpiryBatchAnalysisItem]` | `items[]` (`batch_number`, `facility_name`, `medicine_name`, `available_quantity`, `expiry_date`, `days_until_expiry`, `expiry_status`) |

## 5. Surplus & Shortage Comparison

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Surplus Summary | `GET /api/v1/surplus/overview` | `SurplusOverviewResponse` | `facilities_with_surplus_count`, `total_transferable_surplus_units`, `total_near_expiry_surplus_units` |
| Facility Surplus Items | `GET /api/v1/surplus/facilities` | `PaginatedResponse[SurplusItemResponse]` | `items[]` (`facility_id`, `facility_name`, `medicine_name`, `potential_surplus_units`, `transferable_surplus_units`, `near_expiry_quantity`) |
| Facility Shortage Comparison | `GET /api/v1/analytics/overview` | `AnalyticsOverviewResponse` | `facility_summaries[]` (`facility_id`, `facility_name`, `critical_count`, `high_count`, `total_available_units`) |

## 6. Redistribution Recommendations (Read-Only)

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Summary & Pending Proposals | `GET /api/v1/redistribution/summary` | `RedistributionSummaryResponse` | `total_recommendations`, `pending_count`, `total_pending_units`, `total_expiry_risk_saved`, `top_recommendations[]` |
| Filtered Recommendations List | `GET /api/v1/redistribution/recommendations` | `PaginatedResponse[TransferProposalResponse]` | `items[]` (`source_facility_name`, `target_facility_name`, `medicine_name`, `quantity`, `expiry_risk_saved`, `constraint_validation_status`, `status`, `explanation`) |

## 7. Procurement Intelligence (Read-Only)

| Component | Endpoint | Response Schema | Fields Used |
|---|---|---|---|
| Procurement Summary | `GET /api/v1/procurement/summary` | `ProcurementSummaryResponse` | `total_recommendations`, `immediate_count`, `urgent_count`, `planned_count`, `total_recommended_units`, `total_estimated_cost` |
| Procurement Recommendations Table | `GET /api/v1/procurement/recommendations` | `PaginatedResponse[ProcurementOrderResponse]` | `items[]` (`po_number`, `facility_name`, `medicine_name`, `recommended_qty`, `urgency`, `lead_time_days`, `total_cost`, `status`) |
