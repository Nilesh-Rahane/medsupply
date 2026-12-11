import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Boxes, Clock, Eye, History, Layers, PackagePlus, RefreshCw, SlidersHorizontal, Truck, X } from 'lucide-react'
import { expiryApi } from '../api/expiryApi'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'
import RiskBadge from '../components/common/RiskBadge'
import {
  MedicineMasterSection,
  MovementHistorySection,
  ReceiveStockSection,
  StockAdjustmentSection,
  StockOutwardSection,
} from '../components/inventory/InventoryOperationsPanel'
import { useOptionalAuth } from '../context/AuthContext'

const PAGE_SIZE = 15

const EXPIRY_BADGE_STYLES = {
  expired: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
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

function DataSourceBadge({ label = 'SIMULATED' }) {
  const normalized = String(label || 'SIMULATED').toUpperCase()
  const isOperational = normalized === 'OPERATIONAL'
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-[10px] font-medium ${
        isOperational
          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
          : 'border-slate-700 bg-navy-900 text-slate-300'
      }`}
    >
      {normalized}
    </span>
  )
}

export default function InventoryPage() {
  const auth = useOptionalAuth()
  const role = auth?.user?.role || null
  const canManageMedicines = role === 'admin'
  const canReceiveOrIssue = role === 'admin' || role === 'inventory_operator'
  const canAdjust = role === 'admin' || role === 'facility_manager'

  const requestSeqRef = useRef(0)

  const [activeTab, setActiveTab] = useState('matrix')
  const [openAddMedTrigger, setOpenAddMedTrigger] = useState(false)
  const [inventoryItems, setInventoryItems] = useState([])
  const [batches, setBatches] = useState([])
  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])

  const [search, setSearch] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [riskFilter, setRiskFilter] = useState('all')
  const [page, setPage] = useState(1)

  const [selectedDetail, setSelectedDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [invRes, batchRes, facRes, medRes] = await Promise.all([
        inventoryApi.list({ page: 1, page_size: 200 }),
        expiryApi.getBatches({ page: 1, page_size: 200 }),
        facilitiesApi.list({ page: 1, page_size: 100 }),
        inventoryApi.listMedicines({ page: 1, page_size: 100 }),
      ])
      if (seq !== requestSeqRef.current) return
      setInventoryItems(invRes?.items || [])
      setBatches(batchRes?.items || [])
      setFacilities(facRes?.items || [])
      setMedicines(medRes?.items || [])
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load inventory and FEFO batch data.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    setPage(1)
  }, [activeTab, search, facilityFilter, medicineFilter, riskFilter])

  useEffect(() => {
    if (!selectedDetail) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setSelectedDetail(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedDetail])

  const filteredMatrix = useMemo(() => {
    const q = search.trim().toLowerCase()
    return inventoryItems.filter((item) => {
      if (facilityFilter && item.facility_id !== facilityFilter) return false
      if (medicineFilter && item.medicine_id !== medicineFilter) return false
      if (riskFilter !== 'all' && item.stock_status !== riskFilter) return false
      if (q) {
        const hay = `${item.facility_name || ''} ${item.facility_code || ''} ${item.medicine_name || ''} ${item.medicine_sku || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [inventoryItems, search, facilityFilter, medicineFilter, riskFilter])

  const filteredBatches = useMemo(() => {
    const q = search.trim().toLowerCase()
    return batches.filter((b) => {
      if (facilityFilter && b.facility_id !== facilityFilter) return false
      if (medicineFilter && b.medicine_id !== medicineFilter) return false
      if (riskFilter !== 'all' && b.expiry_status !== riskFilter) return false
      if (q) {
        const hay = `${b.batch_number || ''} ${b.medicine_name || ''} ${b.medicine_sku || ''} ${b.facility_name || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [batches, search, facilityFilter, medicineFilter, riskFilter])

  const activeRows = activeTab === 'matrix' ? filteredMatrix : filteredBatches
  const totalPages = Math.max(1, Math.ceil(activeRows.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedRows = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE
    return activeRows.slice(start, start + PAGE_SIZE)
  }, [activeRows, safePage])

  const totalAvailableUnits = useMemo(
    () => inventoryItems.reduce((sum, item) => sum + Number(item.available_quantity || 0), 0),
    [inventoryItems]
  )
  const criticalHighCount = useMemo(
    () => inventoryItems.filter((i) => i.stock_status === 'critical' || i.stock_status === 'high').length,
    [inventoryItems]
  )

  const { hasSimulated, hasOperational, datasetBadge } = useMemo(() => {
    const allRecords = [...inventoryItems, ...batches]
    if (allRecords.length === 0) {
      return { hasSimulated: true, hasOperational: false, datasetBadge: 'SIMULATED' }
    }
    let sim = false
    let op = false
    for (const rec of allRecords) {
      const lbl = String(rec?.data_label || 'SIMULATED').toUpperCase()
      if (lbl === 'OPERATIONAL' || rec?.is_simulated === false) {
        op = true
      } else {
        sim = true
      }
    }
    const badge = sim && op ? 'MIXED' : op ? 'OPERATIONAL' : 'SIMULATED'
    return { hasSimulated: sim, hasOperational: op, datasetBadge: badge }
  }, [inventoryItems, batches])

  const hasFilters = Boolean(search || facilityFilter || medicineFilter || riskFilter !== 'all')

  const resetFilters = () => {
    setSearch('')
    setFacilityFilter('')
    setMedicineFilter('')
    setRiskFilter('all')
    setPage(1)
  }

  const handleTabSwitch = (nextTab) => {
    setActiveTab(nextTab)
    setRiskFilter('all')
    setPage(1)
  }

  const selectedItemBatches = useMemo(() => {
    if (!selectedDetail || selectedDetail.kind !== 'inventory') return []
    const item = selectedDetail.record
    return batches.filter(
      (b) => b.facility_id === item.facility_id && b.medicine_id === item.medicine_id
    )
  }, [selectedDetail, batches])

  return (
    <div className="space-y-6 min-w-0 max-w-full">
      <PageHeader
        title="Medicine Inventory Management"
        subtitle="Hospital medicine master, transactional inward/outward/adjustments, FEFO batches, and audit history."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canManageMedicines && (
              <button
                type="button"
                onClick={() => {
                  handleTabSwitch('medicines')
                  setOpenAddMedTrigger(true)
                }}
                className="inline-flex items-center gap-1.5 rounded-lg bg-electric-500 px-3 py-2 text-xs font-semibold text-white hover:bg-electric-400"
              >
                <PackagePlus className="h-3.5 w-3.5" aria-hidden="true" />
                Add Medicine
              </button>
            )}
            {canReceiveOrIssue && (
              <>
                <button
                  type="button"
                  onClick={() => handleTabSwitch('receive')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20"
                >
                  <Truck className="h-3.5 w-3.5" aria-hidden="true" />
                  Receive Stock
                </button>
                <button
                  type="button"
                  onClick={() => handleTabSwitch('outward')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-2 text-xs font-semibold text-cyan-300 hover:bg-cyan-500/20"
                >
                  Issue Stock
                </button>
              </>
            )}
            {canAdjust && (
              <button
                type="button"
                onClick={() => handleTabSwitch('adjust')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/20"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                Adjust Stock
              </button>
            )}
            <button
              type="button"
              onClick={() => handleTabSwitch('history')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-navy-800 px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/50"
            >
              <History className="h-3.5 w-3.5" aria-hidden="true" />
              View History
            </button>
            <button
              type="button"
              onClick={loadData}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-navy-800 px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/50 hover:text-white disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        }
      />

      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200"
      >
        <span className="font-semibold">
          {hasOperational && hasSimulated
            ? 'SIMULATED DEMO DATA & OPERATIONAL RECORDS — Mixed simulated baseline and operational hospital stock.'
            : hasOperational
              ? 'OPERATIONAL HOSPITAL INVENTORY — Live operational stock and FEFO batch records.'
              : 'SIMULATED DEMO DATA — Simulated baseline inventory with role-gated operational workflows.'}
        </span>
        <span className="text-slate-300">
          {canReceiveOrIssue || canAdjust || canManageMedicines
            ? 'Operational transactions are role-gated, idempotent, and audit-logged.'
            : 'Read-only access for your assigned role and facility scope.'}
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

      <section aria-label="Inventory KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="Inventory Records"
          value={inventoryItems.length}
          hint="Facility × medicine pairs"
          accent="blue"
          icon={Layers}
          loading={loading}
          error={Boolean(error)}
          badge={datasetBadge}
        />
        <MetricCard
          title="Total Available Units"
          value={totalAvailableUnits.toLocaleString()}
          hint="On hand minus reserved"
          accent="cyan"
          icon={Boxes}
          loading={loading}
          error={Boolean(error)}
          badge={datasetBadge}
        />
        <MetricCard
          title="Critical / High Risk"
          value={criticalHighCount}
          hint="Records needing attention"
          accent={criticalHighCount > 0 ? 'red' : 'green'}
          icon={AlertTriangle}
          loading={loading}
          error={Boolean(error)}
          badge={datasetBadge}
        />
        <MetricCard
          title="FEFO Batches Tracked"
          value={batches.length}
          hint="Earliest expiry first"
          accent="amber"
          icon={Clock}
          loading={loading}
          error={Boolean(error)}
          badge={datasetBadge}
        />
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3 min-w-0 max-w-full">
        <div className="flex w-full max-w-full flex-wrap rounded-xl border border-slate-800 bg-navy-800/80 p-1 gap-1" role="tablist" aria-label="Inventory management sections">
          {[
            { id: 'matrix', label: `Inventory Matrix (${filteredMatrix.length})` },
            { id: 'batches', label: `Batches / FEFO (${filteredBatches.length})` },
            { id: 'medicines', label: `Medicine Master (${medicines.length})` },
            { id: 'receive', label: 'Receive Stock' },
            { id: 'outward', label: 'Stock Outward' },
            { id: 'adjust', label: 'Stock Adjustment' },
            { id: 'history', label: 'Movement History' },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={activeTab === t.id}
              onClick={() => handleTabSwitch(t.id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                activeTab === t.id
                  ? 'bg-electric-500/20 text-cyan-300 border border-electric-500/40'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {(activeTab === 'matrix' || activeTab === 'batches') && (
      <>
      <section
        aria-label="Inventory Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-5"
      >
        <div>
          <label htmlFor="inv-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search
          </label>
          <input
            id="inv-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={activeTab === 'matrix' ? 'Facility, medicine, SKU...' : 'Batch, medicine, facility...'}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="inv-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="inv-facility"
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
          <label htmlFor="inv-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="inv-medicine"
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
          <label htmlFor="inv-risk" className="block text-[11px] font-medium uppercase text-slate-400">
            {activeTab === 'matrix' ? 'Risk Status' : 'Expiry Risk'}
          </label>
          <select
            id="inv-risk"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All statuses</option>
            {activeTab === 'matrix' ? (
              <>
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="watch">Watch</option>
                <option value="healthy">Healthy</option>
              </>
            ) : (
              <>
                <option value="expired">Expired</option>
                <option value="critical">Critical</option>
                <option value="warning">Warning</option>
                <option value="upcoming">Upcoming</option>
                <option value="healthy">Healthy</option>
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

      <section className="min-w-0 max-w-full overflow-hidden rounded-xl border border-slate-800 bg-navy-800/80 p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">
            {activeTab === 'matrix'
              ? `Inventory Matrix (${filteredMatrix.length})`
              : `FEFO Batch Schedule (${filteredBatches.length})`}
          </h3>
          <DataSourceBadge label={datasetBadge} />
        </div>

        {loading ? (
          <div className="space-y-3" aria-label="Loading inventory records">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="h-11 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : activeRows.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-8 text-center">
            <p className="text-sm text-slate-400">
              {activeTab === 'matrix'
                ? 'No inventory records match the selected filters.'
                : 'No expiry batches match the selected filters.'}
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
        ) : activeTab === 'matrix' ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Medicine</th>
                  <th scope="col" className="py-2.5 pr-4">Available</th>
                  <th scope="col" className="py-2.5 pr-4">Safety Stock</th>
                  <th scope="col" className="py-2.5 pr-4">Daily Burn</th>
                  <th scope="col" className="py-2.5 pr-4">Days Left</th>
                  <th scope="col" className="py-2.5 pr-4">Status</th>
                  <th scope="col" className="py-2.5 pr-4">Source</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedRows.map((item) => (
                  <tr key={item.id} className="hover:bg-navy-900/50">
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{item.facility_name}</div>
                      <div className="font-mono text-[11px] text-slate-400">{item.facility_code}</div>
                    </td>
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{item.medicine_name}</div>
                      <div className="font-mono text-[11px] text-cyan-400">{item.medicine_sku}</div>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {item.available_quantity} {item.unit}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-400">{item.safety_stock}</td>
                    <td className="py-3 pr-4 font-mono text-slate-300">{item.avg_daily_consumption}/d</td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {item.days_of_inventory_remaining !== null &&
                      item.days_of_inventory_remaining !== undefined
                        ? `${item.days_of_inventory_remaining}d`
                        : '—'}
                    </td>
                    <td className="py-3 pr-4">
                      <RiskBadge level={item.stock_status} />
                    </td>
                    <td className="py-3 pr-4">
                      <DataSourceBadge label={item.data_label || 'SIMULATED'} />
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedDetail({ kind: 'inventory', record: item })}
                        aria-label={`Inspect inventory ${item.facility_code} ${item.medicine_sku}`}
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
                  <th scope="col" className="py-2.5 pr-4">Source</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedRows.map((batch) => (
                  <tr key={batch.batch_id} className="hover:bg-navy-900/50">
                    <td className="py-3 pr-4 font-mono text-cyan-300">{batch.batch_number}</td>
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{batch.medicine_name}</div>
                      <div className="font-mono text-[11px] text-slate-400">{batch.medicine_sku}</div>
                    </td>
                    <td className="py-3 pr-4 text-slate-300">{batch.facility_name}</td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {batch.available_quantity} / {batch.quantity_on_hand}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300">{batch.expiry_date}</td>
                    <td className="py-3 pr-4 font-mono text-slate-200">{batch.days_until_expiry}d</td>
                    <td className="py-3 pr-4">
                      <ExpiryBadge status={batch.expiry_status} />
                    </td>
                    <td className="py-3 pr-4">
                      <DataSourceBadge label={batch.data_label || 'SIMULATED'} />
                    </td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedDetail({ kind: 'batch', record: batch })}
                        aria-label={`Inspect batch ${batch.batch_number}`}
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

        {activeRows.length > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({activeRows.length} records)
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
      </>
      )}

      {activeTab === 'medicines' && (
        <MedicineMasterSection
          medicines={medicines}
          canManageMedicines={canManageMedicines}
          openAddTrigger={openAddMedTrigger}
          onClearAddTrigger={() => setOpenAddMedTrigger(false)}
          onSaved={loadData}
        />
      )}

      {activeTab === 'receive' && (
        <ReceiveStockSection
          facilities={facilities}
          medicines={medicines}
          canReceive={canReceiveOrIssue}
          onCompleted={loadData}
        />
      )}

      {activeTab === 'outward' && (
        <StockOutwardSection
          facilities={facilities}
          medicines={medicines}
          batches={batches}
          canIssue={canReceiveOrIssue}
          onCompleted={loadData}
        />
      )}

      {activeTab === 'adjust' && (
        <StockAdjustmentSection
          facilities={facilities}
          medicines={medicines}
          batches={batches}
          canAdjust={canAdjust}
          onCompleted={loadData}
        />
      )}

      {activeTab === 'history' && (
        <MovementHistorySection facilities={facilities} medicines={medicines} />
      )}

      {selectedDetail && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Inventory detail dialog"
        >
          <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-700 bg-navy-900 p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 pb-4">
              <div>
                <DataSourceBadge label={selectedDetail.record.data_label || 'SIMULATED'} />
                <h3 className="mt-1 text-base font-semibold text-white">
                  {selectedDetail.kind === 'inventory'
                    ? `${selectedDetail.record.medicine_name} — ${selectedDetail.record.facility_name}`
                    : `Batch ${selectedDetail.record.batch_number}`}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedDetail(null)}
                aria-label="Close detail dialog"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {selectedDetail.kind === 'inventory' ? (
              <div className="mt-4 space-y-4 text-xs">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">On Hand</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-white">
                      {selectedDetail.record.quantity_on_hand} {selectedDetail.record.unit}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Available</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-cyan-300">
                      {selectedDetail.record.available_quantity} {selectedDetail.record.unit}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Reserved</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                      {selectedDetail.record.quantity_reserved}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Safety / Reorder</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                      {selectedDetail.record.safety_stock} / {selectedDetail.record.reorder_point}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Lead Time</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-slate-200">
                      {selectedDetail.record.lead_time_days} days
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Risk Status</p>
                    <div className="mt-1">
                      <RiskBadge level={selectedDetail.record.stock_status} />
                    </div>
                  </div>
                </div>

                <div>
                  <h4 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Associated FEFO Batches ({selectedItemBatches.length})
                  </h4>
                  {selectedItemBatches.length ? (
                    <div className="space-y-2">
                      {selectedItemBatches.map((b) => (
                        <div
                          key={b.batch_id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-navy-800/60 px-3 py-2"
                        >
                          <div>
                            <span className="font-mono text-cyan-300">{b.batch_number}</span>
                            <span className="ml-2 text-slate-400">Exp {b.expiry_date} ({b.days_until_expiry}d)</span>
                          </div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-slate-200">{b.available_quantity} avail</span>
                            <ExpiryBadge status={b.expiry_status} />
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="rounded-lg border border-slate-800 bg-navy-800/60 p-3 text-slate-400">
                      No batch records available for this pair.
                    </p>
                  )}
                </div>
              </div>
            ) : (
              <div className="mt-4 space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Medicine</p>
                    <p className="mt-1 font-semibold text-white">{selectedDetail.record.medicine_name}</p>
                    <p className="font-mono text-[11px] text-cyan-400">{selectedDetail.record.medicine_sku}</p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Facility</p>
                    <p className="mt-1 font-semibold text-white">{selectedDetail.record.facility_name}</p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Available / On Hand</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-cyan-300">
                      {selectedDetail.record.available_quantity} / {selectedDetail.record.quantity_on_hand}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                    <p className="text-slate-400">Expiry Date</p>
                    <p className="mt-1 font-mono text-sm font-semibold text-white">
                      {selectedDetail.record.expiry_date} ({selectedDetail.record.days_until_expiry}d)
                    </p>
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-800/70 p-3">
                  <p className="text-slate-400">Recommended Mitigation Action</p>
                  <p className="mt-1 text-slate-200">{selectedDetail.record.recommended_action}</p>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
