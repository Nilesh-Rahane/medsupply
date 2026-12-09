import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ReportsPage from '../pages/ReportsPage'
import { reportsApi } from '../api/reportsApi'

vi.mock('../api/reportsApi', () => ({
  reportsApi: {
    loadAll: vi.fn(),
    getFacilityDetail: vi.fn(),
    getTransferAuditTrail: vi.fn(),
  },
}))

vi.mock('recharts', () => {
  const Mock = ({ children }) => <div>{children}</div>
  return {
    ResponsiveContainer: Mock,
    BarChart: Mock,
    Bar: Mock,
    CartesianGrid: Mock,
    XAxis: Mock,
    YAxis: Mock,
    Tooltip: Mock,
  }
})

const MOCK_REPORT_DATA = {
  analyticsOverview: {
    total_facilities: 9,
    total_medicines_tracked: 15,
    total_inventory_records: 45,
    total_available_units: 5233,
    status_distribution: { critical: 6, high: 3, watch: 4, healthy: 32 },
    facility_summaries: [
      {
        facility_id: 'fac-1',
        facility_code: 'FAC-001',
        facility_name: 'Metro General Hospital',
        region: 'North',
        total_medicines: 5,
        total_available: 650,
        critical_count: 2,
      },
      {
        facility_id: 'fac-2',
        facility_code: 'FAC-002',
        facility_name: 'Rural Primary Clinic',
        region: 'South',
        total_medicines: 5,
        total_available: 400,
        critical_count: 0,
      },
    ],
  },
  predictionsOverview: {
    horizon_days: 14,
    total_predictions: 45,
    critical_count: 6,
    high_count: 3,
  },
  modelPerformance: {
    average_validation_metrics: { mae: 2.1, rmse: 3.4, wape: 0.14 },
  },
  expiryOverview: {
    reference_date: '2026-12-09',
    expired_batches_count: 1,
    expiring_within_7_days: { batch_count: 3, available_units: 120 },
    expiring_within_15_days: { batch_count: 5, available_units: 220 },
    expiring_within_30_days: { batch_count: 7, available_units: 339 },
    expiring_within_60_days: { batch_count: 12, available_units: 600 },
    expiring_within_90_days: { batch_count: 18, available_units: 900 },
    expiring_by_facility: [
      { entity_id: 'fac-1', expiring_30d_units: 120, expired_units: 25 },
    ],
    fefo_note: 'Batches are prioritized First-Expiry-First-Out (FEFO).',
  },
  surplusOverview: {
    facilities_with_surplus_count: 4,
    total_transferable_surplus_units: 1731,
  },
  redistributionSummary: {
    total_proposals: 11,
    pending_count: 11,
    completed_count: 0,
    total_proposed_units: 433,
  },
  redistributionProposals: [
    {
      id: 'trf-1',
      proposal_code: 'TRF-2026-12-09-01',
      source_facility_id: 'fac-2',
      target_facility_id: 'fac-1',
      medicine_id: 'med-1',
      status: 'pending',
    },
  ],
  procurementSummary: {
    total_recommendations: 4,
    ordered_or_approved_count: 4,
    received_count: 0,
    recommended_status_count: 0,
    total_recommended_units: 0,
    total_estimated_cost: 0,
    immediate_count: 0,
    urgent_count: 0,
    planned_count: 4,
  },
  procurementRecords: [],
  facilities: [
    { id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' },
    { id: 'fac-2', code: 'FAC-002', name: 'Rural Primary Clinic' },
  ],
  medicines: [{ id: 'med-1', sku: 'MED-001', name: 'Amoxicillin 500mg' }],
}

describe('ReportsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    reportsApi.loadAll.mockResolvedValue(MOCK_REPORT_DATA)
    reportsApi.getFacilityDetail.mockResolvedValue({
      items: [
        {
          id: 'inv-1',
          medicine_name: 'Amoxicillin 500mg',
          available_quantity: 40,
          unit: 'capsules',
          safety_stock: 100,
          stock_status: 'critical',
        },
      ],
    })
    reportsApi.getTransferAuditTrail.mockResolvedValue({ items: [] })
  })

  it('renders loading, SIMULATED banner, all 8 KPIs, analytical sections, filters, empty state, and no mutation buttons', async () => {
    render(<ReportsPage />)

    expect(screen.getByLabelText('Loading facility analytics')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Metro General Hospital')).toBeInTheDocument()
      expect(screen.getByText('Rural Primary Clinic')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()
    expect(screen.getByText('Reference Date: 2026-12-09')).toBeInTheDocument()
    expect(screen.getByText('5,233')).toBeInTheDocument()
    expect(screen.getByText('1,731')).toBeInTheDocument()

    expect(screen.getByText('A. Inventory Health Report')).toBeInTheDocument()
    expect(screen.getByText('B. Stockout Intelligence Report (14d)')).toBeInTheDocument()
    expect(screen.getByText(/C\. Expiry & FEFO Report/i)).toBeInTheDocument()
    expect(screen.getByText(/D\. Surplus & Redistribution Report/i)).toBeInTheDocument()
    expect(screen.getByText('E. Procurement Report')).toBeInTheDocument()
    expect(screen.getByText('F. Facility-wise Analytics (2)')).toBeInTheDocument()
    expect(screen.getByText(/G\. Audit & Operational Summary/i)).toBeInTheDocument()

    // Facility filter triggers loadAll and filters table
    fireEvent.change(screen.getByLabelText('Facility'), { target: { value: 'fac-1' } })
    await waitFor(() => {
      expect(reportsApi.loadAll).toHaveBeenCalledWith({ horizonDays: 14, facilityId: 'fac-1' })
    })
    expect(screen.getByText('F. Facility-wise Analytics (1)')).toBeInTheDocument()

    // Search miss -> empty state + Clear Filters
    fireEvent.change(screen.getByLabelText('Search Facilities'), { target: { value: 'MISSING' } })
    expect(screen.getByText('No facility analytics match your selected filters.')).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button', { name: 'Clear Filters' })[0])
    await waitFor(() => {
      expect(screen.getByText('F. Facility-wise Analytics (2)')).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: 'Inspect report for Metro General Hospital' })
      ).toBeInTheDocument()
    })

    // Inspect facility drawer
    fireEvent.click(screen.getByRole('button', { name: 'Inspect report for Metro General Hospital' }))
    await waitFor(() => {
      expect(reportsApi.getFacilityDetail).toHaveBeenCalledWith('fac-1')
      expect(screen.getByText('Amoxicillin 500mg')).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Close report drawer' }))

    // Transfer audit lookup
    fireEvent.change(screen.getByLabelText('Inspect Transfer Workflow Audit Trail'), {
      target: { value: 'trf-1' },
    })
    await waitFor(() => {
      expect(reportsApi.getTransferAuditTrail).toHaveBeenCalledWith('trf-1')
      expect(
        screen.getByText('No workflow transition audit events recorded for this pending proposal yet.')
      ).toBeInTheDocument()
    })

    // Zero mutation buttons
    expect(
      screen.queryByRole('button', { name: /Approve|Reject|Dispatch|Execute|Generate Plan|Seed/i })
    ).not.toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry', async () => {
    reportsApi.loadAll.mockRejectedValueOnce(new Error('Reports endpoint failed'))
    render(<ReportsPage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Reports endpoint failed')
    })

    reportsApi.loadAll.mockResolvedValueOnce(MOCK_REPORT_DATA)
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Metro General Hospital')).toBeInTheDocument()
    })
  })
})
