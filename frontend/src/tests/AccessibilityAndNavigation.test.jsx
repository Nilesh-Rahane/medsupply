import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { adminApi } from '../api/adminApi'
import { authApi } from '../api/authApi'
import { facilitiesApi } from '../api/facilitiesApi'

vi.mock('../api/authApi', () => ({
  authApi: {
    me: vi.fn(),
    login: vi.fn(),
    signup: vi.fn(),
    logout: vi.fn(),
  },
}))

vi.mock('../api/adminApi', () => ({
  adminApi: {
    seed: vi.fn(),
    health: vi.fn(),
    listUsers: vi.fn(),
    approveUser: vi.fn(),
    rejectUser: vi.fn(),
    disableUser: vi.fn(),
  },
}))

vi.mock('../api/facilitiesApi', () => ({
  facilitiesApi: {
    list: vi.fn(),
    getAnalyticsDetail: vi.fn(),
    getInventoryDetail: vi.fn(),
  },
}))

describe('Phase 6 Accessibility, Landmarks, and Edge-Case Coverage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('provides skip-to-content link, main landmark, primary navigation label, and accessible close control', async () => {
    window.history.pushState({}, '', '/')
    authApi.me.mockResolvedValueOnce({
      actor_id: 'admin-1',
      username: 'nilesh',
      role: 'admin',
      allowed_facility_ids: [],
    })

    render(<App />)

    await waitFor(() => {
      expect(screen.getByRole('navigation', { name: 'Primary navigation' })).toBeInTheDocument()
    })

    const skipLink = screen.getByRole('link', { name: 'Skip to main content' })
    expect(skipLink).toHaveAttribute('href', '#main-content')

    const main = screen.getByRole('main')
    expect(main).toHaveAttribute('id', 'main-content')

    expect(screen.getByRole('button', { name: 'Open navigation' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Close navigation' })).toBeInTheDocument()
  })

  it('exposes ARIA tablist/tabpanel semantics and labelled inputs on Login and Sign Up', async () => {
    window.history.pushState({}, '', '/login')
    authApi.me.mockRejectedValueOnce({ status: 401 })

    render(<App />)

    await waitFor(() => {
      expect(screen.getByRole('tablist', { name: 'Authentication mode' })).toBeInTheDocument()
    })

    const loginTab = screen.getByRole('tab', { name: 'Login' })
    const signupTab = screen.getByRole('tab', { name: 'Sign Up' })
    expect(loginTab).toHaveAttribute('aria-selected', 'true')
    expect(signupTab).toHaveAttribute('aria-selected', 'false')
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-login')

    fireEvent.click(signupTab)
    expect(signupTab).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-signup')
    expect(screen.getByLabelText('Full Name')).toBeRequired()
    expect(screen.getByLabelText('Organization / Hospital Name')).toBeRequired()
    expect(screen.getByLabelText('Email Address')).toBeRequired()
    expect(screen.getByLabelText('Password')).toBeRequired()
    expect(screen.getByLabelText('Confirm Password')).toBeRequired()
  })

  it('supports AdminUsersPage accessible table headers, error retry, empty state, and disable flow', async () => {
    window.history.pushState({}, '', '/admin/users')
    authApi.me.mockResolvedValueOnce({
      actor_id: 'admin-1',
      username: 'nilesh',
      role: 'admin',
      allowed_facility_ids: [],
    })
    facilitiesApi.list.mockResolvedValue({ items: [] })
    adminApi.listUsers
      .mockRejectedValueOnce({ message: 'Temporary directory error' })
      .mockResolvedValueOnce({
        items: [
          {
            id: 'user-approved-1',
            username: 'viewer@hospital.org',
            email: 'viewer@hospital.org',
            full_name: 'Dr. Ravi Kumar',
            organization: 'State Hospital',
            role: 'viewer',
            status: 'approved',
            allowed_facility_ids: [],
            created_at: '2026-12-10T06:00:00Z',
          },
        ],
        total: 1,
      })
      .mockResolvedValueOnce({ items: [], total: 0 })

    adminApi.disableUser.mockResolvedValueOnce({
      user: { id: 'user-approved-1', status: 'disabled' },
      message: 'User account disabled.',
    })

    render(<App />)

    // Initial error and retry
    await waitFor(() => {
      expect(screen.getByText('Temporary directory error')).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

    // Table renders with accessible semantics and column scopes
    await waitFor(() => {
      expect(screen.getByRole('table', { name: 'User accounts' })).toBeInTheDocument()
    })
    const colHeaders = screen.getAllByRole('columnheader')
    expect(colHeaders).toHaveLength(6)
    colHeaders.forEach((th) => expect(th).toHaveAttribute('scope', 'col'))

    // Disable approved user
    fireEvent.click(screen.getByRole('button', { name: 'Disable' }))
    await waitFor(() => {
      expect(adminApi.disableUser).toHaveBeenCalledWith('user-approved-1', {
        reason: 'Disabled by administrator',
      })
    })
    expect(screen.getByRole('status')).toHaveTextContent('User account disabled.')
    expect(screen.getByText('No user accounts found for this filter.')).toBeInTheDocument()
  })
})
