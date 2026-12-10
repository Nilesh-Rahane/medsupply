import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Boxes, DollarSign, Eye, RefreshCw, ShoppingCart, X } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { procurementApi } from '../api/procurementApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'

const PAGE_SIZE = 15

const URGENCY_STYLES = {
  IMMEDIATE: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
  URGENT: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  PLANNED: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
}

const STATUS_STYLES = {
  recommended: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  pending: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  approved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  ordered: 'bg-electric-500/15 text-electric-400 border-electric-500/30',
  received: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  cancelled: 'bg-slate-700/60 text-slate-300 border-slate-600',
}

export default function ProcurementPage() {
  const requestSeqRef = useRef(0)

  const [activeTab, setActiveTab] = useState('recommendations')
  const [summary, setSummary] = useState(null)
  const [records, setRecords] = useState([])
  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])

  const [search, setSearch] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [urgencyFilter, setUrgencyFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [page, setPage] = useState(1)

  const [selectedItem, setSelectedItem] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [sumRes, listRes, facRes, medRes] = await Promise.all([
        procurementApi.getSummary(),
        procurementApi.listRecommendations({ page: 1, page_size: 200 }),
        facilitiesApi.list({ page: 1, page_size: 100 }),
        inventoryApi.listMedicines({ page: 1, page_size: 100 }),
      ])
      if (seq !== requestSeqRef.current) return
      setSummary(sumRes)
      setRecords(listRes?.items || [])
      setFacilities(facRes?.items || [])
      setMedicines(medRes?.items || [])
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load procurement planning data.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    setPage(1)
  }, [activeTab, search, facilityFilter, medicineFilter, urgencyFilter, statusFilter])

  useEffect(() => {
    if (!selectedItem) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setSelectedItem(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedItem])

  const recommendationsList = useMemo(
    () => records.filter((r) => r.status === 'recommended' || r.status === 'pending'),
    [records]
  )
  const ordersList = useMemo(
    () => records.filter((r) => r.status !== 'recommended' && r.status !== 'pending'),
    [records]
  )

  const sourceList = activeTab === 'recommendations' ? recommendationsList : ordersList

  const filteredList = useMemo(() => {
    const q = search.trim().toLowerCase()
    return sourceList.filter((item) => {
      if (facilityFilter && item.facility_id !== facilityFilter) return false
      if (medicineFilter && item.medicine_id !== medicineFilter) return false
      if (urgencyFilter !== 'all' && item.urgency !== urgencyFilter) return false
      if (statusFilter !== 'all' && item.status !== statusFilter) return false
      if (q) {
        const hay = `${item.po_number || ''} ${item.medicine_name || ''} ${item.medicine_sku || ''} ${item.facility_name || ''} ${item.facility_code || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [sourceList, search, facilityFilter, medicineFilter, urgencyFilter, statusFilter])

  const totalPages = Math.max(1, Math.ceil(filteredList.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedList = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE
    return filteredList.slice(start, start + PAGE_SIZE)
  }, [filteredList, safePage])

  const urgencyChartData = useMemo(() => {
    if (!summary) return []
    return [
      { priority: 'IMMEDIATE', count: summary.immediate_count || 0 },
      { priority: 'URGENT', count: summary.urgent_count || 0 },
      { priority: 'PLANNED', count: summary.planned_count || 0 },
    ]
  }, [summary])

  const hasFilters = Boolean(
    search || facilityFilter || medicineFilter || urgencyFilter !== 'all' || statusFilter !== 'all'
  )

  const resetFilters = () => {
    setSearch('')
    setFacilityFilter('')
    setMedicineFilter('')
    setUrgencyFilter('all')
    setStatusFilter('all')
    setPage(1)
  }

  const handleTabChange = (tab) => {
    setActiveTab(tab)
    setStatusFilter('all')
    setPage(1)
  }

  const totalOrdersCount =
    (summary?.ordered_or_approved_count || 0) + (summary?.received_count || 0) || ordersList.length
  const highPriorityCount = (summary?.immediate_count || 0) + (summary?.urgent_count || 0)

  return (
    <div className="space-y-6">
      <PageHeader
        title="Intelligent Procurement Planning"
        subtitle="Read-only procurement recommendations and active purchase orders factoring lead times and incoming supply."
        actions={
          <button
            type="button"
            onClick={loadData}
            disabled={loading}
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
        <span className="font-semibold">
          SIMULATED DEMO DATA — Read-only procurement planning &amp; order visibility.
        </span>
        <span className="text-amber-200">
          Human authorization is required outside this viewer before placing or approving purchase orders.
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={loadData}
            className="rounded-lg border border-rose-400/50 px-3 py-1 text-xs font-semibold hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      <section aria-label="Procurement KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="Total Procurement Orders"
          value={summary ? totalOrdersCount : 'Unavailable'}
          hint={`${summary?.ordered_or_approved_count ?? 0} active • ${summary?.received_count ?? 0} received`}
          accent="blue"
          icon={ShoppingCart}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Recommended Procurement Units"
          value={
            summary?.total_recommended_units !== undefined
              ? Number(summary.total_recommended_units).toLocaleString()
              : 'Unavailable'
          }
          hint={`${summary?.recommended_status_count ?? 0} open recommendations`}
          accent="cyan"
          icon={Boxes}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Estimated Procurement Cost"
          value={
            summary?.total_estimated_cost !== undefined
              ? `$${Number(summary.total_estimated_cost).toLocaleString(undefined, {
                  minimumFractionDigits: 2,
                  maximumFractionDigits: 2,
                })}`
              : 'Unavailable'
          }
          hint="Recommended open deficit cost"
          accent="green"
          icon={DollarSign}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="High/Critical Priority"
          value={summary ? highPriorityCount : 'Unavailable'}
          hint={`${summary?.immediate_count ?? 0} IMMEDIATE • ${summary?.urgent_count ?? 0} URGENT`}
          accent={highPriorityCount > 0 ? 'red' : 'green'}
          icon={AlertTriangle}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
      </section>

      {summary && (
        <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Priority Breakdown Across Procurement Records
            </h3>
            <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              SIMULATED
            </span>
          </div>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={urgencyChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="priority" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    fontSize: '12px',
                  }}
                />
                <Bar dataKey="count" fill="#38bdf8" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-800 bg-navy-800/80 p-1" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'recommendations'}
            onClick={() => handleTabChange('recommendations')}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors ${
              activeTab === 'recommendations'
                ? 'bg-electric-500/20 text-cyan-300 border border-electric-500/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Recommendations ({recommendationsList.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'orders'}
            onClick={() => handleTabChange('orders')}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors ${
              activeTab === 'orders'
                ? 'bg-electric-500/20 text-cyan-300 border border-electric-500/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Procurement Orders ({ordersList.length})
          </button>
        </div>
      </div>

      <section
        aria-label="Procurement Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-6"
      >
        <div>
          <label htmlFor="proc-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search
          </label>
          <input
            id="proc-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="PO #, medicine, facility..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="proc-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="proc-facility"
            value={facilityFilter}
            onChange={(e) => setFacilityFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All facilities</option>
            {facilities.map((fac) => (
              <option key={fac.id} value={fac.id}>
                {fac.code} — {fac.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="proc-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="proc-medicine"
            value={medicineFilter}
            onChange={(e) => setMedicineFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All medicines</option>
            {medicines.map((med) => (
              <option key={med.id} value={med.id}>
                {med.sku} — {med.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="proc-priority" className="block text-[11px] font-medium uppercase text-slate-400">
            Priority
          </label>
          <select
            id="proc-priority"
            value={urgencyFilter}
            onChange={(e) => setUrgencyFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All priorities</option>
            <option value="IMMEDIATE">IMMEDIATE</option>
            <option value="URGENT">URGENT</option>
            <option value="PLANNED">PLANNED</option>
          </select>
        </div>

        <div>
          <label htmlFor="proc-status" className="block text-[11px] font-medium uppercase text-slate-400">
            Status
          </label>
          <select
            id="proc-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All statuses</option>
            {activeTab === 'recommendations' ? (
              <>
                <option value="recommended">Recommended</option>
                <option value="pending">Pending</option>
              </>
            ) : (
              <>
                <option value="ordered">Ordered</option>
                <option value="approved">Approved</option>
                <option value="received">Received</option>
                <option value="rejected">Rejected</option>
                <option value="cancelled">Cancelled</option>
              </>
            )}
          </select>
        </div>

        <div className="flex items-end">
          <button
            type="button"
            onClick={resetFilters}
            disabled={!hasFilters}
            className="w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:border-cyan-500/40 hover:text-white disabled:opacity-40"
          >
            Reset Filters
          </button>
        </div>
      </section>

      <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white">
              {activeTab === 'recommendations'
                ? `Procurement Recommendations (${filteredList.length})`
                : `Existing / Seeded Procurement Orders (${filteredList.length})`}
            </h3>
            {activeTab === 'orders' && (
              <p className="mt-0.5 text-[11px] text-slate-400">
                Displays persisted active, received, or closed purchase orders (distinct from new recommendations).
              </p>
            )}
          </div>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-3" aria-label="Loading procurement records">
            {Array.from({ length: 5 }).map((_, idx) => (
              <div key={idx} className="h-11 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : pagedList.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-8 text-center">
            <p className="text-sm text-slate-400">
              {sourceList.length === 0
                ? activeTab === 'recommendations'
                  ? 'No open procurement recommendations found.'
                  : 'No existing procurement orders found.'
                : 'No records match your selected filters.'}
            </p>
            {hasFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="mt-3 rounded-lg border border-cyan-500/40 px-3 py-1.5 text-xs font-medium text-cyan-300 hover:bg-cyan-500/10"
              >
                Clear Filters
              </button>
            )}
          </div>
        ) : activeTab === 'recommendations' ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th scope="col" className="py-2.5 pr-4">Medicine</th>
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Available / Safety</th>
                  <th scope="col" className="py-2.5 pr-4">Lead-Time Demand</th>
                  <th scope="col" className="py-2.5 pr-4">Recommended Qty</th>
                  <th scope="col" className="py-2.5 pr-4">Est. Cost</th>
                  <th scope="col" className="py-2.5 pr-4">Priority</th>
                  <th scope="col" className="py-2.5 pr-4">Status</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedList.map((rec) => {
                  const avail = rec.calculation_breakdown?.available_stock
                  const safety = rec.calculation_breakdown?.safety_stock
                  return (
                    <tr key={rec.id} className="hover:bg-navy-900/50">
                      <td className="py-3 pr-4">
                        <div className="font-medium text-slate-100">{rec.medicine_name}</div>
                        <div className="font-mono text-[11px] text-cyan-400">{rec.medicine_sku}</div>
                      </td>
                      <td className="py-3 pr-4">
                        <div className="text-slate-200">{rec.facility_name}</div>
                        <div className="font-mono text-[11px] text-slate-400">{rec.facility_code}</div>
                      </td>
                      <td className="py-3 pr-4 font-mono text-slate-300">
                        {avail !== undefined ? avail : '—'} / {safety !== undefined ? safety : '—'}
                      </td>
                      <td className="py-3 pr-4 font-mono text-slate-300">
                        {rec.demand_during_lead_time ?? '—'}
                      </td>
                      <td className="py-3 pr-4 font-mono text-cyan-300">
                        {rec.recommended_qty} {rec.unit}
                      </td>
                      <td className="py-3 pr-4 font-mono text-slate-200">
                        ${Number(rec.total_cost || 0).toFixed(2)}
                      </td>
                      <td className="py-3 pr-4">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                            URGENCY_STYLES[rec.urgency] || URGENCY_STYLES.PLANNED
                          }`}
                        >
                          {rec.urgency}
                        </span>
                      </td>
                      <td className="py-3 pr-4">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] capitalize ${
                            STATUS_STYLES[rec.status] || STATUS_STYLES.recommended
                          }`}
                        >
                          {rec.status}
                        </span>
                      </td>
                      <td className="py-3 text-right">
                        <button
                          type="button"
                          onClick={() => setSelectedItem(rec)}
                          aria-label={`Inspect procurement ${rec.po_number}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-medium text-cyan-300 hover:border-cyan-500/50 hover:text-white"
                        >
                          <Eye className="h-3.5 w-3.5" />
                          Details
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th scope="col" className="py-2.5 pr-4">Order ID</th>
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Medicine</th>
                  <th scope="col" className="py-2.5 pr-4">Quantity</th>
                  <th scope="col" className="py-2.5 pr-4">Recorded Cost</th>
                  <th scope="col" className="py-2.5 pr-4">Order Status</th>
                  <th scope="col" className="py-2.5 pr-4">Created Date</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedList.map((ord) => (
                  <tr key={ord.id} className="hover:bg-navy-900/50">
                    <td className="py-3 pr-4">
                      <div className="font-mono text-cyan-300">{ord.po_number}</div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {ord.run_id === 'seed' ? 'SEEDED DEMO ORDER' : ord.run_id}
                      </div>
                    </td>
                    <td className="py-3 pr-4 text-slate-200">{ord.facility_name}</td>
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{ord.medicine_name}</div>
                      <div className="font-mono text-[11px] text-slate-400">{ord.medicine_sku}</div>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {ord.ordered_qty ?? ord.approved_qty ?? ord.recommended_qty} {ord.unit}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      ${Number(ord.total_cost || 0).toFixed(2)}
                    </td>
                    <td className="py-3 pr-4">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] capitalize ${
                          STATUS_STYLES[ord.status] || STATUS_STYLES.ordered
                        }`}
                      >
                        {ord.status}
                      </span>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300">
                      {String(ord.created_at || '').slice(0, 10) || '—'}
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedItem(ord)}
                        aria-label={`Inspect procurement ${ord.po_number}`}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-medium text-cyan-300 hover:border-cyan-500/50 hover:text-white"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {filteredList.length > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({filteredList.length} records)
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={safePage <= 1}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-slate-200 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={safePage >= totalPages}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-slate-200 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </section>

      {selectedItem && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/65"
          role="dialog"
          aria-modal="true"
          aria-label={`Procurement details for ${selectedItem.po_number}`}
        >
          <div className="flex h-full w-full max-w-lg flex-col border-l border-slate-800 bg-navy-900 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-cyan-400">{selectedItem.po_number}</span>
                  <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                    {selectedItem.data_label || 'SIMULATED'} • READ-ONLY
                  </span>
                </div>
                <h3 className="mt-1 text-base font-semibold text-white">
                  {selectedItem.medicine_name} — {selectedItem.facility_name}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedItem(null)}
                aria-label="Close procurement drawer"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-6 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Available / Safety Stock</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-white">
                    {selectedItem.calculation_breakdown?.available_stock ?? 'Unavailable'} /{' '}
                    {selectedItem.calculation_breakdown?.safety_stock ?? 'Unavailable'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Forecast Lead-Time Demand</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                    {selectedItem.demand_during_lead_time ?? 'Unavailable'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Recommended Quantity</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-cyan-300">
                    {selectedItem.recommended_qty} {selectedItem.unit}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Estimated Cost</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-emerald-300">
                    ${Number(selectedItem.total_cost || 0).toFixed(2)}
                  </p>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-4">
                <p className="text-[11px] uppercase text-slate-400">
                  Priority ({selectedItem.urgency}) &amp; Backend Explanation
                </p>
                <p className="mt-1 text-slate-200">
                  {selectedItem.explanation || 'No backend explanation recorded.'}
                </p>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
