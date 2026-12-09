import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StockoutIntelligencePage from '../pages/StockoutIntelligencePage'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { predictionsApi } from '../api/predictionsApi'

vi.mock('../api/predictionsApi', () => ({
  predictionsApi: {
    getOverview: vi.fn(),
    list: vi.fn(),
    getModelPerformance: vi.fn(),
    getPairForecast: vi.fn(),
  },
}))

vi.mock('../api/facilitiesApi', () => ({
  facilitiesApi: { list: vi.fn() },
}))

vi.mock('../api/inventoryApi', () => ({
  inventoryApi: { listMedicines: vi.fn() },
}))

vi.mock('recharts', () => {
  const Mock = ({ children }) => <div>{children}</div>
  return {
    ResponsiveContainer: Mock,
    BarChart: Mock,
    Bar: Mock,
    LineChart: Mock,
    Line: Mock,
    CartesianGrid: Mock,
    XAxis: Mock,
    YAxis: Mock,
    Tooltip: Mock,
  }
})

const MOCK_OVERVIEW = {
  horizon_days: 14,
  total_predictions: 2,
  critical_count: 1,
  high_count: 0,
  watch_count: 0,
  healthy_count: 1,
  safety_stock_breach_count: 1,
  lead_time_risk_count: 1,
  average_confidence_score: 0.82,
  disclaimer: 'Simulated ML demand forecasts and stockout risk estimates.',
}

const MOCK_PREDICTIONS = [
  {
    id: 'pred-1',
    run_date: '2026-12-09',
    facility_id: 'fac-1',
    facility_code: 'FAC-001',
    facility_name: 'Metro General Hospital',
    medicine_id: 'med-1',
    medicine_sku: 'MED-001',
    medicine_name: 'Amoxicillin 500mg',
    unit: 'capsules',
    available_stock: 40,
    predicted_daily_demand: 20,
    total_predicted_demand: 280,
    forecast_horizon_days: 14,
    risk_score: 92,
    risk_level: 'critical',
    model_name: 'ridge_regression',
  },
  {
    id: 'pred-2',
    run_date: '2026-12-09',
    facility_id: 'fac-2',
    facility_code: 'FAC-002',
    facility_name: 'Rural Primary Clinic',
    medicine_id: 'med-2',
    medicine_sku: 'MED-002',
    medicine_name: 'Insulin Glargine',
    unit: 'vials',
    available_stock: 400,
    predicted_daily_demand: 5,
    total_predicted_demand: 70,
    forecast_horizon_days: 14,
    risk_score: 12,
    risk_level: 'healthy',
    model_name: 'moving_average',
  },
]

const MOCK_PERF = {
  total_models: 45,
  model_selection_counts: { ridge_regression: 30, moving_average: 15 },
  average_validation_metrics: { mae: 2.1, rmse: 3.4, wape: 0.14 },
  average_test_metrics: { mae: 2.3, rmse: 3.6, wape: 0.15 },
}

const MOCK_PAIR_FORECAST = {
  facility_id: 'fac-1',
  facility_name: 'Metro General Hospital',
  medicine_id: 'med-1',
  medicine_name: 'Amoxicillin 500mg',
  forecasts_by_horizon: {
    '7': { ...MOCK_PREDICTIONS[0], forecast_horizon_days: 7, total_predicted_demand: 140 },
    '14': {
      ...MOCK_PREDICTIONS[0],
      forecast_series: [{ date: '2026-12-10', predicted_units: 20, lower_bound: 16, upper_bound: 24 }],
      explanation: 'Available stock covers only 2 days vs 5-day lead time.',
      drivers: ['Lead-time deficit', 'Below safety stock'],
      recommended_action: 'Initiate urgent replenishment or redistribution.',
    },
    '30': { ...MOCK_PREDICTIONS[0], forecast_horizon_days: 30, total_predicted_demand: 600 },
  },
}

describe('StockoutIntelligencePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    predictionsApi.getOverview.mockResolvedValue(MOCK_OVERVIEW)
    predictionsApi.list.mockResolvedValue({ items: MOCK_PREDICTIONS, total: 2 })
    predictionsApi.getModelPerformance.mockResolvedValue(MOCK_PERF)
    predictionsApi.getPairForecast.mockResolvedValue(MOCK_PAIR_FORECAST)
    facilitiesApi.list.mockResolvedValue({
      items: [{ id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' }],
    })
    inventoryApi.listMedicines.mockResolvedValue({
      items: [{ id: 'med-1', sku: 'MED-001', name: 'Amoxicillin 500mg' }],
    })
  })

  it('renders SIMULATED banner, model performance, Forecast Explorer, filters, and detail drawer', async () => {
    render(<StockoutIntelligencePage />)

    expect(screen.getByLabelText('Loading stockout predictions')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Forecast Explorer — 14d (2)')).toBeInTheDocument()
      expect(screen.getByText('Amoxicillin 500mg')).toBeInTheDocument()
      expect(screen.getByText('Insulin Glargine')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()
    expect(screen.getByText('2.1')).toBeInTheDocument()
    expect(screen.getByText('14.0%')).toBeInTheDocument()

    // Filter by risk -> critical
    fireEvent.change(screen.getByLabelText('Risk Level'), { target: { value: 'critical' } })
    expect(screen.getByText('Forecast Explorer — 14d (1)')).toBeInTheDocument()
    expect(screen.queryByText('Insulin Glargine')).not.toBeInTheDocument()

    // Open pair forecast drawer at 14d
    fireEvent.click(screen.getByRole('button', { name: 'Inspect forecast FAC-001 MED-001' }))
    await waitFor(() => {
      expect(predictionsApi.getPairForecast).toHaveBeenCalledWith('fac-1', 'med-1')
      expect(screen.getByText('Available stock covers only 2 days vs 5-day lead time.')).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Close forecast drawer' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    // Horizon switch -> 30 days triggers re-fetch
    fireEvent.change(screen.getByLabelText('Forecast Horizon'), { target: { value: '30' } })
    await waitFor(() => {
      expect(predictionsApi.getOverview).toHaveBeenCalledWith({ horizon_days: 30 })
    })
  })

  it('displays error banner and recovers on Retry', async () => {
    predictionsApi.list.mockRejectedValueOnce(new Error('Predictions service unavailable'))
    render(<StockoutIntelligencePage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Predictions service unavailable')
    })

    predictionsApi.list.mockResolvedValueOnce({ items: MOCK_PREDICTIONS, total: 2 })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Forecast Explorer — 14d (2)')).toBeInTheDocument()
    })
  })
})
