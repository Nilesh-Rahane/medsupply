import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertOctagon, Clock, Eye, PackageX, RefreshCw, ShieldAlert, X } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { expiryApi } from '../api/expiryApi'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'

const PAGE_SIZE = 15

const EXPIRY_BADGE_STYLES = {
  expired: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
  critical: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  warning: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  upcoming: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  healthy: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
}

function ExpiryBadge({ status = 'healthy' }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
        EXPIRY_BADGE_STYLES[status] || EXPIRY_BADGE_STYLES.healthy
      }`}
    >
      {status}
    </span>
  )
}

export default function ExpiryIntelligencePage() {
  const requestSeqRef = useRef(0)

  const [activeTab, setActiveTab] = useState('all')
  const [overview, setOverview] = useState(null)
  const [batches, setBatches] = useState([])
  const [criticalBatches, setCriticalBatches] = useState([])
  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])

  const [search, setSearch] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [windowFilter, setWindowFilter] = useState('all')
  const [riskFilter, setRiskFilter] = useState('all')
  const [page, setPage] = useState(1)

  const [selectedBatch, setSelectedBatch] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [ovRes, batchRes, critRes, facRes, medRes] = await Promise.all([
        expiryApi.getOverview(),
        expiryApi.getBatches({ page: 1, page_size: 200 }),
        expiryApi.getCritical({ page: 1, page_size: 200 }),
        facilitiesApi.list({ page: 1, page_size: 100 }),
        inventoryApi.listMedicines({ page: 1, page_size: 100 }),
      ])
      if (seq !== requestSeqRef.current) return
      setOverview(ovRes)
      setBatches(batchRes?.items || [])
      setCriticalBatches(critRes?.items || [])
      setFacilities(facRes?.items || [])
      setMedicines(medRes?.items || [])
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load expiry intelligence data.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    setPage(1)
  }, [activeTab, search, facilityFilter, medicineFilter, windowFilter, riskFilter])

  useEffect(() => {
    if (!selectedBatch) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setSelectedBatch(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedBatch])

  const sourceBatches = activeTab === 'critical' ? criticalBatches : batches

  const filteredBatches = useMemo(() => {
    const q = search.trim().toLowerCase()
    const winDays = windowFilter !== 'all' ? Number(windowFilter) : null
    return sourceBatches.filter((b) => {
      if (facilityFilter && b.facility_id !== facilityFilter) return false
      if (medicineFilter && b.medicine_id !== medicineFilter) return false
      if (riskFilter !== 'all' && b.expiry_status !== riskFilter) return false
      if (winDays !== null && (b.days_until_expiry < 0 || b.days_until_expiry > winDays)) {
        return false
      }
      if (q) {
        const hay = `${b.batch_number || ''} ${b.medicine_name || ''} ${b.medicine_sku || ''} ${b.facility_name || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [sourceBatches, search, facilityFilter, medicineFilter, windowFilter, riskFilter])

  const totalPages = Math.max(1, Math.ceil(filteredBatches.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedBatches = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE
    return filteredBatches.slice(start, start + PAGE_SIZE)
  }, [filteredBatches, safePage])

  const distributionChartData = useMemo(() => {
    if (!overview) return []
    return [
      { window: '7d', units: overview.expiring_within_7_days?.available_units ?? 0, batches: overview.expiring_within_7_days?.batch_count ?? 0 },
      { window: '15d', units: overview.expiring_within_15_days?.available_units ?? 0, batches: overview.expiring_within_15_days?.batch_count ?? 0 },
      { window: '30d', units: overview.expiring_within_30_days?.available_units ?? 0, batches: overview.expiring_within_30_days?.batch_count ?? 0 },
      { window: '60d', units: overview.expiring_within_60_days?.available_units ?? 0, batches: overview.expiring_within_60_days?.batch_count ?? 0 },
      { window: '90d', units: overview.expiring_within_90_days?.available_units ?? 0, batches: overview.expiring_within_90_days?.batch_count ?? 0 },
    ]
  }, [overview])

  const hasFilters = Boolean(
    search || facilityFilter || medicineFilter || windowFilter !== 'all' || riskFilter !== 'all'
  )

  const resetFilters = () => {
    setSearch('')
    setFacilityFilter('')
    setMedicineFilter('')
    setWindowFilter('all')
    setRiskFilter('all')
    setPage(1)
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Medicine Expiry Intelligence"
        subtitle="First-Expiry-First-Out (FEFO) batch shelf-life monitoring, wastage exposure, and critical expiry alerts."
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
          SIMULATED DEMO DATA — Read-only FEFO expiry intelligence.
        </span>
        <span className="text-slate-300">
          {overview?.fefo_note ||
            'Batches are prioritized First-Expiry-First-Out (FEFO). Expired and reserved stock are excluded from transferable quantities.'}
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

      <section aria-label="Expiry KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="Total Tracked Batches"
          value={overview?.total_batches_analyzed ?? 0}
          hint={`${Number(overview?.total_available_units || 0).toLocaleString()} available units`}
          accent="blue"
          icon={Clock}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Expired Batches"
          value={overview?.expired_batches_count ?? 0}
          hint={`${Number(overview?.expired_units || 0).toLocaleString()} expired units`}
          accent={(overview?.expired_batches_count || 0) > 0 ? 'red' : 'green'}
          icon={PackageX}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Expiring <= 7 / 15 Days"
          value={`${overview?.expiring_within_7_days?.batch_count ?? 0} / ${overview?.expiring_within_15_days?.batch_count ?? 0}`}
          hint={`${overview?.expiring_within_7_days?.available_units ?? 0}u in 7d • ${overview?.expiring_within_15_days?.available_units ?? 0}u in 15d`}
          accent="amber"
          icon={AlertOctagon}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Units at Risk (<= 30d)"
          value={Number(overview?.expiring_within_30_days?.available_units || 0).toLocaleString()}
          hint={`${overview?.expiring_within_30_days?.batch_count ?? 0} batches • 60d: ${overview?.expiring_within_60_days?.batch_count ?? 0} • 90d: ${overview?.expiring_within_90_days?.batch_count ?? 0}`}
          accent="cyan"
          icon={ShieldAlert}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
      </section>

      <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-white">
            Cumulative Units Expiring by Window (7–90 Days)
          </h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED
          </span>
        </div>
        {loading ? (
          <div className="h-48 animate-pulse rounded-lg bg-slate-800/70" />
        ) : (
          <div className="h-48 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={distributionChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="window" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={12} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    fontSize: '12px',
                  }}
                />
                <Bar dataKey="units" name="Available Units" fill="#f59e0b" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-800 bg-navy-800/80 p-1" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'all'}
            onClick={() => setActiveTab('all')}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors ${
              activeTab === 'all'
                ? 'bg-electric-500/20 text-cyan-300 border border-electric-500/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            All FEFO Batches ({batches.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'critical'}
            onClick={() => setActiveTab('critical')}
            className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors ${
              activeTab === 'critical'
                ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Critical &amp; Expired ({criticalBatches.length})
          </button>
        </div>
      </div>

      <section
        aria-label="Expiry Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-6"
      >
        <div>
          <label htmlFor="exp-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search
          </label>
          <input
            id="exp-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Batch ID, medicine, facility..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="exp-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="exp-facility"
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
          <label htmlFor="exp-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="exp-medicine"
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
          <label htmlFor="exp-window" className="block text-[11px] font-medium uppercase text-slate-400">
            Expiry Window
          </label>
          <select
            id="exp-window"
            value={windowFilter}
            onChange={(e) => setWindowFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All windows</option>
            <option value="7">Within 7 days</option>
            <option value="15">Within 15 days</option>
            <option value="30">Within 30 days</option>
            <option value="60">Within 60 days</option>
            <option value="90">Within 90 days</option>
          </select>
        </div>

        <div>
          <label htmlFor="exp-risk" className="block text-[11px] font-medium uppercase text-slate-400">
            Expiry Risk
          </label>
          <select
            id="exp-risk"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All statuses</option>
            <option value="expired">Expired</option>
            <option value="critical">Critical</option>
            <option value="warning">Warning</option>
            <option value="upcoming">Upcoming</option>
            <option value="healthy">Healthy</option>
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
          <h3 className="text-sm font-semibold text-white">
            Expiry Risk Explorer ({filteredBatches.length})
          </h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            FEFO ORDERED • SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-3" aria-label="Loading expiry batches">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="h-11 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : pagedBatches.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-8 text-center">
            <p className="text-sm text-slate-400">
              {sourceBatches.length === 0
                ? 'No expiry batches found.'
                : 'No batches match your selected filters.'}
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
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th scope="col" className="py-2.5 pr-4">Batch ID</th>
                  <th scope="col" className="py-2.5 pr-4">Medicine</th>
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Quantity</th>
                  <th scope="col" className="py-2.5 pr-4">Expiry Date</th>
                  <th scope="col" className="py-2.5 pr-4">Days to Expiry</th>
                  <th scope="col" className="py-2.5 pr-4">Expiry Risk</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedBatches.map((b) => (
                  <tr key={b.batch_id} className="hover:bg-navy-900/50">
                    <td className="py-3 pr-4 font-mono text-cyan-300">{b.batch_number}</td>
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{b.medicine_name}</div>
                      <div className="font-mono text-[11px] text-slate-400">{b.medicine_sku}</div>
                    </td>
                    <td className="py-3 pr-4 text-slate-300">{b.facility_name}</td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {b.available_quantity} / {b.quantity_on_hand}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300">{b.expiry_date}</td>
                    <td className="py-3 pr-4 font-mono text-slate-200">{b.days_until_expiry}d</td>
                    <td className="py-3 pr-4">
                      <ExpiryBadge status={b.expiry_status} />
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedBatch(b)}
                        aria-label={`Inspect batch ${b.batch_number}`}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-medium text-cyan-300 hover:border-cyan-500/50 hover:text-white"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {filteredBatches.length > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({filteredBatches.length} batches)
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

      {selectedBatch && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/65"
          role="dialog"
          aria-modal="true"
          aria-label={`Batch details for ${selectedBatch.batch_number}`}
        >
          <div className="flex h-full w-full max-w-lg flex-col border-l border-slate-800 bg-navy-900 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                  SIMULATED • READ-ONLY
                </span>
                <h3 className="mt-1 font-mono text-base font-semibold text-white">
                  {selectedBatch.batch_number}
                </h3>
                <p className="text-xs text-slate-400">
                  {selectedBatch.medicine_name} ({selectedBatch.medicine_sku}) •{' '}
                  {selectedBatch.facility_name}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedBatch(null)}
                aria-label="Close batch drawer"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-6 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Available / On Hand</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-cyan-300">
                    {selectedBatch.available_quantity} / {selectedBatch.quantity_on_hand}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Expiry Date</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-white">
                    {selectedBatch.expiry_date} ({selectedBatch.days_until_expiry}d)
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Expiry Status</p>
                  <div className="mt-1">
                    <ExpiryBadge status={selectedBatch.expiry_status} />
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                  <p className="text-slate-400">Transferable / At-Risk Value</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                    {selectedBatch.is_transferable ? 'Yes' : 'No'} • $
                    {Number(selectedBatch.at_risk_value || 0).toFixed(2)}
                  </p>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-4">
                <p className="text-[11px] uppercase text-slate-400">
                  Recommended FEFO Mitigation (Advisory)
                </p>
                <p className="mt-1 text-slate-200">{selectedBatch.recommended_action}</p>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
