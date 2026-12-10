import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Eye, RefreshCw, X } from 'lucide-react'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { redistributionApi } from '../api/redistributionApi'
import PageHeader from '../components/common/PageHeader'
import { useAuth } from '../context/AuthContext'

export default function RedistributionPage() {
  const { user } = useAuth()
  const requestSeqRef = useRef(0)

  const [summary, setSummary] = useState(null)
  const [proposals, setProposals] = useState([])
  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])

  const [statusFilter, setStatusFilter] = useState('all')
  const [sourceFilter, setSourceFilter] = useState('')
  const [targetFilter, setTargetFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [page, setPage] = useState(1)
  const pageSize = 20

  const [selectedProposal, setSelectedProposal] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [sumRes, listRes, facRes, medRes] = await Promise.all([
        redistributionApi.getSummary(),
        redistributionApi.listRecommendations({ page: 1, page_size: 200 }),
        facilitiesApi.list({ page: 1, page_size: 100 }),
        inventoryApi.listMedicines(),
      ])
      if (seq !== requestSeqRef.current) return

      const allowedIds = Array.isArray(user?.allowed_facility_ids) ? user.allowed_facility_ids : []
      const rawFacilities = facRes?.items || []
      const scopedFacilities =
        allowedIds.length > 0 ? rawFacilities.filter((f) => allowedIds.includes(f.id)) : rawFacilities

      setSummary(sumRes || null)
      setProposals(listRes?.items || [])
      setFacilities(scopedFacilities)
      setMedicines(medRes?.items || [])
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Failed to load redistribution proposals.')
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false)
      }
    }
  }, [user?.allowed_facility_ids])

  useEffect(() => {
    loadData()
  }, [loadData])

  const filteredProposals = useMemo(() => {
    return proposals.filter((p) => {
      if (statusFilter !== 'all' && p.status !== statusFilter) return false
      if (sourceFilter && p.source_facility_id !== sourceFilter) return false
      if (targetFilter && p.target_facility_id !== targetFilter) return false
      if (medicineFilter && p.medicine_id !== medicineFilter) return false
      return true
    })
  }, [proposals, statusFilter, sourceFilter, targetFilter, medicineFilter])

  const totalPages = Math.max(1, Math.ceil(filteredProposals.length / pageSize))
  const currentPage = Math.min(page, totalPages)
  const paginatedProposals = filteredProposals.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize
  )

  const handleResetFilters = () => {
    setStatusFilter('all')
    setSourceFilter('')
    setTargetFilter('')
    setMedicineFilter('')
    setPage(1)
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Smart Resource Redistribution"
        subtitle="Read-only OR-Tools optimized transfer proposals with safety-stock protection and human approval gate."
        actions={
          <button
            type="button"
            onClick={loadData}
            disabled={loading}
            aria-label="Refresh redistribution proposals"
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-navy-800 px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/50 hover:text-white disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200"
      >
        <span className="font-semibold">SIMULATED DEMO DATA — Read-only proposal viewer.</span>
        <span className="text-amber-200">
          Recommendations require authorized human review and approval before execution.
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={loadData}
            className="rounded-lg border border-rose-400/40 bg-rose-500/20 px-3 py-1 font-medium text-rose-100 hover:bg-rose-500/30"
          >
            Retry
          </button>
        </div>
      )}

      {/* Summary KPIs matching Dashboard */}
      <section aria-label="Redistribution Summary" className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-4">
          <p className="text-[11px] uppercase text-slate-400">Total Proposals</p>
          <p className="mt-1 font-mono text-xl font-semibold text-white">
            {loading ? '…' : summary?.total_recommendations ?? proposals.length}
          </p>
        </div>
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
          <p className="text-[11px] uppercase text-amber-300">Pending</p>
          <p className="mt-1 font-mono text-xl font-semibold text-amber-300">
            {loading ? '…' : summary?.pending_count ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-cyan-500/30 bg-cyan-500/10 p-4">
          <p className="text-[11px] uppercase text-cyan-300">Proposed Units</p>
          <p className="mt-1 font-mono text-xl font-semibold text-cyan-300">
            {loading ? '…' : summary?.total_pending_units ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4">
          <p className="text-[11px] uppercase text-emerald-300">Approved</p>
          <p className="mt-1 font-mono text-xl font-semibold text-emerald-400">
            {loading ? '…' : summary?.approved_count ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-4">
          <p className="text-[11px] uppercase text-slate-400">Executed</p>
          <p className="mt-1 font-mono text-xl font-semibold text-slate-200">
            {loading ? '…' : summary?.completed_count ?? 0}
          </p>
        </div>
      </section>

      {/* Filters */}
      <section
        aria-label="Redistribution Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-5"
      >
        <div>
          <label htmlFor="red-filter-status" className="block text-[11px] font-medium uppercase text-slate-400">
            Status
          </label>
          <select
            id="red-filter-status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value)
              setPage(1)
            }}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All Statuses</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="in_transit">In Transit</option>
            <option value="completed">Completed</option>
            <option value="rejected">Rejected</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>

        <div>
          <label htmlFor="red-filter-source" className="block text-[11px] font-medium uppercase text-slate-400">
            Source Facility
          </label>
          <select
            id="red-filter-source"
            value={sourceFilter}
            onChange={(e) => {
              setSourceFilter(e.target.value)
              setPage(1)
            }}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Source Facilities</option>
            {facilities.map((f) => (
              <option key={f.id} value={f.id}>
                {f.code} — {f.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="red-filter-target" className="block text-[11px] font-medium uppercase text-slate-400">
            Destination Facility
          </label>
          <select
            id="red-filter-target"
            value={targetFilter}
            onChange={(e) => {
              setTargetFilter(e.target.value)
              setPage(1)
            }}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Destination Facilities</option>
            {facilities.map((f) => (
              <option key={f.id} value={f.id}>
                {f.code} — {f.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="red-filter-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="red-filter-medicine"
            value={medicineFilter}
            onChange={(e) => {
              setMedicineFilter(e.target.value)
              setPage(1)
            }}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Medicines</option>
            {medicines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.sku} — {m.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-end">
          <button
            type="button"
            onClick={handleResetFilters}
            className="w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:border-slate-500 hover:text-white"
          >
            Reset Filters
          </button>
        </div>
      </section>

      {/* Proposals Table */}
      <section
        aria-label="Persisted Redistribution Proposals"
        className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white">
            Persisted Transfer Proposals ({filteredProposals.length})
          </h2>
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
            SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-2" aria-label="Loading redistribution proposals">
            {[1, 2, 3].map((n) => (
              <div key={n} className="h-10 animate-pulse rounded bg-slate-800/70" />
            ))}
          </div>
        ) : paginatedProposals.length === 0 ? (
          <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
            No redistribution proposals match the selected filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-3">Proposal Code</th>
                  <th scope="col" className="py-2 pr-3">Run ID</th>
                  <th scope="col" className="py-2 pr-3">Source</th>
                  <th scope="col" className="py-2 pr-3">Destination</th>
                  <th scope="col" className="py-2 pr-3">Medicine</th>
                  <th scope="col" className="py-2 pr-3 text-right">Qty</th>
                  <th scope="col" className="py-2 pr-3">Status</th>
                  <th scope="col" className="py-2 pr-3">Expires</th>
                  <th scope="col" className="py-2 pr-3">Created</th>
                  <th scope="col" className="py-2">Inspect</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {paginatedProposals.map((p) => (
                  <tr key={p.id || p.proposal_code} className="hover:bg-navy-900/40">
                    <td className="py-2 pr-3 font-mono text-[11px] text-cyan-300">{p.proposal_code}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-slate-400">{p.run_id}</td>
                    <td className="py-2 pr-3 text-slate-200">{p.source_facility_name || p.source_facility_code}</td>
                    <td className="py-2 pr-3 text-slate-200">{p.target_facility_name || p.target_facility_code}</td>
                    <td className="py-2 pr-3 text-slate-300">{p.medicine_name}</td>
                    <td className="py-2 pr-3 text-right font-mono font-semibold text-white">{p.quantity}</td>
                    <td className="py-2 pr-3">
                      <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 uppercase text-[10px] font-medium text-amber-300">
                        {p.status}
                      </span>
                    </td>
                    <td className="py-2 pr-3 font-mono text-slate-400">
                      {p.expires_at ? String(p.expires_at).slice(0, 10) : '—'}
                    </td>
                    <td className="py-2 pr-3 font-mono text-slate-400">
                      {p.created_at ? String(p.created_at).slice(0, 10) : '—'}
                    </td>
                    <td className="py-2">
                      <button
                        type="button"
                        onClick={() => setSelectedProposal(p)}
                        aria-label={`Inspect proposal ${p.proposal_code}`}
                        className="inline-flex items-center gap-1 rounded border border-slate-700 bg-navy-900 px-2 py-1 text-[11px] text-slate-200 hover:border-cyan-500/50 hover:text-cyan-300"
                      >
                        <Eye className="h-3 w-3" />
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {totalPages > 1 && (
          <div className="mt-4 flex items-center justify-between text-xs text-slate-400">
            <span>
              Page {currentPage} of {totalPages}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={currentPage <= 1}
                onClick={() => setPage((prev) => Math.max(1, prev - 1))}
                className="rounded border border-slate-700 px-2.5 py-1 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={currentPage >= totalPages}
                onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))}
                className="rounded border border-slate-700 px-2.5 py-1 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Read-Only Proposal Detail Panel */}
      {selectedProposal && (
        <section
          role="dialog"
          aria-label="Proposal Details"
          className="rounded-xl border border-cyan-500/40 bg-navy-900/95 p-5 text-xs shadow-lg"
        >
          <div className="mb-3 flex items-start justify-between gap-2">
            <div>
              <h3 className="font-mono text-sm font-semibold text-cyan-300">
                {selectedProposal.proposal_code}
              </h3>
              <p className="text-slate-400">
                Run ID: <span className="font-mono text-slate-200">{selectedProposal.run_id}</span> •{' '}
                <span className="text-emerald-300">{selectedProposal.data_label || 'SIMULATED'}</span>
              </p>
            </div>
            <button
              type="button"
              onClick={() => setSelectedProposal(null)}
              aria-label="Close proposal details"
              className="rounded p-1 text-slate-400 hover:bg-navy-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <p className="mb-3 text-slate-200">{selectedProposal.rationale}</p>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
              <p className="text-slate-400">Route</p>
              <p className="mt-1 text-slate-200">
                {selectedProposal.source_facility_name} → {selectedProposal.target_facility_name}
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
              <p className="text-slate-400">Medicine &amp; Quantity</p>
              <p className="mt-1 font-mono text-white">
                {selectedProposal.medicine_name} ({selectedProposal.quantity} units)
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
              <p className="text-slate-400">Source Snapshot</p>
              <p className="mt-1 font-mono text-slate-200">
                On Hand: {selectedProposal.source_inventory_snapshot?.quantity_on_hand ?? '—'} • Safety:{' '}
                {selectedProposal.source_inventory_snapshot?.safety_stock ?? '—'}
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
              <p className="text-slate-400">Constraints &amp; Expiry</p>
              <p className="mt-1 text-slate-200">
                {selectedProposal.constraint_validation_status} • Expires{' '}
                {selectedProposal.expires_at ? String(selectedProposal.expires_at).slice(0, 10) : '—'}
              </p>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
