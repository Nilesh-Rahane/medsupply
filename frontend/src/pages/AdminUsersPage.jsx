import { useCallback, useEffect, useState } from 'react'
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  UserX,
} from 'lucide-react'
import { adminApi } from '../api/adminApi'
import { facilitiesApi } from '../api/facilitiesApi'
import PageHeader from '../components/common/PageHeader'
import { useAuth } from '../context/AuthContext'

const STATUS_TABS = [
  { key: 'pending', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'disabled', label: 'Disabled' },
  { key: 'all', label: 'All Users' },
]

const ROLE_OPTIONS = [
  { value: 'viewer', label: 'Viewer (Read-Only)' },
  { value: 'inventory_operator', label: 'Inventory Operator' },
  { value: 'facility_manager', label: 'Facility Manager' },
  { value: 'admin', label: 'Administrator' },
]

const STATUS_BADGE = {
  pending: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
  approved: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  active: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  rejected: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
  disabled: 'border-slate-600 bg-slate-800/80 text-slate-400',
}

function formatDate(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}

export default function AdminUsersPage() {
  const { user: currentUser } = useAuth()
  const [statusFilter, setStatusFilter] = useState('pending')
  const [users, setUsers] = useState([])
  const [facilities, setFacilities] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [actionMessage, setActionMessage] = useState(null)
  const [actionError, setActionError] = useState(null)

  // Approval panel state
  const [approvingUser, setApprovingUser] = useState(null)
  const [selectedRole, setSelectedRole] = useState('viewer')
  const [selectedFacilities, setSelectedFacilities] = useState([])
  const [approvalNotes, setApprovalNotes] = useState('')
  const [busyUserId, setBusyUserId] = useState(null)

  const loadData = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [usersRes, facRes] = await Promise.all([
        adminApi.listUsers(statusFilter === 'all' ? undefined : statusFilter),
        facilitiesApi.list({ page_size: 100 }).catch(() => ({ items: [] })),
      ])
      setUsers(usersRes?.items || [])
      setFacilities(facRes?.items || [])
    } catch (err) {
      setError(err?.message || 'Failed to load user registrations.')
    } finally {
      setLoading(false)
    }
  }, [statusFilter])

  useEffect(() => {
    loadData()
  }, [loadData])

  const openApprovalPanel = (u) => {
    setApprovingUser(u)
    setSelectedRole(u.role || 'viewer')
    setSelectedFacilities(u.allowed_facility_ids || [])
    setApprovalNotes('')
    setActionError(null)
  }

  const toggleFacility = (facId) => {
    setSelectedFacilities((prev) =>
      prev.includes(facId) ? prev.filter((id) => id !== facId) : [...prev, facId]
    )
  }

  const handleConfirmApprove = async (e) => {
    e.preventDefault()
    if (!approvingUser || busyUserId) return
    setBusyUserId(approvingUser.id)
    setActionError(null)
    setActionMessage(null)
    try {
      const res = await adminApi.approveUser(approvingUser.id, {
        role: selectedRole,
        allowed_facility_ids: selectedRole === 'admin' ? [] : selectedFacilities,
        notes: approvalNotes.trim() || undefined,
      })
      setActionMessage(res?.message || `Approved ${approvingUser.email || approvingUser.username}.`)
      setApprovingUser(null)
      await loadData()
    } catch (err) {
      setActionError(err?.message || 'Could not approve user.')
    } finally {
      setBusyUserId(null)
    }
  }

  const handleReject = async (u) => {
    if (busyUserId) return
    setBusyUserId(u.id)
    setActionError(null)
    setActionMessage(null)
    try {
      const res = await adminApi.rejectUser(u.id, { reason: 'Rejected by administrator' })
      setActionMessage(res?.message || `Rejected ${u.email || u.username}.`)
      await loadData()
    } catch (err) {
      setActionError(err?.message || 'Could not reject user.')
    } finally {
      setBusyUserId(null)
    }
  }

  const handleDisable = async (u) => {
    if (busyUserId) return
    setBusyUserId(u.id)
    setActionError(null)
    setActionMessage(null)
    try {
      const res = await adminApi.disableUser(u.id, { reason: 'Disabled by administrator' })
      setActionMessage(res?.message || `Disabled ${u.email || u.username}.`)
      await loadData()
    } catch (err) {
      setActionError(err?.message || 'Could not disable user.')
    } finally {
      setBusyUserId(null)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="User Approvals & Access"
        subtitle="Review pending public registrations, assign authorized RBAC roles, and scope facility access."
        actions={
          <button
            type="button"
            onClick={loadData}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-navy-900 px-3 py-2 text-xs font-medium text-slate-200 hover:border-electric-500/50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter user accounts by status">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={statusFilter === tab.key}
            onClick={() => setStatusFilter(tab.key)}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
              statusFilter === tab.key
                ? 'bg-electric-500 text-white'
                : 'border border-slate-800 bg-navy-900 text-slate-400 hover:text-slate-100'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {actionMessage && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-300"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{actionMessage}</span>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{actionError}</span>
        </div>
      )}

      {approvingUser && (
        <form
          onSubmit={handleConfirmApprove}
          className="rounded-xl border border-electric-500/40 bg-navy-900 p-5 space-y-4"
        >
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">
                Approve Account: {approvingUser.full_name || approvingUser.username}
              </h3>
              <p className="text-xs text-slate-400">
                {approvingUser.email} • {approvingUser.organization || 'No organization'}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setApprovingUser(null)}
              className="text-xs text-slate-400 hover:text-white"
            >
              Cancel
            </button>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label htmlFor="approve-role" className="block text-xs font-medium text-slate-300 mb-1.5">
                Assigned Role
              </label>
              <select
                id="approve-role"
                value={selectedRole}
                onChange={(e) => setSelectedRole(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-slate-100 focus:border-electric-500 focus:outline-none"
              >
                {ROLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="approve-notes" className="block text-xs font-medium text-slate-300 mb-1.5">
                Review Notes (Optional)
              </label>
              <input
                id="approve-notes"
                type="text"
                value={approvalNotes}
                onChange={(e) => setApprovalNotes(e.target.value)}
                placeholder="Verified hospital affiliation"
                className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
              />
            </div>
          </div>

          {selectedRole !== 'admin' && facilities.length > 0 && (
            <div>
              <p className="text-xs font-medium text-slate-300 mb-2">
                Permitted Facilities ({selectedFacilities.length} selected)
              </p>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 max-h-40 overflow-y-auto rounded-lg border border-slate-800 bg-navy-950 p-3">
                {facilities.map((fac) => (
                  <label
                    key={fac.id}
                    className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={selectedFacilities.includes(fac.id)}
                      onChange={() => toggleFacility(fac.id)}
                      className="rounded border-slate-600 bg-navy-900"
                    />
                    <span className="truncate">{fac.name || fac.code || fac.id}</span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setApprovingUser(null)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyUserId === approvingUser.id}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Confirm Approval
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-800 bg-navy-900 p-8 text-center text-xs text-slate-400">
          Loading user accounts...
        </div>
      ) : error ? (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-6 text-center">
          <p className="text-xs text-rose-300">{error}</p>
          <button
            type="button"
            onClick={loadData}
            className="mt-3 rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      ) : users.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-navy-900 p-8 text-center text-xs text-slate-400">
          No user accounts found for this filter.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-800 bg-navy-900">
          <table className="w-full text-left text-xs" aria-label="User accounts">
            <caption className="sr-only">Registered MedSupply user accounts and approval status</caption>
            <thead className="border-b border-slate-800 bg-navy-950/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Applicant</th>
                <th scope="col" className="px-4 py-3">Organization</th>
                <th scope="col" className="px-4 py-3">Role & Scope</th>
                <th scope="col" className="px-4 py-3">Registered</th>
                <th scope="col" className="px-4 py-3">Status</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {users.map((u) => {
                const isSelf = u.id === currentUser?.actor_id
                const badgeClass = STATUS_BADGE[u.status] || STATUS_BADGE.pending
                return (
                  <tr key={u.id} className="hover:bg-navy-800/40">
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-100">{u.full_name || u.username}</div>
                      <div className="text-[11px] text-slate-400">{u.email}</div>
                    </td>
                    <td className="px-4 py-3 text-slate-300">{u.organization || '—'}</td>
                    <td className="px-4 py-3">
                      <span className="rounded bg-navy-950 px-2 py-0.5 font-mono text-[11px] text-cyan-300">
                        {u.role}
                      </span>
                      {u.allowed_facility_ids?.length > 0 && (
                        <div className="mt-1 text-[11px] text-slate-400">
                          {u.allowed_facility_ids.length} facilities
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-slate-400">{formatDate(u.created_at)}</td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-medium uppercase ${badgeClass}`}>
                        {u.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      {isSelf ? (
                        <span className="text-[11px] text-slate-400">Current Admin</span>
                      ) : (
                        <div className="inline-flex items-center gap-1.5">
                          {(u.status === 'pending' || u.status === 'rejected' || u.status === 'disabled') && (
                            <button
                              type="button"
                              onClick={() => openApprovalPanel(u)}
                              disabled={busyUserId === u.id}
                              className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20"
                            >
                              <UserCheck className="h-3 w-3" />
                              Approve
                            </button>
                          )}
                          {u.status === 'pending' && (
                            <button
                              type="button"
                              onClick={() => handleReject(u)}
                              disabled={busyUserId === u.id}
                              className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
                            >
                              <UserX className="h-3 w-3" />
                              Reject
                            </button>
                          )}
                          {(u.status === 'approved' || u.status === 'active') && (
                            <button
                              type="button"
                              onClick={() => handleDisable(u)}
                              disabled={busyUserId === u.id}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-600 bg-navy-950 px-2.5 py-1 text-[11px] font-medium text-slate-300 hover:border-rose-500/40 hover:text-rose-300"
                            >
                              <Ban className="h-3 w-3" />
                              Disable
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
