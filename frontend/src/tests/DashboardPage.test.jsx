import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import DashboardPage from '../pages/DashboardPage'
import { dashboardApi } from '../api/dashboardApi'

let mockUser = {
  actor_id: 'admin-1',
  username: 'nilesh',
  role: 'admin',
  allowed_facility_ids: [],
}

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: mockUser }),
}))

vi.mock('recharts', async () => {
  const actual = await vi.importActual('recharts')
  return {
    ...actual,
    ResponsiveContainer: ({ children }) => <div style={{ width: 600, height: 240 }}>{children}</div>,
  }
})

vi.mock('../api/dashboardApi', () => ({
  dashboardApi: {
    getFacilities: vi.fn(),
    getMedicines: vi.fn(),
    getAnalyticsOverview: vi.fn(),
    getAnalyticsInventory: vi.fn(),
    getConsumptionAnalytics: vi.fn(),
    getExpiryOverview: vi.fn(),
    getExpiryBatches: vi.fn(),
    getSurplusOverview: vi.fn(),
    getSurplusFacilities: vi.fn(),
    getRedistributionSummary: vi.fn(),
    getRedistributionRecommendations: vi.fn(),
    getProcurementSummary: vi.fn(),
    getProcurementRecommendations: vi.fn(),
    getPredictionsOverview: vi.fn(),
    getPairForecast: vi.fn(),
  },
}))

