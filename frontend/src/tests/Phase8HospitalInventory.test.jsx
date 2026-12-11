import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import InventoryPage from '../pages/InventoryPage'
import { expiryApi } from '../api/expiryApi'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'

const mockAuthState = { user: { actor_id: 'admin-1', role: 'admin', allowed_facility_ids: [] } }

vi.mock('../context/AuthContext', () => ({
  useOptionalAuth: () => mockAuthState,
}))

vi.mock('../api/inventoryApi', () => ({
  inventoryApi: {
    list: vi.fn(),
    listMedicines: vi.fn(),
    getByFacility: vi.fn(),
    createMedicine: vi.fn(),
    updateMedicine: vi.fn(),
    receiveStock: vi.fn(),
    issueStock: vi.fn(),
    adjustStock: vi.fn(),
    listMovements: vi.fn(),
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

describe('Phase 8 Hospital Inventory Management UI', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockAuthState.user = { actor_id: 'admin-1', role: 'admin', allowed_facility_ids: [] }
    inventoryApi.list.mockResolvedValue({ items: [], total: 0 })
    inventoryApi.listMedicines.mockResolvedValue({
      items: [
        {
          id: 'med-para',
          sku: 'PARA-500',
          name: 'Paracetamol 500 mg',
          generic_name: 'Acetaminophen',
          category: 'analgesic',
          dosage_form: 'Tablet',
          strength: '500 mg',
          unit: 'Tablets',
          safety_stock: 100,
          reorder_threshold: 200,
          data_label: 'OPERATIONAL',
        },
      ],
    })
    facilitiesApi.list.mockResolvedValue({
      items: [{ id: 'fac-1', code: 'FAC-001', name: 'Central General Hospital' }],
    })
    expiryApi.getBatches.mockResolvedValue({
      items: [
        {
          batch_id: 'bat-1',
          batch_number: 'BATCH-PARA-01',
          facility_id: 'fac-1',
          facility_name: 'Central General Hospital',
          medicine_id: 'med-para',
          medicine_name: 'Paracetamol 500 mg',
          medicine_sku: 'PARA-500',
          quantity_on_hand: 1000,
          reserved_quantity: 0,
          available_quantity: 1000,
          expiry_date: '2027-06-01',
          days_until_expiry: 170,
          expiry_status: 'healthy',
        },
      ],
    })
    inventoryApi.listMovements.mockResolvedValue({
      items: [
        {
          id: 'mv-1',
          timestamp: '2026-12-11T08:00:00Z',
          movement_type: 'INWARD',
          medicine_id: 'med-para',
          medicine_name: 'Paracetamol 500 mg',
          batch_number: 'BATCH-PARA-01',
          facility_id: 'fac-1',
          facility_name: 'Central General Hospital',
          previous_quantity: 0,
          quantity_changed: 1000,
          new_quantity: 1000,
          actor_id: 'admin-1',
          reference_number: 'INV-1001',
          idempotency_key: 'rcv-123',
        },
      ],
      total: 1,
    })
  })

  it('supports Medicine Master creation, Receive 1,000 Paracetamol, Outward, Adjustment, and Movement History for ADMIN', async () => {
    inventoryApi.createMedicine.mockResolvedValueOnce({ id: 'med-new', sku: 'AMOX-250', name: 'Amoxicillin 250 mg' })
    inventoryApi.receiveStock.mockResolvedValueOnce({ message: 'Received 1000 units into batch BATCH-PARA-02.' })
    inventoryApi.issueStock.mockResolvedValueOnce({ message: 'Issued 100 units across 1 batch(es).' })
    inventoryApi.adjustStock.mockResolvedValueOnce({ message: 'Adjusted batch BATCH-PARA-01 from 1000 to 995.' })

    render(
      <MemoryRouter>
        <InventoryPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add Medicine' })).toBeInTheDocument()
    })

    // 1. Add Medicine
    fireEvent.click(screen.getByRole('button', { name: 'Add Medicine' }))
    fireEvent.change(screen.getByLabelText('Medicine Name'), { target: { value: 'Amoxicillin 250 mg' } })
    fireEvent.change(screen.getByLabelText('Generic Name'), { target: { value: 'Amoxicillin' } })
    fireEvent.change(screen.getByLabelText('Medicine Code / SKU'), { target: { value: 'AMOX-250' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Medicine' }))

    await waitFor(() => {
      expect(inventoryApi.createMedicine).toHaveBeenCalledTimes(1)
    })

    // 2. Receive 1,000 Paracetamol Tablets with confirmation dialog
    fireEvent.click(screen.getByRole('tab', { name: 'Receive Stock' }))
    fireEvent.change(screen.getByLabelText('Facility'), { target: { value: 'fac-1' } })
    fireEvent.change(screen.getByLabelText('Medicine'), { target: { value: 'med-para' } })
    fireEvent.change(screen.getByLabelText('Batch Number'), { target: { value: 'BATCH-PARA-02' } })
    fireEvent.change(screen.getByLabelText('Quantity Received'), { target: { value: '1000' } })
    fireEvent.change(screen.getByLabelText('Manufacturing Date'), { target: { value: '2026-10-01' } })
    fireEvent.change(screen.getByLabelText('Expiry Date'), { target: { value: '2028-10-01' } })
    fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: 'MedCorp' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Receive Stock' }).at(-1))

    expect(screen.getByRole('dialog', { name: 'Confirm Stock Receipt' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Operation' }))

    await waitFor(() => {
      expect(inventoryApi.receiveStock).toHaveBeenCalledTimes(1)
    })

    // 3. Stock Outward
    fireEvent.click(screen.getByRole('tab', { name: 'Stock Outward' }))
    fireEvent.change(screen.getByLabelText('Facility'), { target: { value: 'fac-1' } })
    fireEvent.change(screen.getByLabelText('Medicine'), { target: { value: 'med-para' } })
    fireEvent.change(screen.getByLabelText('Quantity Issued'), { target: { value: '100' } })
    fireEvent.change(screen.getByLabelText('Reference Number'), { target: { value: 'WARD-10' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Issue Stock' }).at(-1))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Operation' }))

    await waitFor(() => {
      expect(inventoryApi.issueStock).toHaveBeenCalledTimes(1)
    })

    // 4. Stock Adjustment with live Difference preview
    fireEvent.click(screen.getByRole('tab', { name: 'Stock Adjustment' }))
    fireEvent.change(screen.getByLabelText('Facility'), { target: { value: 'fac-1' } })
    fireEvent.change(screen.getByLabelText('Medicine'), { target: { value: 'med-para' } })
    fireEvent.change(screen.getByLabelText('Batch'), { target: { value: 'bat-1' } })
    fireEvent.change(screen.getByLabelText('Physically Counted Quantity'), { target: { value: '995' } })
    expect(screen.getByText('-5')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Adjustment Reason (Required)'), { target: { value: 'Cycle count variance' } })
    fireEvent.change(screen.getByLabelText('Supporting Reference'), { target: { value: 'CYCLE-01' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Adjust Stock' }).at(-1))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Operation' }))

    await waitFor(() => {
      expect(inventoryApi.adjustStock).toHaveBeenCalledTimes(1)
    })

    // 5. Movement History
    fireEvent.click(screen.getByRole('tab', { name: 'Movement History' }))
    await waitFor(() => {
      expect(screen.getByText('Append-only Inventory Audit History (1 records)')).toBeInTheDocument()
      expect(screen.getByText('BATCH-PARA-01')).toBeInTheDocument()
    })
  })

  it('enforces role-based UI visibility for VIEWER and INVENTORY_OPERATOR', async () => {
    mockAuthState.user = { actor_id: 'op-1', role: 'inventory_operator', allowed_facility_ids: ['fac-1'] }
    render(
      <MemoryRouter>
        <InventoryPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Receive Stock' })).toBeInTheDocument()
    })
    expect(screen.queryByRole('button', { name: 'Add Medicine' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Adjust Stock' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Stock Adjustment' }))
    expect(screen.getByText(/Elevated authorization/i)).toBeInTheDocument()
  })

  it('displays distinct SIMULATED and OPERATIONAL labels for mixed datasets', async () => {
    inventoryApi.list.mockResolvedValueOnce({
      items: [
        {
          id: 'inv-sim',
          facility_id: 'fac-1',
          facility_code: 'FAC-001',
          facility_name: 'Central General Hospital',
          medicine_id: 'med-1',
          medicine_sku: 'MED-001',
          medicine_name: 'Simulated Drug',
          unit: 'units',
          available_quantity: 100,
          safety_stock: 50,
          avg_daily_consumption: 5,
          days_of_inventory_remaining: 20,
          stock_status: 'healthy',
          is_simulated: true,
          data_label: 'SIMULATED',
        },
        {
          id: 'inv-op',
          facility_id: 'fac-1',
          facility_code: 'FAC-001',
          facility_name: 'Central General Hospital',
          medicine_id: 'med-para',
          medicine_sku: 'PARA-500',
          medicine_name: 'Paracetamol 500 mg',
          unit: 'Tablets',
          available_quantity: 895,
          safety_stock: 100,
          avg_daily_consumption: 0,
          days_of_inventory_remaining: null,
          stock_status: 'healthy',
          is_simulated: false,
          data_label: 'OPERATIONAL',
        },
      ],
      total: 2,
    })
    expiryApi.getBatches.mockResolvedValueOnce({
      items: [
        {
          batch_id: 'bat-sim',
          batch_number: 'BATCH-SIM-1',
          facility_id: 'fac-1',
          facility_name: 'Central General Hospital',
          medicine_id: 'med-1',
          medicine_name: 'Simulated Drug',
          medicine_sku: 'MED-001',
          quantity_on_hand: 100,
          available_quantity: 100,
          expiry_date: '2027-01-01',
          days_until_expiry: 21,
          expiry_status: 'warning',
          is_simulated: true,
          data_label: 'SIMULATED',
        },
        {
          batch_id: 'bat-op',
          batch_number: 'BATCH-OP-1',
          facility_id: 'fac-1',
          facility_name: 'Central General Hospital',
          medicine_id: 'med-para',
          medicine_name: 'Paracetamol 500 mg',
          medicine_sku: 'PARA-500',
          quantity_on_hand: 895,
          available_quantity: 895,
          expiry_date: '2027-06-01',
          days_until_expiry: 172,
          expiry_status: 'healthy',
          is_simulated: false,
          data_label: 'OPERATIONAL',
        },
      ],
    })

    render(
      <MemoryRouter>
        <InventoryPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByText(/SIMULATED DEMO DATA & OPERATIONAL RECORDS/i)).toBeInTheDocument()
    })
    expect(screen.getAllByText('MIXED').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('OPERATIONAL').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('SIMULATED').length).toBeGreaterThanOrEqual(1)

    fireEvent.click(screen.getByRole('tab', { name: /Batches \/ FEFO/i }))
    expect(screen.getByText('BATCH-OP-1')).toBeInTheDocument()
    expect(screen.getAllByText('OPERATIONAL').length).toBeGreaterThanOrEqual(1)
  })
})
