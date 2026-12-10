import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  Boxes,
  Building2,
  Clock,
  Eye,
  PackageCheck,
  Pill,
  RefreshCw,
  ShieldCheck,
  X,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { reportsApi } from '../api/reportsApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'
import RiskBadge from '../components/common/RiskBadge'

const PAGE_SIZE = 15

export default function ReportsPage() {
  const requestSeqRef = useRef(0)
  const drawerSeqRef = useRef(0)

  const [horizonDays, setHorizonDays] = useState(14)
  const [facilityFilter, setFacilityFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)

  const [data, setData] = useState(null)
  const [selectedFacilityDetail, setSelectedFacilityDetail] = useState(null)
  const [drawerLoading, setDrawerLoading] = useState(false)
  const [drawerError, setDrawerError] = useState('')

  const [selectedTransferId, setSelectedTransferId] = useState('')
  const [auditLogs, setAuditLogs] = useState(null)
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditError, setAuditError] = useState('')

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadReports = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const res = await reportsApi.loadAll({ horizonDays, facilityId: facilityFilter })
      if (seq !== requestSeqRef.current) return
      setData(res)
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load reports and analytics.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [horizonDays, facilityFilter])

  useEffect(() => {
    loadReports()
  }, [loadReports])

  useEffect(() => {
    setPage(1)
  }, [facilityFilter, medicineFilter, search])

  const openFacilityDrawer = useCallback(async (facilityId, facilityName) => {
    const seq = ++drawerSeqRef.current
    setSelectedFacilityDetail({ facility_id: facilityId, facility_name: facilityName })
    setDrawerError('')
    setDrawerLoading(true)
    try {
      const detail = await reportsApi.getFacilityDetail(facilityId)
      if (seq !== drawerSeqRef.current) return
      setSelectedFacilityDetail({ ...detail, facility_id: facilityId, facility_name: facilityName })
    } catch (err) {
      if (seq !== drawerSeqRef.current) return
      setDrawerError(err?.message || 'Unable to load facility analytics detail.')
    } finally {
      if (seq === drawerSeqRef.current) setDrawerLoading(false)
    }
  }, [])

  const closeDrawer = useCallback(() => {
    drawerSeqRef.current += 1
    setSelectedFacilityDetail(null)
    setDrawerError('')
    setDrawerLoading(false)
  }, [])

  useEffect(() => {
    if (!selectedFacilityDetail) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') closeDrawer()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedFacilityDetail, closeDrawer])

  const handleLoadTransferAudit = async (transferId) => {
    setSelectedTransferId(transferId)
    if (!transferId) {
      setAuditLogs(null)
      setAuditError('')
      return
    }
    setAuditLoading(true)
    setAuditError('')
    try {
      const res = await reportsApi.getTransferAuditTrail(transferId)
      setAuditLogs(res?.items || [])
    } catch (err) {
      setAuditError(err?.message || 'Unable to load workflow audit trail.')
      setAuditLogs(null)
    } finally {
      setAuditLoading(false)
    }
  }

  const ao = data?.analyticsOverview
  const po = data?.predictionsOverview
  const mp = data?.modelPerformance
  const eo = data?.expiryOverview
  const so = data?.surplusOverview
  const rs = data?.redistributionSummary
  const ps = data?.procurementSummary

  const expiryByFacilityMap = useMemo(() => {
    const map = {}
    for (const row of eo?.expiring_by_facility || []) {
      map[row.entity_id] = row
    }
    return map
  }, [eo])

  const filteredFacilityRows = useMemo(() => {
    const rows = ao?.facility_summaries || []
    const q = search.trim().toLowerCase()
    return rows.filter((f) => {
      if (facilityFilter && f.facility_id !== facilityFilter) return false
      if (q) {
        const hay = `${f.facility_name || ''} ${f.facility_code || ''} ${f.region || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [ao, facilityFilter, search])

  const totalPages = Math.max(1, Math.ceil(filteredFacilityRows.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedFacilityRows = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE
    return filteredFacilityRows.slice(start, start + PAGE_SIZE)
  }, [filteredFacilityRows, safePage])

  const inventoryHealthChartData = useMemo(() => {
    const sd = ao?.status_distribution
    if (!sd) return []
    return [
      { status: 'Critical', count: sd.critical ?? 0 },
      { status: 'High', count: sd.high ?? 0 },
      { status: 'Watch', count: sd.watch ?? 0 },
      { status: 'Healthy', count: sd.healthy ?? 0 },
    ]
  }, [ao])

  const filteredProposals = useMemo(() => {
    const list = data?.redistributionProposals || []
    return list.filter((p) => {
      if (facilityFilter && p.source_facility_id !== facilityFilter && p.target_facility_id !== facilityFilter) {
        return false
      }
      if (medicineFilter && p.medicine_id !== medicineFilter) return false
      return true
    })
  }, [data, facilityFilter, medicineFilter])

  const filteredProcurement = useMemo(() => {
    const list = data?.procurementRecords || []
    return list.filter((r) => {
      if (facilityFilter && r.facility_id !== facilityFilter) return false
      if (medicineFilter && r.medicine_id !== medicineFilter) return false
      return true
    })
  }, [data, facilityFilter, medicineFilter])

  const hasFilters = Boolean(facilityFilter || medicineFilter || search || horizonDays !== 14)

  const clearFilters = () => {
    setFacilityFilter('')
    setMedicineFilter('')
    setSearch('')
    setHorizonDays(14)
    setPage(1)
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports & Analytics"
        subtitle="Read-only cross-module supply-chain intelligence, ML validation metrics, expiry exposure, and audit summary."
        actions={
          <button
            type="button"
            onClick={loadReports}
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
          SIMULATED DEMO DATA — Read-only executive &amp; operational analytics report.
        </span>
        <span className="font-mono text-slate-300">
          {eo?.reference_date ? `Reference Date: ${eo.reference_date}` : 'Simulated Decision-Support Dataset'}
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
            onClick={loadReports}
            className="rounded-lg border border-rose-400/50 px-3 py-1 text-xs font-semibold hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      <section aria-label="Reports Overview KPIs" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          title="Total Facilities"
          value={ao?.total_facilities ?? 'Unavailable'}
          hint="Authorized network locations"
          accent="blue"
          icon={Building2}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Medicines"
          value={ao?.total_medicines_tracked ?? 'Unavailable'}
          hint="Essential catalog tracked"
          accent="cyan"
          icon={Pill}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Inventory Records"
          value={ao?.total_inventory_records ?? 'Unavailable'}
          hint="Facility × medicine pairs"
          accent="blue"
          icon={Boxes}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Available Units"
          value={ao?.total_available_units !== undefined ? Number(ao.total_available_units).toLocaleString() : 'Unavailable'}
          hint="Usable non-reserved stock"
          accent="green"
          icon={PackageCheck}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Critical Stock Records"
          value={ao?.status_distribution?.critical ?? 'Unavailable'}
          hint="Immediate shortage attention"
          accent={(ao?.status_distribution?.critical || 0) > 0 ? 'red' : 'green'}
          icon={AlertTriangle}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Expiring Batches (<= 30d)"
          value={eo?.expiring_within_30_days?.batch_count ?? 'Unavailable'}
          hint={`${eo?.expiring_within_30_days?.available_units ?? 0} units at risk`}
          accent="amber"
          icon={Clock}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Surplus Units"
          value={so?.total_transferable_surplus_units !== undefined ? Number(so.total_transferable_surplus_units).toLocaleString() : 'Unavailable'}
          hint={`${so?.facilities_with_surplus_count ?? 0} donor facilities`}
          accent="cyan"
          icon={Activity}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Pending Redistribution"
          value={rs?.pending_count ?? 'Unavailable'}
          hint={`${rs?.total_proposed_units ?? 0} proposed units`}
          accent="amber"
          icon={ArrowLeftRight}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
      </section>

      <section
        aria-label="Report Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-5"
      >
        <div>
          <label htmlFor="rep-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="rep-facility"
            value={facilityFilter}
            onChange={(e) => setFacilityFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All authorized facilities</option>
            {(data?.facilities || []).map((fac) => (
              <option key={fac.id} value={fac.id}>
                {fac.code} — {fac.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="rep-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="rep-medicine"
            value={medicineFilter}
            onChange={(e) => setMedicineFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All medicines</option>
            {(data?.medicines || []).map((med) => (
              <option key={med.id} value={med.id}>
                {med.sku} — {med.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="rep-horizon" className="block text-[11px] font-medium uppercase text-slate-400">
            Forecast Horizon
          </label>
          <select
            id="rep-horizon"
            value={horizonDays}
            onChange={(e) => setHorizonDays(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value={7}>7 days</option>
            <option value={14}>14 days</option>
            <option value={30}>30 days</option>
          </select>
        </div>

        <div>
          <label htmlFor="rep-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search Facilities
          </label>
          <input
            id="rep-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Code, name, region..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div className="flex items-end">
          <button
            type="button"
            onClick={clearFilters}
            disabled={!hasFilters}
            className="w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:border-cyan-500/40 hover:text-white disabled:opacity-40"
          >
            Clear Filters
          </button>
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">A. Inventory Health Report</h3>
            <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              SIMULATED
            </span>
          </div>
          {loading ? (
            <div className="h-44 animate-pulse rounded-lg bg-slate-800/70" />
          ) : (
            <>
              <div className="mb-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Critical</p>
                  <p className="font-mono text-base font-semibold text-rose-400">
                    {ao?.status_distribution?.critical ?? 0}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">High</p>
                  <p className="font-mono text-base font-semibold text-amber-300">
                    {ao?.status_distribution?.high ?? 0}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Watch</p>
                  <p className="font-mono text-base font-semibold text-cyan-300">
                    {ao?.status_distribution?.watch ?? 0}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Healthy</p>
                  <p className="font-mono text-base font-semibold text-emerald-400">
                    {ao?.status_distribution?.healthy ?? 0}
                  </p>
                </div>
              </div>
              <div className="h-40 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={inventoryHealthChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="status" stroke="#94a3b8" fontSize={12} />
                    <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0f172a',
                        borderColor: '#334155',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="count" fill="#22d3ee" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              B. Stockout Intelligence Report ({horizonDays}d)
            </h3>
            <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              SIMULATED
            </span>
          </div>
          {loading ? (
            <div className="h-44 animate-pulse rounded-lg bg-slate-800/70" />
          ) : (
            <div className="space-y-3 text-xs">
              <p className="text-slate-400">
                ML predictions and validation metrics (MAE, RMSE, WAPE) are computed on SIMULATED
                data and are not guaranteed real-world clinical outcomes.
              </p>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Predictions</p>
                  <p className="font-mono text-base font-semibold text-white">
                    {po?.total_predictions ?? 'Unavailable'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Critical / High</p>
                  <p className="font-mono text-base font-semibold text-rose-400">
                    {(po?.critical_count ?? 0) + (po?.high_count ?? 0)}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Val MAE / RMSE</p>
                  <p className="font-mono text-sm font-semibold text-cyan-300">
                    {mp?.average_validation_metrics?.mae ?? '—'} /{' '}
                    {mp?.average_validation_metrics?.rmse ?? '—'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Val WAPE</p>
                  <p className="font-mono text-base font-semibold text-emerald-300">
                    {mp?.average_validation_metrics?.wape !== undefined
                      ? `${(Number(mp.average_validation_metrics.wape) * 100).toFixed(1)}%`
                      : 'Unavailable'}
                  </p>
                </div>
              </div>
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">C. Expiry &amp; FEFO Report</h3>
            <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              FEFO • SIMULATED
            </span>
          </div>
          {loading ? (
            <div className="h-32 animate-pulse rounded-lg bg-slate-800/70" />
          ) : (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
                <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2">
                  <p className="text-[10px] text-rose-300">Expired</p>
                  <p className="font-mono text-sm font-semibold text-white">
                    {eo?.expired_batches_count ?? 0}
                  </p>
                </div>
                {[
                  ['7d', eo?.expiring_within_7_days],
                  ['15d', eo?.expiring_within_15_days],
                  ['30d', eo?.expiring_within_30_days],
                  ['60d', eo?.expiring_within_60_days],
                  ['90d', eo?.expiring_within_90_days],
                ].map(([label, win]) => (
                  <div key={label} className="rounded-lg border border-slate-800 bg-navy-900/70 p-2">
                    <p className="text-[10px] text-slate-400">&lt;= {label}</p>
                    <p className="font-mono text-sm font-semibold text-amber-300">
                      {win?.batch_count ?? 0}b / {win?.available_units ?? 0}u
                    </p>
                  </div>
                ))}
              </div>
              <p className="text-slate-400">
                {eo?.fefo_note ||
                  'Batches are prioritized First-Expiry-First-Out (FEFO); expired and reserved units are excluded.'}
              </p>
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">D. Surplus &amp; Redistribution Report</h3>
            <span className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] text-amber-300">
              PENDING APPROVAL
            </span>
          </div>
          {loading ? (
            <div className="h-32 animate-pulse rounded-lg bg-slate-800/70" />
          ) : (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Surplus Facilities</p>
                  <p className="font-mono text-base font-semibold text-cyan-300">
                    {so?.facilities_with_surplus_count ?? 0}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Transferable Units</p>
                  <p className="font-mono text-base font-semibold text-white">
                    {so?.total_transferable_surplus_units ?? 0}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Pending Proposals</p>
                  <p className="font-mono text-base font-semibold text-amber-300">
                    {rs?.pending_count ?? 0} ({filteredProposals.length} filtered)
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-2.5">
                  <p className="text-slate-400">Proposed Units</p>
                  <p className="font-mono text-base font-semibold text-emerald-300">
                    {rs?.total_proposed_units ?? 0}
                  </p>
                </div>
              </div>
              <p className="text-amber-200/90">
                Redistribution recommendations are pending human review and are NOT executed transfers.
              </p>
            </div>
          )}
        </section>
      </div>

      <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">E. Procurement Report</h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED • {filteredProcurement.length} FILTERED RECORDS
          </span>
        </div>
        {loading ? (
          <div className="h-24 animate-pulse rounded-lg bg-slate-800/70" />
        ) : (
          <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
              <p className="text-slate-400">Seeded / Active Orders</p>
              <p className="mt-1 font-mono text-lg font-semibold text-white">
                {(ps?.ordered_or_approved_count ?? 0) + (ps?.received_count ?? 0)}
              </p>
              <p className="text-[11px] text-slate-400">Distinct from new recommendations</p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
              <p className="text-slate-400">Open Recommendations</p>
              <p className="mt-1 font-mono text-lg font-semibold text-cyan-300">
                {ps?.recommended_status_count ?? 0} ({ps?.total_recommended_units ?? 0} units)
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
              <p className="text-slate-400">Estimated Cost (Open)</p>
              <p className="mt-1 font-mono text-lg font-semibold text-emerald-300">
                ${Number(ps?.total_estimated_cost || 0).toFixed(2)}
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
              <p className="text-slate-400">Priority Breakdown</p>
              <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                {ps?.immediate_count ?? 0} IMM • {ps?.urgent_count ?? 0} URG •{' '}
                {ps?.planned_count ?? 0} PLN
              </p>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">
            F. Facility-wise Analytics ({filteredFacilityRows.length})
          </h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-2" aria-label="Loading facility analytics">
            {Array.from({ length: 4 }).map((_, idx) => (
              <div key={idx} className="h-10 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : pagedFacilityRows.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-6 text-center text-xs text-slate-400">
            <p>No facility analytics match your selected filters.</p>
            {hasFilters && (
              <button
                type="button"
                onClick={clearFilters}
                className="mt-3 rounded-lg border border-cyan-500/40 px-3 py-1 text-cyan-300"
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
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Inventory Records</th>
                  <th scope="col" className="py-2.5 pr-4">Available Units</th>
                  <th scope="col" className="py-2.5 pr-4">Critical Stock</th>
                  <th scope="col" className="py-2.5 pr-4">Expiry Risk (&lt;= 30d / Expired)</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedFacilityRows.map((row) => {
                  const exp = expiryByFacilityMap[row.facility_id]
                  return (
                    <tr key={row.facility_id} className="hover:bg-navy-900/50">
                      <td className="py-3 pr-4">
                        <div className="font-medium text-slate-100">{row.facility_name}</div>
                        <div className="font-mono text-[11px] text-cyan-400">{row.facility_code}</div>
                      </td>
                      <td className="py-3 pr-4 font-mono text-slate-200">{row.total_medicines}</td>
                      <td className="py-3 pr-4 font-mono text-slate-200">
                        {Number(row.total_available || 0).toLocaleString()}
                      </td>
                      <td className="py-3 pr-4 font-mono text-rose-400">{row.critical_count}</td>
                      <td className="py-3 pr-4 font-mono text-slate-300">
                        {exp ? `${exp.expiring_30d_units}u / ${exp.expired_units}u exp` : '—'}
                      </td>
                      <td className="py-3 text-right">
                        <button
                          type="button"
                          onClick={() => openFacilityDrawer(row.facility_id, row.facility_name)}
                          aria-label={`Inspect report for ${row.facility_name}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1 text-xs font-medium text-cyan-300 hover:border-cyan-500/50 hover:text-white"
                        >
                          <Eye className="h-3.5 w-3.5" />
                          Inspect
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {filteredFacilityRows.length > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({filteredFacilityRows.length} facilities)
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

      <section className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
            <h3 className="text-sm font-semibold text-white">G. Audit &amp; Operational Summary</h3>
          </div>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            READ-ONLY
          </span>
        </div>

        <div className="mb-4 grid gap-3 text-xs sm:grid-cols-4">
          <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
            <p className="text-slate-400">Persisted Predictions ({horizonDays}d)</p>
            <p className="mt-1 font-mono text-base font-semibold text-white">
              {po?.total_predictions ?? 'Unavailable'}
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
            <p className="text-slate-400">Transfer Proposals</p>
            <p className="mt-1 font-mono text-base font-semibold text-amber-300">
              {rs?.total_proposals ?? 'Unavailable'}
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
            <p className="text-slate-400">Completed Transfers</p>
            <p className="mt-1 font-mono text-base font-semibold text-emerald-300">
              {rs?.completed_count ?? 0}
            </p>
          </div>
          <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
            <p className="text-slate-400">Procurement Records</p>
            <p className="mt-1 font-mono text-base font-semibold text-cyan-300">
              {ps?.total_recommendations ?? 'Unavailable'}
            </p>
          </div>
        </div>

        <div className="space-y-2 text-xs">
          <label htmlFor="audit-transfer-select" className="block text-[11px] font-medium uppercase text-slate-400">
            Inspect Transfer Workflow Audit Trail
          </label>
          <select
            id="audit-transfer-select"
            value={selectedTransferId}
            onChange={(e) => handleLoadTransferAudit(e.target.value)}
            className="w-full max-w-md rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">Select a transfer proposal to inspect audit events...</option>
            {(data?.redistributionProposals || []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.proposal_code} ({p.status})
              </option>
            ))}
          </select>
          <p className="text-[11px] text-slate-400">
            Audit records track proposal state transitions only and do not imply physical transfer execution unless status is completed.
          </p>

          {auditLoading && <p className="text-slate-400">Loading audit trail...</p>}
          {auditError && <p className="text-rose-300">{auditError}</p>}
          {auditLogs && (
            auditLogs.length === 0 ? (
              <p className="rounded-lg border border-slate-800 bg-navy-900/60 p-3 text-slate-400">
                No workflow transition audit events recorded for this pending proposal yet.
              </p>
            ) : (
              <div className="space-y-1.5">
                {auditLogs.map((log) => (
                  <div
                    key={log.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-navy-900/60 px-3 py-2"
                  >
                    <span className="font-mono text-cyan-300">{log.action}</span>
                    <span className="text-slate-300">
                      {log.previous_status || '—'} → {log.new_status || '—'} by {log.actor}
                    </span>
                  </div>
                ))}
              </div>
            )
          )}
        </div>
      </section>

      {selectedFacilityDetail && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/65"
          role="dialog"
          aria-modal="true"
          aria-label={`Facility analytics detail for ${selectedFacilityDetail.facility_name}`}
        >
          <div className="flex h-full w-full max-w-xl flex-col border-l border-slate-800 bg-navy-900 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                  SIMULATED • READ-ONLY
                </span>
                <h3 className="mt-1 text-base font-semibold text-white">
                  {selectedFacilityDetail.facility_name}
                </h3>
              </div>
              <button
                type="button"
                onClick={closeDrawer}
                aria-label="Close report drawer"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-6 text-xs">
              {drawerLoading ? (
                <div className="h-32 animate-pulse rounded-xl bg-slate-800/70" />
              ) : drawerError ? (
                <p className="text-rose-300">{drawerError}</p>
              ) : selectedFacilityDetail.items?.length ? (
                selectedFacilityDetail.items.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-navy-800/70 px-3 py-2.5"
                  >
                    <div>
                      <div className="font-medium text-slate-100">{item.medicine_name}</div>
                      <div className="font-mono text-[10px] text-slate-400">
                        {item.available_quantity} {item.unit} avail • Safety {item.safety_stock}
                      </div>
                    </div>
                    <RiskBadge level={item.stock_status} />
                  </div>
                ))
              ) : (
                <p className="text-slate-400">No inventory positions found for this facility.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
