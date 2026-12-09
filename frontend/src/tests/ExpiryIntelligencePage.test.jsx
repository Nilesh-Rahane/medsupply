import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ExpiryIntelligencePage from '../pages/ExpiryIntelligencePage'
import { expiryApi } from '../api/expiryApi'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'

vi.mock('../api/expiryApi', () => ({
  expiryApi: {
    getOverview: vi.fn(),
    getBatches: vi.fn(),
    getCritical: vi.fn(),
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

const MOCK_OVERVIEW = {
  total_batches_analyzed: 52,
  total_available_units: 5233,
  expired_batches_count: 1,
  expired_units: 25,
  expiring_within_7_days: { batch_count: 3, available_units: 120 },
  expiring_within_15_days: { batch_count: 5, available_units: 220 },
  expiring_within_30_days: { batch_count: 7, available_units: 339 },
  expiring_within_60_days: { batch_count: 12, available_units: 600 },
  expiring_within_90_days: { batch_count: 18, available_units: 900 },
  fefo_note: 'Batches are prioritized First-Expiry-First-Out (FEFO).',
}

const MOCK_BATCHES = [
  {
    batch_id: 'b-1',
    batch_number: 'BATCH-EXP-01',
    facility_id: 'fac-1',
    facility_name: 'Metro General Hospital',
    medicine_id: 'med-1',
    medicine_name: 'Ceftriaxone 1g IV',
    medicine_sku: 'MED-003',
    quantity_on_hand: 25,
    available_quantity: 25,
    expiry_date: '2026-12-01',
    days_until_expiry: -8,
    expiry_status: 'expired',
    is_transferable: false,
    at_risk_value: 250.0,
    recommended_action: 'Quarantine and dispose per protocol.',
  },
  {
    batch_id: 'b-2',
    batch_number: 'BATCH-CRIT-02',
    facility_id: 'fac-2',
    facility_name: 'Central Logistics Hub',
    medicine_id: 'med-2',
    medicine_name: 'Epinephrine 1mg/mL',
    medicine_sku: 'MED-004',
    quantity_on_hand: 60,
    available_quantity: 60,
    expiry_date: '2026-12-14',
    days_until_expiry: 5,
    expiry_status: 'critical',
    is_transferable: true,
    at_risk_value: 480.0,
    recommended_action: 'Redistribute via FEFO to high-demand clinic.',
  },
]

describe('ExpiryIntelligencePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    expiryApi.getOverview.mockResolvedValue(MOCK_OVERVIEW)
    expiryApi.getBatches.mockResolvedValue({ items: MOCK_BATCHES, total: 2 })
    expiryApi.getCritical.mockResolvedValue({ items: MOCK_BATCHES, total: 2 })
    facilitiesApi.list.mockResolvedValue({
      items: [{ id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' }],
    })
    inventoryApi.listMedicines.mockResolvedValue({
      items: [{ id: 'med-1', sku: 'MED-003', name: 'Ceftriaxone 1g IV' }],
    })
  })

  it('renders SIMULATED banner, expiry KPIs, filters, critical tab, and batch drawer', async () => {
    render(<ExpiryIntelligencePage />)

    expect(screen.getByLabelText('Loading expiry batches')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Expiry Risk Explorer (2)')).toBeInTheDocument()
      expect(screen.getByText('BATCH-EXP-01')).toBeInTheDocument()
      expect(screen.getByText('BATCH-CRIT-02')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()
    expect(screen.getByText('52')).toBeInTheDocument()
    expect(screen.getByText('3 / 5')).toBeInTheDocument()

    // Filter by window 7 days -> excludes expired (-8d), keeps 5d
    fireEvent.change(screen.getByLabelText('Expiry Window'), { target: { value: '7' } })
    expect(screen.getByText('Expiry Risk Explorer (1)')).toBeInTheDocument()
    expect(screen.queryByText('BATCH-EXP-01')).not.toBeInTheDocument()

    // Switch to Critical & Expired tab and reset filters
    fireEvent.click(screen.getByRole('tab', { name: /Critical & Expired/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Reset Filters' }))
    expect(screen.getByText('Expiry Risk Explorer (2)')).toBeInTheDocument()

    // Open batch detail drawer
    fireEvent.click(screen.getByRole('button', { name: 'Inspect batch BATCH-CRIT-02' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Redistribute via FEFO to high-demand clinic.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Close batch drawer' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry', async () => {
    expiryApi.getOverview.mockRejectedValueOnce(new Error('Expiry endpoint down'))
    render(<ExpiryIntelligencePage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Expiry endpoint down')
    })

    expiryApi.getOverview.mockResolvedValueOnce(MOCK_OVERVIEW)
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Expiry Risk Explorer (2)')).toBeInTheDocument()
    })
  })
})
