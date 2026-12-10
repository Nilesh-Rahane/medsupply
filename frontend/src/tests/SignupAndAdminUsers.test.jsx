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

describe('Signup, Pending Approval & Admin User Management', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.pushState({}, '', '/login')
  })

  it('supports Login/Sign Up navigation, client validation, and successful registration message', async () => {
    authApi.me.mockRejectedValueOnce({ status: 401 })
    authApi.signup.mockResolvedValueOnce({
      status: 'pending_approval',
      message:
        'Your registration has been submitted successfully. Your account is pending administrator approval.',
      email: 'priya@hospital.org',
      role: 'viewer',
      account_status: 'pending',
    })

    render(<App />)
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: 'Sign Up' })).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('tab', { name: 'Sign Up' }))
    expect(screen.getByRole('heading', { name: 'Request MedSupply Access' })).toBeInTheDocument()

    // Validation: mismatched passwords
    fireEvent.change(screen.getByLabelText('Full Name'), { target: { value: 'Dr. Priya Nair' } })
    fireEvent.change(screen.getByLabelText('Organization / Hospital Name'), {
      target: { value: 'Metro General Hospital' },
    })
    fireEvent.change(screen.getByLabelText('Email Address'), { target: { value: 'priya@hospital.org' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'StrongPassword!123' } })
    fireEvent.change(screen.getByLabelText('Confirm Password'), { target: { value: 'MismatchPassword!123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit Registration' }))

    expect(screen.getByText('Password and confirm password do not match.')).toBeInTheDocument()
    expect(authApi.signup).not.toHaveBeenCalled()

    // Fix confirm password and submit
    fireEvent.change(screen.getByLabelText('Confirm Password'), { target: { value: 'StrongPassword!123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit Registration' }))

    await waitFor(() => {
      expect(
        screen.getByText(
          'Your registration has been submitted successfully. Your account is pending administrator approval.'
        )
      ).toBeInTheDocument()
    })

    // Return to Login tab
    fireEvent.click(screen.getByRole('button', { name: 'Return to Login' }))
    expect(screen.getByRole('heading', { name: 'Sign in to MedSupply' })).toBeInTheDocument()
  })

  it('displays pending approval message when a pending user attempts to log in', async () => {
    authApi.me.mockRejectedValueOnce({ status: 401 })
    authApi.login.mockRejectedValueOnce({
      status: 403,
      message: 'Your account is pending administrator approval.',
    })

    render(<App />)
    await waitFor(() => {
      expect(screen.getByLabelText('Username or Email')).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'priya@hospital.org' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'StrongPassword!123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(screen.getByText('Your account is pending administrator approval.')).toBeInTheDocument()
    })
  })

  it('allows ADMIN to view pending users, approve with role/facility, and reject registrations', async () => {
    window.history.pushState({}, '', '/admin/users')
    authApi.me.mockResolvedValueOnce({
      actor_id: 'admin-1',
      username: 'nilesh',
      role: 'admin',
      allowed_facility_ids: [],
    })
    facilitiesApi.list.mockResolvedValue({
      items: [{ id: 'fac-1', name: 'Central General Hospital', code: 'FAC-001' }],
    })
    adminApi.listUsers.mockResolvedValue({
      items: [
        {
          id: 'user-pending-1',
          username: 'priya@hospital.org',
          email: 'priya@hospital.org',
          full_name: 'Dr. Priya Nair',
          organization: 'Metro General Hospital',
          role: 'viewer',
          status: 'pending',
          allowed_facility_ids: [],
          created_at: '2026-12-10T06:00:00Z',
        },
      ],
      total: 1,
    })
    adminApi.approveUser.mockResolvedValueOnce({
      user: { id: 'user-pending-1', status: 'approved', role: 'facility_manager' },
      message: 'User account approved successfully.',
    })
    adminApi.rejectUser.mockResolvedValueOnce({
      user: { id: 'user-pending-1', status: 'rejected' },
      message: 'User registration rejected.',
    })

    render(<App />)

    await waitFor(() => {
      expect(screen.getByText('Dr. Priya Nair')).toBeInTheDocument()
    })
    expect(screen.getByText('Metro General Hospital')).toBeInTheDocument()
    expect(screen.getByText('priya@hospital.org')).toBeInTheDocument()

    // Open approval panel, choose role + facility, confirm
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    fireEvent.change(screen.getByLabelText('Assigned Role'), { target: { value: 'facility_manager' } })
    fireEvent.click(screen.getByLabelText('Central General Hospital'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Approval' }))

    await waitFor(() => {
      expect(adminApi.approveUser).toHaveBeenCalledWith('user-pending-1', {
        role: 'facility_manager',
        allowed_facility_ids: ['fac-1'],
        notes: undefined,
      })
    })

    // Test reject control
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    await waitFor(() => {
      expect(adminApi.rejectUser).toHaveBeenCalledWith('user-pending-1', {
        reason: 'Rejected by administrator',
      })
    })
  })

  it('restricts /admin/users and hides User Approvals link for non-admin users', async () => {
    window.history.pushState({}, '', '/admin/users')
    authApi.me.mockResolvedValueOnce({
      actor_id: 'viewer-1',
      username: 'judge_demo',
      role: 'viewer',
      allowed_facility_ids: ['fac-1'],
    })

    render(<App />)

    await waitFor(() => {
      expect(screen.getByText('Access Restricted')).toBeInTheDocument()
    })
    expect(screen.queryByRole('link', { name: 'User Approvals' })).not.toBeInTheDocument()
  })
})
