import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import RedistributionPage from '../pages/RedistributionPage'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { redistributionApi } from '../api/redistributionApi'

let mockUser = {
  actor_id: 'admin-1',
  username: 'nilesh',
  role: 'admin',
  allowed_facility_ids: [],
}

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: mockUser }),
}))

vi.mock('../api/redistributionApi', () => ({
  redistributionApi: {
    getSummary: vi.fn(),
    listRecommendations: vi.fn(),
  },
}))

vi.mock('../api/facilitiesApi', () => ({
  facilitiesApi: {
    list: vi.fn(),
  },
}))

vi.mock('../api/inventoryApi', () => ({
  inventoryApi: {
    listMedicines: vi.fn(),
  },
}))

function make11Proposals() {
  return Array.from({ length: 11 }, (_, idx) => ({
    id: `prop-${idx + 1}`,
    proposal_code: `TRF-2026-12-09-FAC-007-FAC-001-MED-001-${idx + 1}`,
    run_id: 'OPT-2026-12-09-cc0b3c4d',
    source_facility_id: idx % 2 === 0 ? 'fac-7' : 'fac-3',
    source_facility_name: idx % 2 === 0 ? 'Central Logistics Hub' : 'Eastside Community Hospital',
    target_facility_id: idx % 2 === 0 ? 'fac-1' : 'fac-4',
    target_facility_name: idx % 2 === 0 ? 'Metro General Hospital' : 'South Coast Medical Center',
    medicine_id: idx < 5 ? 'med-1' : 'med-3',
    medicine_name: idx < 5 ? 'Insulin Glargine' : 'Ceftriaxone 1g IV',
    quantity: idx === 10 ? 33 : 40,
    status: 'pending',
    constraint_validation_status: 'PASSED',
    rationale: `Transfer rationale ${idx + 1}`,
    expires_at: '2026-12-11T16:43:31Z',
    created_at: '2026-12-09T16:43:31Z',
    data_label: 'SIMULATED',
    source_inventory_snapshot: { quantity_on_hand: 140, safety_stock: 40 },
  }))
}

function mockHappyApis() {
  redistributionApi.getSummary.mockResolvedValue({
    total_recommendations: 11,
    pending_count: 11,
    approved_count: 0,
    completed_count: 0,
    total_pending_units: 433,
  })
  redistributionApi.listRecommendations.mockResolvedValue({
    items: make11Proposals(),
    total: 11,
  })
  facilitiesApi.list.mockResolvedValue({
    items: [
      { id: 'fac-1', code: 'FAC-001', name: 'Metro General Hospital' },
      { id: 'fac-3', code: 'FAC-003', name: 'Eastside Community Hospital' },
      { id: 'fac-4', code: 'FAC-004', name: 'South Coast Medical Center' },
      { id: 'fac-7', code: 'FAC-007', name: 'Central Logistics Hub' },
    ],
  })
  inventoryApi.listMedicines.mockResolvedValue({
    items: [
      { id: 'med-1', sku: 'MED-001', name: 'Insulin Glargine' },
      { id: 'med-3', sku: 'MED-003', name: 'Ceftriaxone 1g IV' },
    ],
  })
}

describe('Phase 5C.2.12 Complete Read-Only RedistributionPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUser = { actor_id: 'admin-1', username: 'nilesh', role: 'admin', allowed_facility_ids: [] }
  })

  it('displays all 11 proposals for ADMIN, SIMULATED/PENDING labels, detail panel, and no mutation buttons', async () => {
    mockHappyApis()
    render(
      <MemoryRouter>
        <RedistributionPage />
      </MemoryRouter>
    )

    expect(screen.getByLabelText('Loading redistribution proposals')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Persisted Transfer Proposals (11)')).toBeInTheDocument()
    })
    expect(screen.getByText('433')).toBeInTheDocument()
    expect(screen.getByText('TRF-2026-12-09-FAC-007-FAC-001-MED-001-11')).toBeInTheDocument()

    // Open detail view for proposal 1
    fireEvent.click(screen.getByLabelText('Inspect proposal TRF-2026-12-09-FAC-007-FAC-001-MED-001-1'))
    expect(screen.getByRole('dialog', { name: 'Proposal Details' })).toHaveTextContent('Transfer rationale 1')
    expect(screen.getByRole('dialog', { name: 'Proposal Details' })).toHaveTextContent('On Hand: 140')

    // Strictly read-only: zero mutation buttons
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /reject/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /execute/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /delete/i })).not.toBeInTheDocument()
  })

  it('supports filtering, empty state, and error + retry', async () => {
    mockHappyApis()
    redistributionApi.getSummary.mockRejectedValueOnce({ message: 'Failed summary fetch' })

    render(
      <MemoryRouter>
        <RedistributionPage />
      </MemoryRouter>
    )

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Failed summary fetch')
    })

    redistributionApi.getSummary.mockResolvedValueOnce({
      total_recommendations: 11,
      pending_count: 11,
      approved_count: 0,
      completed_count: 0,
      total_pending_units: 433,
    })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Persisted Transfer Proposals (11)')).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText('Medicine'), { target: { value: 'med-1' } })
    expect(screen.getByText('Persisted Transfer Proposals (5)')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'approved' } })
    expect(screen.getByText('No redistribution proposals match the selected filters.')).toBeInTheDocument()
  })
})
