import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import App from '../App'
import { authApi } from '../api/authApi'

vi.mock('../api/authApi', () => ({
  authApi: {
    me: vi.fn(),
    login: vi.fn(),
    logout: vi.fn(),
  },
}))

describe('MedSupply App Shell', () => {
  it('renders brand identity and executive dashboard for authenticated session', async () => {
    authApi.me.mockResolvedValue({
      actor_id: 'admin-1',
      username: 'admin_op',
      role: 'admin',
      allowed_facility_ids: [],
    })
    render(<App />)
    await waitFor(() => {
      expect(screen.getByText('MedSupply')).toBeInTheDocument()
    })
    expect(screen.getByText('Predict. Plan. Prevent.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Executive Dashboard' })).toBeInTheDocument()
    expect(screen.getByText('admin_op')).toBeInTheDocument()
  })
})
