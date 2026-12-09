import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InventoryPage from '../pages/InventoryPage'
import { expiryApi } from '../api/expiryApi'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'

vi.mock('../api/inventoryApi', () => ({
  inventoryApi: {
    list: vi.fn(),
    listMedicines: vi.fn(),
    getByFacility: vi.fn(),
  },
}))

vi.mock('../api/expiryApi', () => ({
  expiryApi: {
    getBatches: vi.fn(),
  },
}))

vi.mock('../api/facilitiesApi', () => ({
  facilitiesApi: {
    list: vi.fn(),
  },
}))

const MOCK_INVENTORY = [
  {
    id: 'inv-1',
    facility_id: 'fac-1',
    facility_code: 'FAC-001',
    facility_name: 'Metro General Hospital',
    medicine_id: 'med-1',
    medicine_sku: 'MED-001',
    medicine_name: 'Amoxicillin 500mg',
    unit: 'capsules',
    quantity_on_hand: 100,
    quantity_reserved: 10,
    available_quantity: 90,
    safety_stock: 150,
    reorder_point: 200,
    lead_time_days: 5,
    avg_daily_consumption: 30,
    days_of_inventory_remaining: 3.0,
    stock_status: 'critical',
  },
  {
    id: 'inv-2',
    facility_id: 'fac-2',
    facility_code: 'FAC-002',
    facility_name: 'Rural Primary Clinic',
    medicine_id: 'med-2',
    medicine_sku: 'MED-002',
    medicine_name: 'Insulin Glargine',
    unit: 'vials',
    quantity_on_hand: 500,
    quantity_reserved: 0,
    available_quantity: 500,
    safety_stock: 100,
    reorder_point: 140,
    lead_time_days: 4,
    avg_daily_consumption: 10,
    days_of_inventory_remaining: 50.0,
    stock_status: 'healthy',
  },
]

const MOCK_BATCHES = [
  {
    batch_id: 'bat-1',
    batch_number: 'BATCH-FAC-001-MED-001-01',
    facility_id: 'fac-1',
    facility_name: 'Metro General Hospital',
    medicine_id: 'med-1',
    medicine_name: 'Amoxicillin 500mg',
    medicine_sku: 'MED-001',
    quantity_on_hand: 100,
    reserved_quantity: 10,
    available_quantity: 90,
    expiry_date: '2026-12-14',
    days_until_expiry: 4,
    expiry_status: 'critical',
    recommended_action: 'Prioritize immediate clinical dispatch (FEFO).',
  },
]

describe('InventoryPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    inventoryApi.list.mockResolvedValue({ items: MOCK_INVENTORY, total: 2 })
    inventoryApi.listMedicines.mockResolvedValue({
      items: [
        { id: 'med-1', sku: 'MED-001', name: 'Amoxicillin 500mg' },
        { id: 'med-2', sku: 'MED-002', name: 'Insulin Glargine' },
      ],
    })
    facilitiesApi.list.mockResolvedValue({
      items: [
        { id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' },
        { id: 'fac-2', code: 'FAC-002', name: 'Rural Primary Clinic' },
      ],
    })
    expiryApi.getBatches.mockResolvedValue({ items: MOCK_BATCHES, total: 1 })
  })

  it('renders SIMULATED banner, Inventory Matrix, filters, FEFO tab, and detail dialogs', async () => {
    render(<InventoryPage />)

    expect(screen.getByLabelText('Loading inventory records')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Inventory Matrix (2)' })).toBeInTheDocument()
      expect(screen.getByText('Amoxicillin 500mg')).toBeInTheDocument()
      expect(screen.getByText('Insulin Glargine')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()

    // Filter by risk status -> critical
    fireEvent.change(screen.getByLabelText('Risk Status'), { target: { value: 'critical' } })
    expect(screen.getByRole('heading', { name: 'Inventory Matrix (1)' })).toBeInTheDocument()
    expect(screen.queryByText('Insulin Glargine')).not.toBeInTheDocument()

    // Search miss -> empty state + Clear Filters
    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'UNKNOWN-SKU' } })
    expect(screen.getByText('No inventory records match the selected filters.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear Filters' }))
    expect(screen.getByRole('heading', { name: 'Inventory Matrix (2)' })).toBeInTheDocument()

    // Open inventory detail dialog and verify associated FEFO batch
    fireEvent.click(screen.getByRole('button', { name: 'Inspect inventory FAC-001 MED-001' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('BATCH-FAC-001-MED-001-01')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Close detail dialog' }))

    // Switch to Batches / FEFO tab
    fireEvent.click(screen.getByRole('tab', { name: /Batches \/ FEFO/i }))
    expect(screen.getByText('FEFO Batch Schedule (1)')).toBeInTheDocument()
    expect(screen.getByText('2026-12-14')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Inspect batch BATCH-FAC-001-MED-001-01' }))
    expect(screen.getByText('Prioritize immediate clinical dispatch (FEFO).')).toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry', async () => {
    inventoryApi.list.mockRejectedValueOnce(new Error('Inventory fetch failed'))
    render(<InventoryPage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Inventory fetch failed')
    })

    inventoryApi.list.mockResolvedValueOnce({ items: MOCK_INVENTORY, total: 2 })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Inventory Matrix (2)' })).toBeInTheDocument()
    })
  })
})
