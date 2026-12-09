import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { authApi } from '../api/authApi'
import apiClient from '../api/client'

vi.mock('../api/authApi', () => ({
  authApi: {
    me: vi.fn(),
    login: vi.fn(),
    logout: vi.fn(),
  },
}))

describe('Phase 5C.1 Authentication & Session Flow', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.pushState({}, '', '/')
  })

  it('redirects unauthenticated users to /login and blocks protected routes', async () => {
    authApi.me.mockRejectedValueOnce({ status: 401, message: 'Authentication required' })
    render(<App />)
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Sign in to MedSupply' })).toBeInTheDocument()
    })
    expect(screen.queryByRole('heading', { name: 'Executive Dashboard' })).not.toBeInTheDocument()
  })

  it('handles login failure and successful login navigation without localStorage persistence', async () => {
    authApi.me.mockRejectedValueOnce({ status: 401 })
    authApi.login.mockRejectedValueOnce({ status: 401, message: 'Invalid username or password.' })
    const setLocalSpy = vi.spyOn(Storage.prototype, 'setItem')

    render(<App />)
    await waitFor(() => {
      expect(screen.getByLabelText('Username or Email')).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'admin_op' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'WrongPassword' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(screen.getByText('Invalid username or password.')).toBeInTheDocument()
    })

    authApi.login.mockResolvedValueOnce({
      actor_id: 'admin-1',
      username: 'admin_op',
      role: 'admin',
      allowed_facility_ids: [],
    })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'StrongAdminPassword!123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Executive Dashboard' })).toBeInTheDocument()
    })
    expect(setLocalSpy).not.toHaveBeenCalled()
    expect(window.localStorage.length).toBe(0)
    setLocalSpy.mockRestore()
  })

  it('supports logout and expired-session redirect via 401 interceptor', async () => {
    authApi.me.mockResolvedValueOnce({
      actor_id: 'mgr-1',
      username: 'mgr_fac1',
      role: 'facility_manager',
      allowed_facility_ids: ['fac-1'],
    })
    authApi.logout.mockResolvedValueOnce({ status: 'logged_out' })

    render(<App />)
    await waitFor(() => {
      expect(screen.getByText('mgr_fac1')).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Log out' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Sign in to MedSupply' })).toBeInTheDocument()
    })

    // Re-authenticate, then simulate expired session (401 from non-auth API via Axios response interceptor)
    authApi.login.mockResolvedValueOnce({
      actor_id: 'mgr-1',
      username: 'mgr_fac1',
      role: 'facility_manager',
      allowed_facility_ids: ['fac-1'],
    })
    fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'mgr_fac1' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'StrongMgrPassword!123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => {
      expect(screen.getByText('mgr_fac1')).toBeInTheDocument()
    })

    const rejectedHandler = apiClient.interceptors.response.handlers[0].rejected
    await act(async () => {
      await rejectedHandler({
        response: { status: 401, data: { error: { code: 'UNAUTHORIZED', message: 'Expired' } } },
        config: { url: '/assistant/chat' },
      }).catch(() => {})
    })

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Sign in to MedSupply' })).toBeInTheDocument()
    })
  })
})
