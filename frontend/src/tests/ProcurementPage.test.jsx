import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ProcurementPage from '../pages/ProcurementPage'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { procurementApi } from '../api/procurementApi'

vi.mock('../api/procurementApi', () => ({
  procurementApi: {
    getSummary: vi.fn(),
    listRecommendations: vi.fn(),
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
    CartesianGrid: Mock,
    XAxis: Mock,
    YAxis: Mock,
    Tooltip: Mock,
  }
})

const MOCK_SUMMARY = {
  total_recommendations: 2,
  recommended_status_count: 1,
  ordered_or_approved_count: 1,
  received_count: 0,
  immediate_count: 1,
  urgent_count: 0,
  planned_count: 1,
  total_recommended_units: 80,
  total_estimated_cost: 640.0,
}

const MOCK_RECORDS = [
  {
    id: 'po-rec-1',
    po_number: 'PO-REC-FAC001-MED001',
    run_id: 'PROC-2026-12-09',
    facility_id: 'fac-1',
    facility_code: 'FAC-001',
    facility_name: 'Metro General Hospital',
    medicine_id: 'med-1',
    medicine_sku: 'MED-001',
    medicine_name: 'Amoxicillin 500mg',
    unit: 'capsules',
    recommended_qty: 80,
    total_cost: 640.0,
    urgency: 'IMMEDIATE',
    demand_during_lead_time: 73,
    status: 'recommended',
    calculation_breakdown: { available_stock: 18, safety_stock: 25 },
    explanation: 'Available stock (18) covers below safety stock (25).',
    created_at: '2026-12-09T10:00:00Z',
    data_label: 'SIMULATED',
  },
  {
    id: 'po-ord-1',
    po_number: 'PO-SEED-001',
    run_id: 'seed',
    facility_id: 'fac-2',
    facility_code: 'FAC-002',
    facility_name: 'Rural Primary Clinic',
    medicine_id: 'med-2',
    medicine_sku: 'MED-002',
    medicine_name: 'Insulin Glargine',
    unit: 'vials',
    recommended_qty: 120,
    ordered_qty: 120,
    total_cost: 2400.0,
    urgency: 'PLANNED',
    demand_during_lead_time: 40,
    status: 'ordered',
    calculation_breakdown: {},
    explanation: 'Seeded incoming PO.',
    created_at: '2026-12-05T08:00:00Z',
    data_label: 'SIMULATED',
  },
]

describe('ProcurementPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    procurementApi.getSummary.mockResolvedValue(MOCK_SUMMARY)
    procurementApi.listRecommendations.mockResolvedValue({ items: MOCK_RECORDS, total: 2 })
    facilitiesApi.list.mockResolvedValue({
      items: [{ id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' }],
    })
    inventoryApi.listMedicines.mockResolvedValue({
      items: [{ id: 'med-1', sku: 'MED-001', name: 'Amoxicillin 500mg' }],
    })
  })

  it('renders SIMULATED banner, KPIs, Recommendations & Orders tabs, and read-only drawer', async () => {
    render(<ProcurementPage />)

    expect(screen.getByLabelText('Loading procurement records')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Procurement Recommendations (1)')).toBeInTheDocument()
      expect(screen.getByText('Amoxicillin 500mg')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()
    expect(screen.getAllByText('$640.00').length).toBeGreaterThanOrEqual(1)

    // Open recommendation detail drawer
    fireEvent.click(screen.getByRole('button', { name: 'Inspect procurement PO-REC-FAC001-MED001' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Available stock (18) covers below safety stock (25).')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Close procurement drawer' }))

    // Switch to Procurement Orders tab
    fireEvent.click(screen.getByRole('tab', { name: /Procurement Orders/i }))
    expect(screen.getByText('Existing / Seeded Procurement Orders (1)')).toBeInTheDocument()
    expect(screen.getByText('PO-SEED-001')).toBeInTheDocument()
    expect(screen.getByText('SEEDED DEMO ORDER')).toBeInTheDocument()

    // Verify no mutation buttons exist
    expect(screen.queryByRole('button', { name: /Approve|Reject|Place Order|Generate Plan/i })).not.toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry', async () => {
    procurementApi.getSummary.mockRejectedValueOnce(new Error('Procurement API unavailable'))
    render(<ProcurementPage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Procurement API unavailable')
    })

    procurementApi.getSummary.mockResolvedValueOnce(MOCK_SUMMARY)
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Procurement Recommendations (1)')).toBeInTheDocument()
    })
  })
})