function mockHappyDashboard() {
  dashboardApi.getFacilities.mockResolvedValue({
    items: [
      { id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital', region: 'Metro' },
      { id: 'fac-2', code: 'FAC-002', name: 'North Valley Depot', region: 'North' },
    ],
  })
  dashboardApi.getMedicines.mockResolvedValue({
    items: [
      { id: 'med-1', sku: 'MED-001', name: 'Insulin Glargine', unit: 'vials' },
    ],
  })
  dashboardApi.getAnalyticsOverview.mockResolvedValue({
    total_facilities: 9,
    total_medicines_tracked: 15,
    total_inventory_records: 45,
    total_available_units: 5233,
    status_distribution: { critical: 6, high: 3, watch: 4, healthy: 32 },
    critical_facilities: [{ facility_id: 'fac-1', facility_name: 'Metro General Hospital' }],
    facility_summaries: [
      {
        facility_id: 'fac-1',
        facility_code: 'FAC-001',
        facility_name: 'Metro General Hospital',
        critical_count: 2,
        high_count: 1,
        watch_count: 0,
        healthy_count: 2,
      },
    ],
  })
  dashboardApi.getAnalyticsInventory.mockResolvedValue({
    items: [
      {
        id: 'inv-1',
        facility_id: 'fac-1',
        facility_code: 'FAC-001',
        facility_name: 'Metro General Hospital',
        medicine_id: 'med-1',
        medicine_name: 'Insulin Glargine',
        quantity_available: 5,
        safety_stock: 35,
        days_of_inventory_remaining: 1.1,
        stock_status: 'critical',
      },
    ],
  })
  dashboardApi.getConsumptionAnalytics.mockResolvedValue({
    trends: [{ date: '2026-12-08', total_units: 210 }],
  })
  dashboardApi.getExpiryOverview.mockResolvedValue({
    total_batches_analyzed: 52,
    expired_batches_count: 0,
    expiring_within_7_days: { batch_count: 0, available_units: 0 },
    expiring_within_30_days: { batch_count: 7, available_units: 339, estimated_value: 4102.2 },
    expiring_within_60_days: { batch_count: 7, available_units: 339 },
  })
  dashboardApi.getExpiryBatches.mockResolvedValue({
    items: [
      {
        batch_id: 'b-1',
        batch_number: 'BATCH-FAC-008-MED-008-01',
        facility_name: 'Pinecrest District Clinic',
        medicine_name: 'Paracetamol 500mg',
        available_quantity: 19,
        expiry_date: '2026-12-23',
        days_until_expiry: 14,
        expiry_status: 'warning',
      },
    ],
  })
  dashboardApi.getSurplusOverview.mockResolvedValue({
    facilities_with_surplus_count: 7,
    total_transferable_surplus_units: 1731,
    total_near_expiry_surplus_units: 281,
  })
  dashboardApi.getSurplusFacilities.mockResolvedValue({
    items: [
      {
        facility_id: 'fac-2',
        facility_code: 'FAC-002',
        facility_name: 'North Valley Depot',
        transferable_surplus_units: 24,
      },
    ],
  })
  dashboardApi.getRedistributionSummary.mockResolvedValue({
    total_recommendations: 1,
    pending_count: 1,
    top_recommendations: [],
  })
  dashboardApi.getRedistributionRecommendations.mockResolvedValue({
    items: [
      {
        id: 'red-1',
        proposal_code: 'PROP-001',
        source_facility_name: 'Central Logistics Hub',
        target_facility_name: 'Metro General Hospital',
        medicine_name: 'Insulin Glargine',
        quantity: 13,
        expiry_risk_saved: 0,
        constraint_validation_status: 'PASSED',
        status: 'pending',
      },
    ],
  })
  dashboardApi.getProcurementSummary.mockResolvedValue({
    total_recommendations: 4,
    immediate_count: 1,
    urgent_count: 1,
    planned_count: 2,
    total_recommended_units: 290,
    total_estimated_cost: 4210,
  })
  dashboardApi.getProcurementRecommendations.mockResolvedValue({
    items: [
      {
        id: 'po-1',
        po_number: 'PO-SIM-2026-001',
        facility_name: 'Metro General Hospital',
        medicine_name: 'Insulin Glargine',
        recommended_qty: 80,
        urgency: 'IMMEDIATE',
        lead_time_days: 5,
        total_cost: 2280,
        status: 'ordered',
      },
    ],
  })
  dashboardApi.getPredictionsOverview.mockResolvedValue({
    horizon_days: 14,
    total_predictions: 45,
    average_confidence_score: 0.91,
  })
  dashboardApi.getPairForecast.mockResolvedValue(null)
}

describe('Phase 5C.2.4 Operational Intelligence Dashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUser = {
      actor_id: 'admin-1',
      username: 'nilesh',
      role: 'admin',
      allowed_facility_ids: [],
    }
  })

  it('renders 8 KPI cards, SIMULATED banner, expiry, redistribution notice, procurement, and no mutation buttons', async () => {
    mockHappyDashboard()
    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    )

    expect(screen.getByText(/SIMULATED DEMO DATA — Not live hospital inventory/i)).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('5,233')).toBeInTheDocument()
    })
    expect(screen.getByText('1,731')).toBeInTheDocument()
    expect(screen.getByText('BATCH-FAC-008-MED-008-01')).toBeInTheDocument()
    expect(screen.getByText(/Central Logistics Hub → Metro General Hospital/i)).toBeInTheDocument()
    expect(
      screen.getByText('Recommendations require authorized human review and approval before execution.')
    ).toBeInTheDocument()
    expect(screen.getByText('$2,280')).toBeInTheDocument()

    // Ensure no mutation-capable buttons exist on the dashboard
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /dispatch/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /execute/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /place order/i })).not.toBeInTheDocument()
  })

  it('renders loading skeletons initially and empty states when backend returns zero items', async () => {
    mockHappyDashboard()
    dashboardApi.getAnalyticsInventory.mockResolvedValue({ items: [] })
    dashboardApi.getExpiryBatches.mockResolvedValue({ items: [] })
    dashboardApi.getRedistributionRecommendations.mockResolvedValue({ items: [] })
    dashboardApi.getProcurementRecommendations.mockResolvedValue({ items: [] })

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    )

    expect(screen.getByLabelText('Loading Total Facilities')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('No inventory records match the selected filters.')).toBeInTheDocument()
    })
    expect(screen.getByText('No batches match the selected expiry window.')).toBeInTheDocument()
    expect(screen.getByText('No persisted redistribution recommendations in Atlas yet.')).toBeInTheDocument()
    expect(screen.getByText('No procurement recommendations available.')).toBeInTheDocument()
  })

  it('displays API error state and retries cleanly when Retry is clicked', async () => {
    mockHappyDashboard()
    dashboardApi.getAnalyticsOverview.mockRejectedValueOnce({ message: 'Atlas read timeout' })

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Atlas read timeout')
    })

    dashboardApi.getAnalyticsOverview.mockResolvedValueOnce({
      total_facilities: 9,
      total_medicines_tracked: 15,
      total_inventory_records: 45,
      total_available_units: 5233,
      status_distribution: { critical: 6, high: 3, watch: 4, healthy: 32 },
      critical_facilities: [],
      facility_summaries: [],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      expect(screen.getByText('5,233')).toBeInTheDocument()
    })
  })

  it('supports facility filtering, forecast horizon switching, and RBAC facility scoping', async () => {
    mockHappyDashboard()
    mockUser = {
      actor_id: 'fm-1',
      username: 'fm_metro',
      role: 'facility_manager',
      allowed_facility_ids: ['fac-1'],
    }

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByLabelText('Facility')).toBeInTheDocument()
    })

    // Only authorized facility (FAC-001) should appear in Facility selector
    const facilitySelect = screen.getByLabelText('Facility')
    expect(facilitySelect).toHaveTextContent('FAC-001 — Metro General Hospital')
    expect(facilitySelect).not.toHaveTextContent('FAC-002 — North Valley Depot')

    fireEvent.change(facilitySelect, { target: { value: 'fac-1' } })
    fireEvent.change(screen.getByLabelText('Forecast Horizon'), { target: { value: '30' } })

    await waitFor(() => {
      expect(dashboardApi.getPredictionsOverview).toHaveBeenCalledWith(30)
      expect(dashboardApi.getAnalyticsInventory).toHaveBeenCalledWith(
        expect.objectContaining({ facility_id: 'fac-1' })
      )
    })
  })
})
