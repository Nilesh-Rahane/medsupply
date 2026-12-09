import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Boxes,
  Building2,
  Clock,
  PackageCheck,
  Pill,
  RefreshCw,
  ShoppingCart,
} from 'lucide-react'
import { dashboardApi } from '../api/dashboardApi'
import DemandChart from '../components/charts/DemandChart'
import MetricCard from '../components/common/MetricCard'
import PageHeader from '../components/common/PageHeader'
import {
  ExpiryIntelligenceSection,
  ProcurementSection,
  RedistributionSection,
  StockoutRiskSection,
  SurplusComparisonSection,
} from '../components/dashboard/DashboardSections'
import { useAuth } from '../context/AuthContext'

export default function DashboardPage() {
  const { user } = useAuth()
  const requestSeqRef = useRef(0)

  const [facilityId, setFacilityId] = useState('')
  const [medicineId, setMedicineId] = useState('')
  const [riskFilter, setRiskFilter] = useState('all')
  const [horizonDays, setHorizonDays] = useState(14)
  const [expiryDays, setExpiryDays] = useState('all')

  const [facilities, setFacilities] = useState([])
  const [medicines, setMedicines] = useState([])
  const [analyticsOverview, setAnalyticsOverview] = useState(null)
  const [inventoryItems, setInventoryItems] = useState([])
  const [consumptionTrends, setConsumptionTrends] = useState([])
  const [expiryOverview, setExpiryOverview] = useState(null)
  const [expiryBatches, setExpiryBatches] = useState([])
  const [surplusOverview, setSurplusOverview] = useState(null)
  const [surplusItems, setSurplusItems] = useState([])
  const [redistributionSummary, setRedistributionSummary] = useState(null)
  const [redistributionList, setRedistributionList] = useState([])
  const [procurementSummary, setProcurementSummary] = useState(null)
  const [procurementList, setProcurementList] = useState([])
  const [predictionOverview, setPredictionOverview] = useState(null)
  const [pairForecast, setPairForecast] = useState(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadDashboard = useCallback(async () => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    setError('')

    try {
      const invParams = {
        page: 1,
        page_size: 50,
        ...(facilityId ? { facility_id: facilityId } : {}),
        ...(medicineId ? { medicine_id: medicineId } : {}),
      }
      const batchParams = {
        page: 1,
        page_size: 50,
        ...(facilityId ? { facility_id: facilityId } : {}),
        ...(medicineId ? { medicine_id: medicineId } : {}),
      }
      const consParams = {
        ...(facilityId ? { facility_id: facilityId } : {}),
        ...(medicineId ? { medicine_id: medicineId } : {}),
      }

      const [
        facRes,
        medRes,
        anaOvRes,
        anaInvRes,
        consRes,
        expOvRes,
        expBatchRes,
        surOvRes,
        surFacRes,
        redSumRes,
        redRecRes,
        procSumRes,
        procRecRes,
        predOvRes,
        pairFcRes,
      ] = await Promise.all([
        dashboardApi.getFacilities(),
        dashboardApi.getMedicines(),
        dashboardApi.getAnalyticsOverview(),
        dashboardApi.getAnalyticsInventory(invParams),
        dashboardApi.getConsumptionAnalytics(consParams),
        dashboardApi.getExpiryOverview(),
        dashboardApi.getExpiryBatches(batchParams),
        dashboardApi.getSurplusOverview(),
        dashboardApi.getSurplusFacilities({ page: 1, page_size: 50 }),
        dashboardApi.getRedistributionSummary(),
        dashboardApi.getRedistributionRecommendations({ page: 1, page_size: 20 }),
        dashboardApi.getProcurementSummary(),
        dashboardApi.getProcurementRecommendations({ page: 1, page_size: 20 }),
        dashboardApi.getPredictionsOverview(horizonDays),
        facilityId && medicineId
          ? dashboardApi.getPairForecast(facilityId, medicineId)
          : Promise.resolve(null),
      ])

      if (seq !== requestSeqRef.current) return

      const allowedIds = Array.isArray(user?.allowed_facility_ids) ? user.allowed_facility_ids : []
      const rawFacilities = facRes?.items || []
      const scopedFacilities =
        allowedIds.length > 0 ? rawFacilities.filter((f) => allowedIds.includes(f.id)) : rawFacilities

      setFacilities(scopedFacilities)
      setMedicines(medRes?.items || [])
      setAnalyticsOverview(anaOvRes || null)
      setInventoryItems(anaInvRes?.items || [])
      setConsumptionTrends(consRes?.trends || [])
      setExpiryOverview(expOvRes || null)
      setExpiryBatches(expBatchRes?.items || [])
      setSurplusOverview(surOvRes || null)
      setSurplusItems(surFacRes?.items || [])
      setRedistributionSummary(redSumRes || null)
      setRedistributionList(redRecRes?.items || [])
      setProcurementSummary(procSumRes || null)
      setProcurementList(procRecRes?.items || [])
      setPredictionOverview(predOvRes || null)
      setPairForecast(pairFcRes || null)
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      setError(err?.message || 'Failed to load operational intelligence data.')
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false)
      }
    }
  }, [facilityId, medicineId, horizonDays, user?.allowed_facility_ids])

  useEffect(() => {
    loadDashboard()
  }, [loadDashboard])

  const handleResetFilters = () => {
    setFacilityId('')
    setMedicineId('')
    setRiskFilter('all')
    setHorizonDays(14)
    setExpiryDays('all')
  }

  const selectedFacilityName =
    facilities.find((f) => f.id === facilityId)?.name || 'All Authorized Facilities'
  const selectedMedicineName = medicines.find((m) => m.id === medicineId)?.name || 'All Medicines'

  const nearExpiry30Count = expiryOverview?.expiring_within_30_days?.batch_count ?? 0
  const nearExpiry30Units = expiryOverview?.expiring_within_30_days?.available_units ?? 0

  return (
    <div className="space-y-6">
      <PageHeader
        title="Executive Dashboard"
        subtitle="Read-only operational intelligence across inventory health, stockout risk, expiry, surplus, redistribution, and procurement."
        actions={
          <button
            type="button"
            onClick={loadDashboard}
            disabled={loading}
            aria-label="Refresh dashboard data"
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
        <span className="font-semibold">SIMULATED DEMO DATA — Not live hospital inventory.</span>
        <span className="text-emerald-300/80">
          Read-only decision support; no clinical diagnosis or automated execution.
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
            onClick={loadDashboard}
            className="rounded-lg border border-rose-400/40 bg-rose-500/20 px-3 py-1 font-medium text-rose-100 hover:bg-rose-500/30"
          >
            Retry
          </button>
        </div>
      )}

      {/* Read-Only Filter Bar */}
      <section
        aria-label="Dashboard Filters"
        className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-6"
      >
        <div>
          <label htmlFor="filter-facility" className="block text-[11px] font-medium uppercase text-slate-400">
            Facility
          </label>
          <select
            id="filter-facility"
            value={facilityId}
            onChange={(e) => setFacilityId(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Facilities</option>
            {facilities.map((f) => (
              <option key={f.id} value={f.id}>
                {f.code} — {f.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="filter-medicine" className="block text-[11px] font-medium uppercase text-slate-400">
            Medicine
          </label>
          <select
            id="filter-medicine"
            value={medicineId}
            onChange={(e) => setMedicineId(e.target.value)}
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

        <div>
          <label htmlFor="filter-risk" className="block text-[11px] font-medium uppercase text-slate-400">
            Risk Level
          </label>
          <select
            id="filter-risk"
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All Risk Levels</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="watch">Watch</option>
            <option value="healthy">Healthy</option>
          </select>
        </div>

        <div>
          <label htmlFor="filter-horizon" className="block text-[11px] font-medium uppercase text-slate-400">
            Forecast Horizon
          </label>
          <select
            id="filter-horizon"
            value={horizonDays}
            onChange={(e) => setHorizonDays(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value={7}>7 Days</option>
            <option value={14}>14 Days</option>
            <option value={30}>30 Days</option>
          </select>
        </div>

        <div>
          <label htmlFor="filter-expiry" className="block text-[11px] font-medium uppercase text-slate-400">
            Expiry Range
          </label>
          <select
            id="filter-expiry"
            value={expiryDays}
            onChange={(e) => setExpiryDays(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-navy-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="all">All Batches</option>
            <option value="7">≤ 7 Days</option>
            <option value="30">≤ 30 Days</option>
            <option value="60">≤ 60 Days</option>
            <option value="90">≤ 90 Days</option>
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

      {/* 8 Executive KPI Cards */}
      <section aria-label="Executive KPIs" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="Total Facilities"
          value={analyticsOverview?.total_facilities ?? '—'}
          hint="Active network sites"
          accent="blue"
          icon={Building2}
          loading={loading}
          error={Boolean(error && !analyticsOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Medicines"
          value={analyticsOverview?.total_medicines_tracked ?? '—'}
          hint="Essential SKUs tracked"
          accent="cyan"
          icon={Pill}
          loading={loading}
          error={Boolean(error && !analyticsOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Inventory Records"
          value={analyticsOverview?.total_inventory_records ?? '—'}
          hint="Facility-medicine pairs"
          accent="blue"
          icon={Boxes}
          loading={loading}
          error={Boolean(error && !analyticsOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Total Available Units"
          value={analyticsOverview?.total_available_units?.toLocaleString() ?? '—'}
          hint="On-hand minus reserved"
          accent="green"
          icon={PackageCheck}
          loading={loading}
          error={Boolean(error && !analyticsOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Critical Stockout Records"
          value={analyticsOverview?.status_distribution?.critical ?? '—'}
          hint="Below 3-day buffer"
          accent="red"
          icon={AlertTriangle}
          loading={loading}
          error={Boolean(error && !analyticsOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Near-Expiry Batches"
          value={nearExpiry30Count}
          hint={`${nearExpiry30Units.toLocaleString()} units expiring ≤30d`}
          accent="amber"
          icon={Clock}
          loading={loading}
          error={Boolean(error && !expiryOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Transferable Surplus Units"
          value={surplusOverview?.total_transferable_surplus_units?.toLocaleString() ?? '—'}
          hint="Above safety + 14d demand"
          accent="cyan"
          icon={Activity}
          loading={loading}
          error={Boolean(error && !surplusOverview)}
          badge="SIMULATED"
        />
        <MetricCard
          title="Procurement Recommendations"
          value={procurementSummary?.total_recommendations ?? '—'}
          hint="Pending/simulated orders"
          accent="amber"
          icon={ShoppingCart}
          loading={loading}
          error={Boolean(error && !procurementSummary)}
          badge="SIMULATED"
        />
      </section>

      <StockoutRiskSection
        analyticsOverview={analyticsOverview}
        inventoryItems={inventoryItems}
        predictionOverview={predictionOverview}
        horizonDays={horizonDays}
        riskFilter={riskFilter}
        loading={loading}
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <DemandChart
          consumptionTrends={consumptionTrends}
          pairForecast={pairForecast}
          horizonDays={horizonDays}
          loading={loading}
          selectedFacilityName={selectedFacilityName}
          selectedMedicineName={selectedMedicineName}
        />
        <SurplusComparisonSection
          surplusOverview={surplusOverview}
          surplusItems={surplusItems}
          analyticsOverview={analyticsOverview}
          loading={loading}
        />
      </div>

      <ExpiryIntelligenceSection
        expiryOverview={expiryOverview}
        expiryBatches={expiryBatches}
        expiryDays={expiryDays}
        loading={loading}
      />

      <RedistributionSection
        redistributionSummary={redistributionSummary}
        recommendations={redistributionList}
      />

      <ProcurementSection
        procurementSummary={procurementSummary}
        orders={procurementList}
        facilityNamesById={Object.fromEntries(facilities.map((f) => [f.id, f.name]))}
        medicineNamesById={Object.fromEntries(medicines.map((m) => [m.id, m.name]))}
      />
    </div>
  )
}
