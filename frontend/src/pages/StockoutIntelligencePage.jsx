import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Cpu,
  Eye,
  RefreshCw,
  ShieldAlert,
  X,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { facilitiesApi } from '../api/facilitiesApi'
import { inventoryApi } from '../api/inventoryApi'
import { predictionsApi } from '../api/predictionsApi'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'
import RiskBadge from '../components/common/RiskBadge'

const PAGE_SIZE = 15

export default function StockoutIntelligencePage() {
  const requestSeqRef = useRef(0)
  const drawerSeqRef = useRef(0)

  const [horizonDays, setHorizonDays] = useState(14)
  const [overview, setOverview] = useState(null)
  const [predictions, setPredictions] = useState([])
  const [modelPerf, setModelPerf] = useState(null)
  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])

  const [search, setSearch] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')
  const [medicineFilter, setMedicineFilter] = useState('')
  const [riskFilter, setRiskFilter] = useState('all')
  const [page, setPage] = useState(1)

  const [selectedPair, setSelectedPair] = useState(null)
  const [pairForecast, setPairForecast] = useState(null)
  const [drawerLoading, setDrawerLoading] = useState(false)
  const [drawerError, setDrawerError] = useState('')

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')
    try {
      const [ovRes, listRes, perfRes, facRes, medRes] = await Promise.all([
        predictionsApi.getOverview({ horizon_days: horizonDays }),
        predictionsApi.list({ horizon_days: horizonDays, only_latest: true, page: 1, page_size: 200 }),
        predictionsApi.getModelPerformance().catch(() => null),
        facilitiesApi.list({ page: 1, page_size: 100 }),
        inventoryApi.listMedicines({ page: 1, page_size: 100 }),
      ])
      if (seq !== requestSeqRef.current) return
      setOverview(ovRes)
      setPredictions(listRes?.items || [])
      setModelPerf(perfRes)
      setFacilities(facRes?.items || [])
      setMedicines(medRes?.items || [])
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Unable to load stockout predictions.')
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [horizonDays])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    setPage(1)
  }, [horizonDays, search, facilityFilter, medicineFilter, riskFilter])

  const openPairDrawer = useCallback(async (pred) => {
    const seq = ++drawerSeqRef.current
    setSelectedPair(pred)
    setPairForecast(null)
    setDrawerError('')
    setDrawerLoading(true)
    try {
      const res = await predictionsApi.getPairForecast(pred.facility_id, pred.medicine_id)
      if (seq !== drawerSeqRef.current) return
      setPairForecast(res)
    } catch (err) {
      if (seq !== drawerSeqRef.current) return
      setDrawerError(err?.message || 'Unable to load multi-horizon forecast details.')
    } finally {
      if (seq === drawerSeqRef.current) setDrawerLoading(false)
    }
  }, [])

  const closeDrawer = useCallback(() => {
    drawerSeqRef.current += 1
    setSelectedPair(null)
    setPairForecast(null)
    setDrawerError('')
    setDrawerLoading(false)
  }, [])

  useEffect(() => {
    if (!selectedPair) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') closeDrawer()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedPair, closeDrawer])

  const filteredPredictions = useMemo(() => {
    const q = search.trim().toLowerCase()
    return predictions.filter((p) => {
      if (facilityFilter && p.facility_id !== facilityFilter) return false
      if (medicineFilter && p.medicine_id !== medicineFilter) return false
      if (riskFilter !== 'all' && p.risk_level !== riskFilter) return false
      if (q) {
        const hay = `${p.facility_name || ''} ${p.facility_code || ''} ${p.medicine_name || ''} ${p.medicine_sku || ''} ${p.model_name || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [predictions, search, facilityFilter, medicineFilter, riskFilter])

  const totalPages = Math.max(1, Math.ceil(filteredPredictions.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedPredictions = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE
    return filteredPredictions.slice(start, start + PAGE_SIZE)
  }, [filteredPredictions, safePage])

  const riskChartData = useMemo(() => {
    if (!overview) return []
    return [
      { level: 'Critical', count: overview.critical_count || 0 },
      { level: 'High', count: overview.high_count || 0 },
      { level: 'Watch', count: overview.watch_count || 0 },
      { level: 'Healthy', count: overview.healthy_count || 0 },
    ]
  }, [overview])

  const hasFilters = Boolean(search || facilityFilter || medicineFilter || riskFilter !== 'all')

  const resetFilters = () => {
    setSearch('')
    setFacilityFilter('')
    setMedicineFilter('')
    setRiskFilter('all')
    setPage(1)
  }

  const activeHorizonForecast = useMemo(() => {
    if (!pairForecast?.forecasts_by_horizon) return null
    return (
      pairForecast.forecasts_by_horizon[String(horizonDays)] ||
      Object.values(pairForecast.forecasts_by_horizon)[0] ||
      null
    )
  }, [pairForecast, horizonDays])

  return (
    <div className="space-y-6">
      <PageHeader
        title="Predictive Stockout Intelligence"
        subtitle="Persisted 7-, 14-, and 30-day ML demand forecasts, risk drivers, and validation metrics."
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
          SIMULATED DEMO DATA — Read-only ML forecast explorer.
        </span>
        <span className="text-slate-300">
          {overview?.disclaimer ||
            'Simulated ML demand forecasts and stockout risk estimates; not a guaranteed event or clinical decision.'}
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

      <section aria-label="Stockout KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title={`Predictions (${horizonDays}d)`}
          value={overview?.total_predictions ?? 0}
          hint="Authorized facility × medicine pairs"
          accent="blue"
          icon={Activity}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Critical / High Risk"
          value={(overview?.critical_count || 0) + (overview?.high_count || 0)}
          hint={`${overview?.critical_count || 0} critical • ${overview?.high_count || 0} high`}
          accent={(overview?.critical_count || 0) > 0 ? 'red' : 'green'}
          icon={AlertTriangle}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Lead-Time / Safety Breach"
          value={`${overview?.lead_time_risk_count || 0} / ${overview?.safety_stock_breach_count || 0}`}
          hint="Lead-time risk / below safety stock"
          accent="amber"
          icon={ShieldAlert}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Avg Confidence Indicator"
          value={
            overview?.average_confidence_score !== undefined
              ? `${Math.round(overview.average_confidence_score * 100)}%`
              : '—'
          }
          hint="Uncalibrated model reliability"
          accent="cyan"
          icon={Cpu}
          loading={loading}
          error={Boolean(error)}
          badge="SIMULATED"
        />
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Risk Distribution ({horizonDays}-Day Horizon)
            </h3>
            <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              SIMULATED
            </span>
          </div>
          {loading ? (
            <div className="h-52 animate-pulse rounded-lg bg-slate-800/70" />
          ) : (
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={riskChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="level" stroke="#94a3b8" fontSize={12} />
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
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-cyan-400" />
              <h3 className="text-sm font-semibold text-white">Model Performance (SIMULATED)</h3>
            </div>
            <span className="font-mono text-[11px] text-slate-400">
              {modelPerf?.total_models ?? 0} trained models
            </span>
          </div>
          <p className="mb-4 text-xs text-slate-400">
            Reported MAE, RMSE, and WAPE metrics are computed on SIMULATED historical data and are
            not real-world clinical performance guarantees.
          </p>

          {loading ? (
            <div className="h-36 animate-pulse rounded-lg bg-slate-800/70" />
          ) : modelPerf ? (
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-3 text-xs">
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
                  <p className="text-[11px] uppercase text-slate-400">Val MAE</p>
                  <p className="mt-1 font-mono text-base font-semibold text-cyan-300">
                    {modelPerf.average_validation_metrics?.mae ?? '—'}
                  </p>
                  <p className="mt-1 text-[10px] text-slate-500">Mean abs daily error (units)</p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
                  <p className="text-[11px] uppercase text-slate-400">Val RMSE</p>
                  <p className="mt-1 font-mono text-base font-semibold text-white">
                    {modelPerf.average_validation_metrics?.rmse ?? '—'}
                  </p>
                  <p className="mt-1 text-[10px] text-slate-500">Penalizes large demand spikes</p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3">
                  <p className="text-[11px] uppercase text-slate-400">Val WAPE</p>
                  <p className="mt-1 font-mono text-base font-semibold text-emerald-300">
                    {modelPerf.average_validation_metrics?.wape !== undefined
                      ? `${(Number(modelPerf.average_validation_metrics.wape) * 100).toFixed(1)}%`
                      : '—'}
                  </p>
                  <p className="mt-1 text-[10px] text-slate-500">Weighted abs % error</p>
                </div>
              </div>

              {modelPerf.model_selection_counts &&
                Object.keys(modelPerf.model_selection_counts).length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(modelPerf.model_selection_counts).map(([name, count]) => (
                      <span
                        key={name}
                        className="rounded-full border border-slate-700 bg-navy-900 px-2.5 py-1 font-mono text-[11px] text-slate-300"
                      >
                        {name}: {count}
                      </span>
                    ))}
                  </div>
                )}
            </div>
          ) : (
            <p className="text-xs text-slate-400">Model performance metrics unavailable.</p>
          )}
        </div>
      </section>

      <section
        aria-label="Forecast Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-6"
      >
        <div>
          <label htmlFor="pred-horizon" className="block text-[11px] font-medium uppercase text-slate-400">
            Forecast Horizon
          </label>
          <select
            id="pred-horizon"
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
          <label htmlFor="pred-search" className="block text-[11px] font-medium uppercase text-slate-400">
            Search
          </label>
          <input
            id="pred-search"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Facility, medicine, model..."
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor="pred-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="pred-facility"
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
          <label htmlFor="pred-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="pred-medicine"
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
          <label htmlFor="pred-risk" className="block text-[11px] font-medium uppercase text-slate-400">
            Risk Level
          </label>
          <select
            id="pred-risk"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All risks</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="watch">Watch</option>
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
            Forecast Explorer — {horizonDays}d ({filteredPredictions.length})
          </h3>
          <span className="rounded border border-slate-700 bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
            SIMULATED
          </span>
        </div>

        {loading ? (
          <div className="space-y-3" aria-label="Loading stockout predictions">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="h-11 animate-pulse rounded-lg bg-slate-800/70" />
            ))}
          </div>
        ) : pagedPredictions.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-navy-900/60 p-8 text-center">
            <p className="text-sm text-slate-400">
              {predictions.length === 0
                ? 'No persisted stockout predictions found.'
                : 'No predictions match your selected filters.'}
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
                  <th scope="col" className="py-2.5 pr-4">Medicine</th>
                  <th scope="col" className="py-2.5 pr-4">Available Stock</th>
                  <th scope="col" className="py-2.5 pr-4">Predicted Demand ({horizonDays}d)</th>
                  <th scope="col" className="py-2.5 pr-4">Risk Level</th>
                  <th scope="col" className="py-2.5 pr-4">Forecast Date</th>
                  <th scope="col" className="py-2.5 pr-4">Model</th>
                  <th scope="col" className="py-2.5 text-right">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {pagedPredictions.map((pred) => (
                  <tr key={pred.id} className="hover:bg-navy-900/50">
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{pred.facility_name}</div>
                      <div className="font-mono text-[11px] text-slate-400">{pred.facility_code}</div>
                    </td>
                    <td className="py-3 pr-4">
                      <div className="font-medium text-slate-100">{pred.medicine_name}</div>
                      <div className="font-mono text-[11px] text-cyan-400">{pred.medicine_sku}</div>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      {pred.available_stock} {pred.unit}
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-200">
                      <div>{Math.round(pred.total_predicted_demand)} {pred.unit}</div>
                      <div className="text-[10px] text-slate-400">{pred.predicted_daily_demand}/d</div>
                    </td>
                    <td className="py-3 pr-4">
                      <div className="flex items-center gap-2">
                        <RiskBadge level={pred.risk_level} />
                        <span className="font-mono text-[11px] text-slate-400">
                          {Math.round(pred.risk_score)}
                        </span>
                      </div>
                    </td>
                    <td className="py-3 pr-4 font-mono text-slate-300">{pred.run_date}</td>
                    <td className="py-3 pr-4 font-mono text-[11px] text-slate-400">{pred.model_name}</td>
                    <td className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => openPairDrawer(pred)}
                        aria-label={`Inspect forecast ${pred.facility_code} ${pred.medicine_sku}`}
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

        {filteredPredictions.length > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
            <span>
              Page {safePage} of {totalPages} ({filteredPredictions.length} predictions)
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

      {selectedPair && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/65"
          role="dialog"
          aria-modal="true"
          aria-label="Pair forecast detail drawer"
        >
          <div className="flex h-full w-full max-w-2xl flex-col border-l border-slate-800 bg-navy-900 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-800 px-6 py-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-cyan-400">
                    {selectedPair.facility_code} • {selectedPair.medicine_sku}
                  </span>
                  <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                    SIMULATED
                  </span>
                </div>
                <h3 className="mt-1 text-lg font-semibold text-white">
                  {selectedPair.medicine_name} at {selectedPair.facility_name}
                </h3>
              </div>
              <button
                type="button"
                onClick={closeDrawer}
                aria-label="Close forecast drawer"
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-6 text-xs">
              {drawerLoading ? (
                <div className="space-y-3" aria-label="Loading pair forecast">
                  <div className="h-24 animate-pulse rounded-xl bg-slate-800/70" />
                  <div className="h-48 animate-pulse rounded-xl bg-slate-800/70" />
                </div>
              ) : drawerError ? (
                <div
                  role="alert"
                  className="flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-rose-200"
                >
                  <span>{drawerError}</span>
                  <button
                    type="button"
                    onClick={() => openPairDrawer(selectedPair)}
                    className="rounded-lg border border-rose-400/50 px-3 py-1 font-semibold hover:bg-rose-500/20"
                  >
                    Retry
                  </button>
                </div>
              ) : pairForecast ? (
                <>
                  <div className="grid grid-cols-3 gap-3">
                    {['7', '14', '30'].map((h) => {
                      const f = pairForecast.forecasts_by_horizon?.[h]
                      if (!f) return null
                      return (
                        <div key={h} className="rounded-xl border border-slate-800 bg-navy-800/80 p-3">
                          <div className="flex items-center justify-between">
                            <span className="font-mono text-slate-400">{h}-Day</span>
                            <RiskBadge level={f.risk_level} />
                          </div>
                          <p className="mt-2 font-mono text-base font-semibold text-white">
                            {Math.round(f.total_predicted_demand)} {f.unit}
                          </p>
                          <p className="text-[11px] text-slate-400">
                            Risk score {Math.round(f.risk_score)}
                          </p>
                        </div>
                      )
                    })}
                  </div>

                  {activeHorizonForecast?.forecast_series?.length > 0 && (
                    <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-4">
                      <h4 className="mb-3 font-semibold text-white">
                        Daily Forecast Series ({activeHorizonForecast.forecast_horizon_days}d)
                      </h4>
                      <div className="h-44 w-full">
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart data={activeHorizonForecast.forecast_series}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                            <XAxis dataKey="date" stroke="#94a3b8" fontSize={10} />
                            <YAxis stroke="#94a3b8" fontSize={10} />
                            <Tooltip
                              contentStyle={{
                                backgroundColor: '#0f172a',
                                borderColor: '#334155',
                                fontSize: '12px',
                              }}
                            />
                            <Line type="monotone" dataKey="predicted_units" stroke="#22d3ee" strokeWidth={2} dot={false} />
                            <Line type="monotone" dataKey="upper_bound" stroke="#64748b" strokeDasharray="3 3" dot={false} />
                            <Line type="monotone" dataKey="lower_bound" stroke="#64748b" strokeDasharray="3 3" dot={false} />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    </div>
                  )}

                  {activeHorizonForecast && (
                    <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4">
                      <div>
                        <p className="text-[11px] uppercase text-slate-400">Explanation</p>
                        <p className="mt-1 text-slate-200">{activeHorizonForecast.explanation}</p>
                      </div>
                      {activeHorizonForecast.drivers?.length > 0 && (
                        <div>
                          <p className="text-[11px] uppercase text-slate-400">Risk Drivers</p>
                          <ul className="mt-1 list-disc space-y-1 pl-4 text-slate-300">
                            {activeHorizonForecast.drivers.map((d, i) => (
                              <li key={i}>{d}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {activeHorizonForecast.recommended_action && (
                        <div>
                          <p className="text-[11px] uppercase text-slate-400">Recommended Action (Advisory)</p>
                          <p className="mt-1 text-cyan-200">{activeHorizonForecast.recommended_action}</p>
                        </div>
                      )}
                    </div>
                  )}
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
