import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Building2, Eye, MapPin, RefreshCw, Snowflake, Warehouse, X } from 'lucide-react'
import { analyticsApi } from '../api/analyticsApi'
import { facilitiesApi } from '../api/facilitiesApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'
import RiskBadge from '../components/common/RiskBadge'

const TYPE_LABELS = {
  hospital: 'Hospital',
  clinic: 'Clinic',
  regional_depot: 'Regional Depot',
}

export default function FacilitiesPage() {
  const requestSeqRef = useRef(0)
  const detailSeqRef = useRef(0)

  const [facilities, setFacilities] = useState([])
  const [summaryByFacility, setSummaryByFacility] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [search, setSearch] = useState('')
  const [regionFilter, setRegionFilter] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [coldChainFilter, setColdChainFilter] = useState('all')

  const [selectedFacility, setSelectedFacility] = useState(null)
  const [detailData, setDetailData] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')

  const loadFacilities = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [facRes, ovRes] = await Promise.all([
        facilitiesApi.list({ page: 1, page_size: 100 }),
        analyticsApi.getOverview().catch(() => null),
      ])
      if (seq !== requestSeqRef.current) return

      setFacilities(facRes?.items || [])
      const summaryMap = {}
      for (const row of ovRes?.facility_summaries || []) {
        summaryMap[row.facility_id] = row
      }
      setSummaryByFacility(summaryMap)
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load healthcare facilities.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadFacilities()
  }, [loadFacilities])

  const openDetailDrawer = useCallback(async (facility) => {
    const seq = ++detailSeqRef.current
    setSelectedFacility(facility)
    setDetailData(null)
    setDetailError('')
    setDetailLoading(true)
    try {
      const data = await facilitiesApi.getAnalyticsDetail(facility.id)
      if (seq !== detailSeqRef.current) return
      setDetailData(data)
    } catch (err) {
      if (seq !== detailSeqRef.current) return
      setDetailError(err?.message || 'Unable to load facility inventory breakdown.')
    } finally {
      if (seq === detailSeqRef.current) setDetailLoading(false)
    }
  }, [])

  const closeDetailDrawer = useCallback(() => {
    detailSeqRef.current += 1
    setSelectedFacility(null)
    setDetailData(null)
    setDetailError('')
    setDetailLoading(false)
  }, [])

  useEffect(() => {
    if (!selectedFacility) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') closeDetailDrawer()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedFacility, closeDetailDrawer])

  const regions = useMemo(
    () => [...new Set(facilities.map((f) => f.region).filter(Boolean))].sort(),
    [facilities]
  )

  const filteredFacilities = useMemo(() => {
    const q = search.trim().toLowerCase()
    return facilities.filter((fac) => {
      if (q) {
        const hay = `${fac.code || ''} ${fac.name || ''} ${fac.region || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      if (regionFilter && fac.region !== regionFilter) return false
      if (typeFilter && fac.type !== typeFilter) return false
      if (coldChainFilter === 'yes' && !fac.cold_chain_capable) return false
      if (coldChainFilter === 'no' && fac.cold_chain_capable) return false
      return true
    })
  }, [facilities, search, regionFilter, typeFilter, coldChainFilter])

  const totalCapacity = useMemo(
    () => facilities.reduce((sum, f) => sum + Number(f.storage_capacity_units || 0), 0),
    [facilities]
  )
  const coldChainCount = useMemo(
    () => facilities.filter((f) => Boolean(f.cold_chain_capable)).length,
    [facilities]
  )
  const criticalFacilityCount = useMemo(
    () =>
      facilities.filter((f) => (summaryByFacility[f.id]?.critical_count || 0) > 0).length,
    [facilities, summaryByFacility]
  )

  const hasFilters = Boolean(search || regionFilter || typeFilter || coldChainFilter !== 'all')

  const resetFilters = () => {
    setSearch('')
    setRegionFilter('')
    setTypeFilter('')
    setColdChainFilter('all')
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Healthcare Facility Management"
        subtitle="Authorized hospitals, clinics, regional depots, storage capacities, and cold-chain capabilities."
        actions={
          <button
            type="button"
            onClick={loadFacilities}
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
          SIMULATED DEMO DATA — Read-only facility directory &amp; capacity monitor.
        </span>
        <span className="text-slate-300">
          Scoped automatically to your authorized facilities.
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
            onClick={loadFacilities}
            className="rounded-lg border border-rose-400/50 px-3 py-1 text-xs font-semibold hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      <section aria-label="Facility Summary KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="Authorized Facilities"
          value={facilities.length}
          hint="Active network locations"
          accent="blue"
          icon={Building2}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Cold-Chain Capable"
          value={`${coldChainCount} / ${facilities.length}`}
          hint="Temperature-controlled storage"
          accent="cyan"
          icon={Snowflake}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Storage Capacity"
          value={totalCapacity.toLocaleString()}
          hint="Combined unit capacity"
          accent="green"
          icon={Warehouse}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Facilities With Critical Stock"
          value={criticalFacilityCount}
          hint="Facilities with >=1 critical SKU"
          accent={criticalFacilityCount > 0 ? 'red' : 'green'}
          icon={MapPin}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
      </section>

      <section
        aria-label="Facility Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-5"
      >
        <div className="sm:col-span-2 lg:col-span-1">
          <label htmlFor="fac-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search
          </label>
          <input
            id="fac-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Code, name, region..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="fac-region" className="block text-[11px] font-medium uppercase text-slate-400">
            Region
          </label>
          <select
            id="fac-region"
            value={regionFilter}
            onChange={(e) => setRegionFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All regions</option>
            {regions.map((reg) => (
              <option key={reg} value={reg}>
                {reg}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="fac-type" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility Type
          </label>
          <select
            id="fac-type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All types</option>
            <option value="hospital">Hospital</option>
            <option value="clinic">Clinic</option>
            <option value="regional_depot">Regional Depot</option>
          </select>
        </div>

        <div>
          <label htmlFor="fac-cold" className="block text-[11px] font-medium uppercase text-slate-400">
            Cold Chain
          </label>
          <select
            id="fac-cold"
            value={coldChainFilter}
            onChange={(e) => setColdChainFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All capabilities</option>
            <option value="yes">Cold-chain capable</option>
            <option value="no">Ambient only</option>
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
            Facility Directory ({filteredFacilities.length})
          </h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-3" aria-label="Loading facilities">
            {Array.from({ length: 5 }).map((_, idx) => (
              <div key={idx} className="h-12 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : filteredFacilities.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-8 text-center">
            <p className="text-sm text-slate-400">
              {facilities.length === 0
                ? 'No authorized facilities found.'
                : 'No facilities match your selected filters.'}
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
                  <th scope="col" className="py-2.5 pr-4">Facility</th>
                  <th scope="col" className="py-2.5 pr-4">Type</th>
                  <th scope="col" className="py-2.5 pr-4">Region</th>
                  <th scope="col" className="py-2.5 pr-4">Capacity</th>
                  <th scope="col" className="py-2.5 pr-4">Cold Chain</th>
                  <th scope="col" className="py-2.5 pr-4">Stock Health</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {filteredFacilities.map((fac) => {
                  const sum = summaryByFacility[fac.id]
                  const onHand = sum?.total_on_hand ?? null
                  const capPct =
                    onHand !== null && fac.storage_capacity_units > 0
                      ? Math.min(100, Math.round((onHand / fac.storage_capacity_units) * 100))
                      : null
                  return (
                    <tr key={fac.id} className="hover:bg-navy-900/50">
                      <td className="py-3 pr-4">
                        <div className="font-medium text-slate-100">{fac.name}</div>
                        <div className="font-mono text-[11px] text-cyan-400">
                          {fac.code}
                          {fac.coordinates && (
                            <span className="ml-2 text-slate-500">
                              ({fac.coordinates.lat.toFixed(2)}, {fac.coordinates.lng.toFixed(2)})
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 pr-4 text-slate-300">
                        {TYPE_LABELS[fac.type] || fac.type}
                      </td>
                      <td className="py-3 pr-4 text-slate-300">{fac.region}</td>
                      <td className="py-3 pr-4 font-mono text-slate-200">
                        <div>{Number(fac.storage_capacity_units || 0).toLocaleString()} units</div>
                        {capPct !== null && (
                          <div className="text-[10px] text-slate-400">
                            {onHand.toLocaleString()} on hand ({capPct}%)
                          </div>
                        )}
                      </td>
                      <td className="py-3 pr-4">
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                            fac.cold_chain_capable
                              ? 'border-cyan-500/30 bg-cyan-500/15 text-cyan-300'
                              : 'border-slate-700 bg-slate-800 text-slate-400'
                          }`}
                        >
                          {fac.cold_chain_capable ? 'Capable' : 'Ambient'}
                        </span>
                      </td>
                      <td className="py-3 pr-4">
                        {sum ? (
                          <div className="flex flex-wrap gap-1.5 text-[11px]">
                            <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-rose-300">
                              {sum.critical_count} crit
                            </span>
                            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">
                              {sum.high_risk_count + sum.watch_count} attn
                            </span>
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                              {sum.healthy_count} ok
                            </span>
                          </div>
                        ) : (
                          <span className="text-slate-500">—</span>
                        )}
                      </td>
                      <td className="py-3 text-right">
                        <button
                          type="button"
                          onClick={() => openDetailDrawer(fac)}
                          aria-label={`Inspect ${fac.name}`}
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
      </section>

      {selectedFacility && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/65" role="dialog" aria-modal="true" aria-label={`Facility details for ${selectedFacility.name}`}>
          <div className="flex h-full w-full max-w-2xl flex-col border-l border-slate-800 bg-navy-900 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-cyan-400">{selectedFacility.code}</span>
                  <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                    {selectedFacility.data_label || 'SIMULATED'}
                  </span>
                </div>
                <h3 className="mt-1 text-lg font-semibold text-white">{selectedFacility.name}</h3>
                <p className="text-xs text-slate-400">
                  {TYPE_LABELS[selectedFacility.type] || selectedFacility.type} • {selectedFacility.region} •{' '}
                  {selectedFacility.cold_chain_capable ? 'Cold-chain capable' : 'Ambient storage'}
                </p>
              </div>
              <button
                type="button"
                onClick={closeDetailDrawer}
                aria-label="Close facility drawer"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-6">
              {detailLoading ? (
                <div className="space-y-3" aria-label="Loading facility details">
                  <div className="h-20 animate-pulse rounded-xl bg-slate-800/70" />
                  <div className="h-40 animate-pulse rounded-xl bg-slate-800/70" />
                </div>
              ) : detailError ? (
                <div
                  role="alert"
                  className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
                >
                  <span>{detailError}</span>
                  <button
                    type="button"
                    onClick={() => openDetailDrawer(selectedFacility)}
                    className="rounded-lg border border-rose-400/50 px-3 py-1 text-xs font-semibold hover:bg-rose-500/20"
                  >
                    Retry
                  </button>
                </div>
              ) : detailData ? (
                <>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                      <p className="text-[11px] uppercase text-slate-400">SKUs Tracked</p>
                      <p className="mt-1 font-mono text-lg font-semibold text-white">
                        {detailData.summary?.total_medicines ?? 0}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                      <p className="text-[11px] uppercase text-slate-400">Available Units</p>
                      <p className="mt-1 font-mono text-lg font-semibold text-cyan-300">
                        {Number(detailData.summary?.total_available || 0).toLocaleString()}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                      <p className="text-[11px] uppercase text-slate-400">Reserved Units</p>
                      <p className="mt-1 font-mono text-lg font-semibold text-slate-200">
                        {Number(detailData.summary?.total_reserved || 0).toLocaleString()}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-navy-800/80 p-3">
                      <p className="text-[11px] uppercase text-slate-400">Critical SKUs</p>
                      <p className="mt-1 font-mono text-lg font-semibold text-rose-400">
                        {detailData.summary?.critical_count ?? 0}
                      </p>
                    </div>
                  </div>

                  <div>
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Medicine Inventory Breakdown ({detailData.items?.length || 0})
                    </h4>
                    {detailData.items?.length ? (
                      <div className="overflow-x-auto rounded-xl border border-slate-800">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-navy-800/90 text-slate-400">
                            <tr>
                              <th scope="col" className="px-3 py-2.5">Medicine</th>
                              <th scope="col" className="px-3 py-2.5">Available</th>
                              <th scope="col" className="px-3 py-2.5">Safety</th>
                              <th scope="col" className="px-3 py-2.5">Daily Burn</th>
                              <th scope="col" className="px-3 py-2.5">Days Left</th>
                              <th scope="col" className="px-3 py-2.5">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800/60">
                            {detailData.items.map((item) => (
                              <tr key={item.id}>
                                <td className="px-3 py-2.5">
                                  <div className="font-medium text-slate-100">{item.medicine_name}</div>
                                  <div className="font-mono text-[10px] text-slate-400">{item.medicine_sku}</div>
                                </td>
                                <td className="px-3 py-2.5 font-mono text-slate-200">
                                  {item.available_quantity} {item.unit}
                                </td>
                                <td className="px-3 py-2.5 font-mono text-slate-400">{item.safety_stock}</td>
                                <td className="px-3 py-2.5 font-mono text-slate-300">
                                  {item.avg_daily_consumption}/d
                                </td>
                                <td className="px-3 py-2.5 font-mono text-slate-200">
                                  {item.days_of_inventory_remaining !== null &&
                                  item.days_of_inventory_remaining !== undefined
                                    ? `${item.days_of_inventory_remaining}d`
                                    : '—'}
                                </td>
                                <td className="px-3 py-2.5">
                                  <RiskBadge level={item.stock_status} />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="rounded-lg border border-slate-800 bg-navy-800/60 p-4 text-xs text-slate-400">
                        No inventory records found for this facility.
                      </p>
                    )}
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
