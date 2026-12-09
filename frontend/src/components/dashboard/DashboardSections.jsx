import { Link } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import RiskBadge from '../common/RiskBadge'

function SectionHeader({ title, subtitle, badge = 'SIMULATED DATA' }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-base font-semibold text-white">{title}</h2>
        {subtitle && <p className="text-xs text-slate-400">{subtitle}</p>}
      </div>
      <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
        {badge}
      </span>
    </div>
  )
}

export function StockoutRiskSection({
  analyticsOverview,
  inventoryItems = [],
  predictionOverview,
  horizonDays = 14,
  riskFilter = 'all',
  loading = false,
}) {
  const dist = analyticsOverview?.status_distribution || {
    critical: 0,
    high: 0,
    watch: 0,
    healthy: 0,
  }

  const facilityChartData = (analyticsOverview?.facility_summaries || []).map((f) => ({
    name: f.facility_code || f.facility_name,
    critical: f.critical_count ?? 0,
    high: f.high_count ?? 0,
    watch: f.watch_count ?? 0,
    healthy: f.healthy_count ?? 0,
  }))

  const filteredItems = inventoryItems.filter((item) =>
    riskFilter === 'all' ? true : item.stock_status === riskFilter
  )

  return (
    <section
      aria-label="Stockout Risk Intelligence"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <SectionHeader
        title="Stockout Risk Intelligence"
        subtitle={`Deterministic inventory risk & ${horizonDays}-day forecast indicators (confidence is uncalibrated, not a probability)`}
      />

      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3">
          <p className="text-[11px] uppercase text-rose-300">Critical (&lt;3d)</p>
          <p className="mt-1 font-mono text-xl font-semibold text-rose-400">{loading ? '…' : dist.critical}</p>
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="text-[11px] uppercase text-amber-300">High Risk (3–7d)</p>
          <p className="mt-1 font-mono text-xl font-semibold text-amber-400">{loading ? '…' : dist.high}</p>
        </div>
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-3">
          <p className="text-[11px] uppercase text-cyan-300">Watch (7–14d)</p>
          <p className="mt-1 font-mono text-xl font-semibold text-cyan-400">{loading ? '…' : dist.watch}</p>
        </div>
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3">
          <p className="text-[11px] uppercase text-emerald-300">Healthy (&gt;14d)</p>
          <p className="mt-1 font-mono text-xl font-semibold text-emerald-400">{loading ? '…' : dist.healthy}</p>
        </div>
      </div>

      {predictionOverview && (
        <p className="mb-4 text-xs text-slate-400">
          Persisted ML Forecasts ({predictionOverview.horizon_days}d):{' '}
          <span className="font-mono text-slate-200">{predictionOverview.total_predictions}</span> evaluated • Avg
          reliability score (uncalibrated):{' '}
          <span className="font-mono text-slate-200">{predictionOverview.average_confidence_score}</span>
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Facility-Wise Risk Distribution
          </h3>
          {facilityChartData.length === 0 ? (
            <div className="flex h-60 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
              No facility risk distribution available.
            </div>
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={facilityChartData} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="name" tick={{ fill: '#94a3b8', fontSize: 11 }} />
                  <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#334155',
                      color: '#f1f5f9',
                      fontSize: '12px',
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: '11px' }} />
                  <Bar dataKey="critical" stackId="a" name="Critical" fill="#fb7185" />
                  <Bar dataKey="high" stackId="a" name="High" fill="#fbbf24" />
                  <Bar dataKey="watch" stackId="a" name="Watch" fill="#22d3ee" />
                  <Bar dataKey="healthy" stackId="a" name="Healthy" fill="#34d399" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="overflow-x-auto">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Medicine-Wise Inventory Risk
          </h3>
          {filteredItems.length === 0 ? (
            <div className="flex h-60 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
              No inventory records match the selected filters.
            </div>
          ) : (
            <table className="min-w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Facility</th>
                  <th className="py-2 pr-3">Medicine</th>
                  <th className="py-2 pr-3 text-right">Avail</th>
                  <th className="py-2 pr-3 text-right">Safety</th>
                  <th className="py-2 pr-3 text-right">Days Left</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {filteredItems.slice(0, 8).map((row) => (
                  <tr key={row.id || `${row.facility_id}-${row.medicine_id}`}>
                    <td className="py-2 pr-3 text-slate-200">{row.facility_code || row.facility_name}</td>
                    <td className="py-2 pr-3 text-slate-300">{row.medicine_name}</td>
                    <td className="py-2 pr-3 text-right font-mono text-slate-200">{row.quantity_available}</td>
                    <td className="py-2 pr-3 text-right font-mono text-slate-400">{row.safety_stock}</td>
                    <td className="py-2 pr-3 text-right font-mono text-slate-200">
                      {row.days_of_inventory_remaining ?? '—'}
                    </td>
                    <td className="py-2">
                      <RiskBadge level={row.stock_status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </section>
  )
}

export function ExpiryIntelligenceSection({
  expiryOverview,
  expiryBatches = [],
  expiryDays = 'all',
  loading = false,
}) {
  const filteredBatches =
    expiryDays === 'all'
      ? expiryBatches
      : expiryBatches.filter((b) => (b.days_until_expiry ?? 9999) <= Number(expiryDays))

  const w7 = expiryOverview?.expiring_within_7_days || { batch_count: 0, available_units: 0 }
  const w30 = expiryOverview?.expiring_within_30_days || { batch_count: 0, available_units: 0, estimated_value: 0 }
  const w60 = expiryOverview?.expiring_within_60_days || { batch_count: 0, available_units: 0 }

  return (
    <section
      aria-label="Expiry Intelligence"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <SectionHeader
        title="Expiry Intelligence (FEFO)"
        subtitle="First-Expiry, First-Out monitoring across active batches (read-only)"
      />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Total Batches</p>
          <p className="mt-1 font-mono text-lg font-semibold text-white">
            {loading ? '…' : expiryOverview?.total_batches_analyzed ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3">
          <p className="text-[11px] uppercase text-rose-300">Expired</p>
          <p className="mt-1 font-mono text-lg font-semibold text-rose-400">
            {loading ? '…' : expiryOverview?.expired_batches_count ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="text-[11px] uppercase text-amber-300">≤7 Days</p>
          <p className="mt-1 font-mono text-lg font-semibold text-amber-400">
            {loading ? '…' : `${w7.batch_count} (${w7.available_units}u)`}
          </p>
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="text-[11px] uppercase text-amber-300">≤30 Days</p>
          <p className="mt-1 font-mono text-lg font-semibold text-amber-300">
            {loading ? '…' : `${w30.batch_count} (${w30.available_units}u)`}
          </p>
        </div>
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-3">
          <p className="text-[11px] uppercase text-cyan-300">≤60 Days / Risk $</p>
          <p className="mt-1 font-mono text-lg font-semibold text-cyan-300">
            {loading ? '…' : `${w60.batch_count} / $${Number(w30.estimated_value ?? 0).toLocaleString()}`}
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        {filteredBatches.length === 0 ? (
          <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
            No batches match the selected expiry window.
          </div>
        ) : (
          <table className="min-w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2 pr-3">Batch</th>
                <th className="py-2 pr-3">Facility</th>
                <th className="py-2 pr-3">Medicine</th>
                <th className="py-2 pr-3 text-right">Avail</th>
                <th className="py-2 pr-3">Expiry Date</th>
                <th className="py-2 pr-3 text-right">Days Left</th>
                <th className="py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {filteredBatches.slice(0, 8).map((b) => (
                <tr key={b.batch_id || b.batch_number}>
                  <td className="py-2 pr-3 font-mono text-slate-200">{b.batch_number}</td>
                  <td className="py-2 pr-3 text-slate-300">{b.facility_name}</td>
                  <td className="py-2 pr-3 text-slate-300">{b.medicine_name}</td>
                  <td className="py-2 pr-3 text-right font-mono text-slate-200">{b.available_quantity}</td>
                  <td className="py-2 pr-3 font-mono text-slate-400">{String(b.expiry_date).slice(0, 10)}</td>
                  <td className="py-2 pr-3 text-right font-mono text-slate-200">{b.days_until_expiry}</td>
                  <td className="py-2">
                    <RiskBadge level={b.expiry_status === 'warning' ? 'high' : b.expiry_status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  )
}

export function SurplusComparisonSection({
  surplusOverview,
  surplusItems = [],
  analyticsOverview,
  loading = false,
}) {
  const surplusByFacility = {}
  for (const item of surplusItems) {
    const key = item.facility_code || item.facility_name || item.facility_id
    surplusByFacility[key] = (surplusByFacility[key] || 0) + (item.transferable_surplus_units ?? 0)
  }

  const comparisonData = (analyticsOverview?.facility_summaries || []).map((f) => {
    const key = f.facility_code || f.facility_name || f.facility_id
    return {
      name: f.facility_code || f.facility_name,
      surplusUnits: surplusByFacility[key] ?? 0,
      criticalSkus: f.critical_count ?? 0,
    }
  })

  return (
    <section
      aria-label="Surplus and Shortage Comparison"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <SectionHeader
        title="Surplus vs. Shortage Comparison"
        subtitle="Backend SurplusDetectionService indicators (safety stock protected)"
      />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Surplus Facilities</p>
          <p className="mt-1 font-mono text-lg font-semibold text-emerald-400">
            {loading ? '…' : surplusOverview?.facilities_with_surplus_count ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Critical Facilities</p>
          <p className="mt-1 font-mono text-lg font-semibold text-rose-400">
            {loading ? '…' : analyticsOverview?.critical_facilities?.length ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Transferable Surplus</p>
          <p className="mt-1 font-mono text-lg font-semibold text-cyan-400">
            {loading ? '…' : surplusOverview?.total_transferable_surplus_units ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Near-Expiry Surplus</p>
          <p className="mt-1 font-mono text-lg font-semibold text-amber-400">
            {loading ? '…' : surplusOverview?.total_near_expiry_surplus_units ?? 0}
          </p>
        </div>
      </div>

      {comparisonData.length === 0 ? (
        <div className="flex h-56 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
          No facility surplus comparison data available.
        </div>
      ) : (
        <div className="h-56 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={comparisonData} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="name" tick={{ fill: '#94a3b8', fontSize: 11 }} />
              <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#0f172a',
                  borderColor: '#334155',
                  color: '#f1f5f9',
                  fontSize: '12px',
                }}
              />
              <Legend wrapperStyle={{ fontSize: '11px' }} />
              <Bar dataKey="surplusUnits" name="Transferable Surplus (Units)" fill="#22d3ee" radius={[4, 4, 0, 0]} />
              <Bar dataKey="criticalSkus" name="Critical Shortage SKUs" fill="#fb7185" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  )
}

export function RedistributionSection({ redistributionSummary, recommendations = [] }) {
  const items = recommendations.length > 0 ? recommendations : redistributionSummary?.top_recommendations || []
  const totalCount = redistributionSummary?.total_recommendations ?? items.length
  const pendingCount = redistributionSummary?.pending_count ?? 0
  const approvedCount = redistributionSummary?.approved_count ?? 0
  const completedCount = redistributionSummary?.completed_count ?? 0
  const pendingUnits = redistributionSummary?.total_pending_units ?? 0

  return (
    <section
      aria-label="Redistribution Recommendations"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <SectionHeader
        title="Redistribution Recommendations (Read-Only)"
        subtitle="OR-Tools optimization proposals awaiting human authorization"
      />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Total Proposals</p>
          <p className="mt-1 font-mono text-lg font-semibold text-white">{totalCount}</p>
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="text-[11px] uppercase text-amber-300">Pending</p>
          <p className="mt-1 font-mono text-lg font-semibold text-amber-300">{pendingCount}</p>
        </div>
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-3">
          <p className="text-[11px] uppercase text-cyan-300">Proposed Units</p>
          <p className="mt-1 font-mono text-lg font-semibold text-cyan-300">{pendingUnits}</p>
        </div>
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3">
          <p className="text-[11px] uppercase text-emerald-300">Approved</p>
          <p className="mt-1 font-mono text-lg font-semibold text-emerald-400">{approvedCount}</p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Executed</p>
          <p className="mt-1 font-mono text-lg font-semibold text-slate-200">{completedCount}</p>
        </div>
      </div>

      <div
        role="note"
        className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
      >
        <span>Recommendations require authorized human review and approval before execution.</span>
        <Link
          to="/redistribution"
          className="font-semibold text-cyan-300 underline decoration-cyan-500/50 hover:text-cyan-200"
        >
          View all {totalCount} proposals →
        </Link>
      </div>

      {items.length === 0 ? (
        <div className="flex h-32 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
          No persisted redistribution recommendations in Atlas yet.
        </div>
      ) : (
        <>
          <div className="grid gap-3 md:grid-cols-2">
            {items.slice(0, 6).map((rec) => (
              <div
                key={rec.id || rec.proposal_code}
                className="rounded-lg border border-slate-800 bg-navy-900/70 p-4 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-cyan-300">{rec.medicine_name}</span>
                  <span className="rounded-full border border-slate-700 bg-navy-800 px-2 py-0.5 uppercase text-[10px] text-slate-300">
                    {rec.status}
                  </span>
                </div>
                <p className="mt-1 text-slate-300">
                  {rec.source_facility_name} → {rec.target_facility_name}
                </p>
                <div className="mt-2 flex flex-wrap gap-3 text-slate-400">
                  <span>
                    Qty: <strong className="font-mono text-white">{rec.quantity}</strong>
                  </span>
                  <span>
                    Expiry benefit: <strong className="font-mono text-emerald-300">{rec.expiry_risk_saved ?? 0}</strong>
                  </span>
                  <span>
                    Safety/Constraints: <strong className="text-slate-200">{rec.constraint_validation_status}</strong>
                  </span>
                </div>
              </div>
            ))}
          </div>
          {totalCount > 6 && (
            <p className="mt-3 text-right text-xs text-slate-400">
              Showing top 6 summary cards of {totalCount} total persisted proposals.{' '}
              <Link to="/redistribution" className="text-cyan-300 hover:underline">
                Open full redistribution list
              </Link>
            </p>
          )}
        </>
      )}
    </section>
  )
}

export function ProcurementSection({
  procurementSummary,
  orders = [],
  facilityNamesById = {},
  medicineNamesById = {},
}) {
  const items = orders.length > 0 ? orders : procurementSummary?.top_recommendations || []

  return (
    <section
      aria-label="Procurement Intelligence"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <SectionHeader
        title="Procurement Intelligence (Read-Only)"
        subtitle="Projected replenishment needs and existing simulated procurement records"
      />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Total</p>
          <p className="mt-1 font-mono text-lg font-semibold text-white">
            {procurementSummary?.total_recommendations ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3">
          <p className="text-[11px] uppercase text-rose-300">Immediate</p>
          <p className="mt-1 font-mono text-lg font-semibold text-rose-400">
            {procurementSummary?.immediate_count ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="text-[11px] uppercase text-amber-300">Urgent</p>
          <p className="mt-1 font-mono text-lg font-semibold text-amber-400">
            {procurementSummary?.urgent_count ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 p-3">
          <p className="text-[11px] uppercase text-cyan-300">Planned</p>
          <p className="mt-1 font-mono text-lg font-semibold text-cyan-400">
            {procurementSummary?.planned_count ?? 0}
          </p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-navy-900/70 p-3">
          <p className="text-[11px] uppercase text-slate-400">Units / Est. Cost</p>
          <p className="mt-1 font-mono text-sm font-semibold text-emerald-300">
            {procurementSummary?.total_recommended_units ?? 0}u / $
            {Number(procurementSummary?.total_estimated_cost ?? 0).toLocaleString()}
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        {items.length === 0 ? (
          <div className="flex h-32 items-center justify-center rounded-lg border border-dashed border-slate-700 text-xs text-slate-400">
            No procurement recommendations available.
          </div>
        ) : (
          <table className="min-w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2 pr-3">Facility</th>
                <th className="py-2 pr-3">Medicine</th>
                <th className="py-2 pr-3 text-right">Qty</th>
                <th className="py-2 pr-3">Priority</th>
                <th className="py-2 pr-3 text-right">Lead Time</th>
                <th className="py-2 pr-3 text-right">Est. Cost</th>
                <th className="py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {items.slice(0, 8).map((po) => (
                <tr key={po.id || po.po_number}>
                  <td className="py-2 pr-3 text-slate-200">
                    {po.facility_name || facilityNamesById[po.facility_id] || po.facility_id}
                  </td>
                  <td className="py-2 pr-3 text-slate-300">
                    {po.medicine_name || medicineNamesById[po.medicine_id] || po.medicine_id}
                  </td>
                  <td className="py-2 pr-3 text-right font-mono text-slate-200">{po.recommended_qty}</td>
                  <td className="py-2 pr-3 font-mono text-amber-300">{po.urgency || 'PLANNED'}</td>
                  <td className="py-2 pr-3 text-right font-mono text-slate-400">{po.lead_time_days}d</td>
                  <td className="py-2 pr-3 text-right font-mono text-slate-200">
                    ${Number(po.total_cost ?? 0).toLocaleString()}
                  </td>
                  <td className="py-2 uppercase text-slate-300">{po.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  )
}
