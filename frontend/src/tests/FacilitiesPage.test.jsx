import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FacilitiesPage from '../pages/FacilitiesPage'
import { analyticsApi } from '../api/analyticsApi'
import { facilitiesApi } from '../api/facilitiesApi'

vi.mock('../api/facilitiesApi', () => ({
  facilitiesApi: {
    list: vi.fn(),
    getAnalyticsDetail: vi.fn(),
    getInventoryDetail: vi.fn(),
  },
}))

vi.mock('../api/analyticsApi', () => ({
  analyticsApi: {
    getOverview: vi.fn(),
  },
}))

const MOCK_FACILITIES = [
  {
    id: 'fac-1',
    code: 'FAC-001',
    name: 'Metro General Hospital',
    type: 'hospital',
    region: 'North',
    coordinates: { lat: 19.07, lng: 72.87 },
    storage_capacity_units: 5000,
    cold_chain_capable: true,
    status: 'active',
    data_label: 'SIMULATED',
  },
  {
    id: 'fac-2',
    code: 'FAC-002',
    name: 'Rural Primary Clinic',
    type: 'clinic',
    region: 'South',
    coordinates: { lat: 12.97, lng: 77.59 },
    storage_capacity_units: 1200,
    cold_chain_capable: false,
    status: 'active',
    data_label: 'SIMULATED',
  },
]

const MOCK_OVERVIEW = {
  facility_summaries: [
    {
      facility_id: 'fac-1',
      total_medicines: 5,
      total_on_hand: 800,
      total_reserved: 50,
      total_available: 750,
      critical_count: 2,
      high_risk_count: 1,
      watch_count: 0,
      healthy_count: 2,
    },
    {
      facility_id: 'fac-2',
      total_medicines: 5,
      total_on_hand: 400,
      total_reserved: 0,
      total_available: 400,
      critical_count: 0,
      high_risk_count: 0,
      watch_count: 1,
      healthy_count: 4,
    },
  ],
}

const MOCK_DETAIL = {
  summary: {
    facility_id: 'fac-1',
    total_medicines: 5,
    total_on_hand: 800,
    total_reserved: 50,
    total_available: 750,
    critical_count: 2,
  },
  items: [
    {
      id: 'inv-1',
      medicine_sku: 'MED-001',
      medicine_name: 'Amoxicillin 500mg',
      unit: 'capsules',
      available_quantity: 40,
      safety_stock: 100,
      avg_daily_consumption: 20,
      days_of_inventory_remaining: 2.0,
      stock_status: 'critical',
    },
  ],
  data_label: 'SIMULATED',
}

describe('FacilitiesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    facilitiesApi.list.mockResolvedValue({ items: MOCK_FACILITIES, total: 2 })
    analyticsApi.getOverview.mockResolvedValue(MOCK_OVERVIEW)
    facilitiesApi.getAnalyticsDetail.mockResolvedValue(MOCK_DETAIL)
  })

  it('renders SIMULATED banner, KPIs, directory, filters, and detail drawer', async () => {
    render(<FacilitiesPage />)

    expect(screen.getByLabelText('Loading facilities')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('Metro General Hospital')).toBeInTheDocument()
      expect(screen.getByText('Rural Primary Clinic')).toBeInTheDocument()
    })

    expect(screen.getByText(/SIMULATED DEMO DATA/i)).toBeInTheDocument()
    expect(screen.getByText('Facility Directory (2)')).toBeInTheDocument()
    expect(screen.getByText('6,200')).toBeInTheDocument()

    // Filter by cold chain
    fireEvent.change(screen.getByLabelText('Cold Chain'), { target: { value: 'yes' } })
    expect(screen.getByText('Facility Directory (1)')).toBeInTheDocument()
    expect(screen.queryByText('Rural Primary Clinic')).not.toBeInTheDocument()

    // Search miss -> empty state + Clear Filters
    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'NONEXISTENT' } })
    expect(screen.getByText('No facilities match your selected filters.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear Filters' }))
    expect(screen.getByText('Facility Directory (2)')).toBeInTheDocument()

    // Open detail drawer via fixed analytics endpoint
    fireEvent.click(screen.getByRole('button', { name: 'Inspect Metro General Hospital' }))
    await waitFor(() => {
      expect(facilitiesApi.getAnalyticsDetail).toHaveBeenCalledWith('fac-1')
      expect(screen.getByText('Amoxicillin 500mg')).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Close facility drawer' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry', async () => {
    facilitiesApi.list.mockRejectedValueOnce(new Error('Network unavailable'))
    render(<FacilitiesPage />)

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Network unavailable')
    })

    facilitiesApi.list.mockResolvedValueOnce({ items: MOCK_FACILITIES, total: 2 })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      expect(screen.getByText('Metro General Hospital')).toBeInTheDocument()
    })
  })
})
