import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

export default function DemandChart({
  consumptionTrends = [],
  pairForecast = null,
  horizonDays = 14,
  loading = false,
  selectedFacilityName = 'Network Overview',
  selectedMedicineName = 'All Medicines',
}) {
  const horizonKey = `${horizonDays}d`
  const horizonForecast = pairForecast?.forecasts_by_horizon?.[horizonKey] || null
  const forecastSeries = Array.isArray(horizonForecast?.forecast_series)
    ? horizonForecast.forecast_series
    : []

  const historyData = (Array.isArray(consumptionTrends) ? consumptionTrends : [])
    .slice(-30)
    .map((pt) => ({
      date: pt.date,
      historical: pt.total_units_consumed ?? pt.total_units ?? pt.units_consumed ?? 0,
    }))

  const forecastData = forecastSeries.map((pt) => ({
    date: pt.date,
    forecast: pt.predicted_units ?? 0,
    lower: pt.lower_bound ?? null,
    upper: pt.upper_bound ?? null,
  }))

  const chartData = forecastData.length > 0 ? [...historyData.slice(-14), ...forecastData] : historyData

  const comparisonObj = pairForecast?.all_model_comparison || null
  const comparisonData = comparisonObj
    ? Object.entries(comparisonObj).map(([modelName, metrics]) => ({
        model: modelName.replace(/_/g, ' '),
        valMae: metrics?.validation?.mae ?? 0,
        valRmse: metrics?.validation?.rmse ?? 0,
        valWape: metrics?.validation?.wape ?? 0,
      }))
    : []

  return (
    <section
      aria-label="Demand Forecast Visualization"
      className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm"
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">Demand &amp; Forecast Visualization</h2>
          <p className="text-xs text-slate-400">
            {selectedFacilityName} • {selectedMedicineName} • Horizon: {horizonDays}d
          </p>
        </div>
        <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
          SIMULATED DATA
        </span>
      </div>

      {loading ? (
        <div className="h-64 animate-pulse rounded-lg bg-slate-800/60" />
      ) : chartData.length === 0 ? (
        <div className="flex h-64 items-center justify-center rounded-lg border border-dashed border-slate-700 bg-navy-900/60 text-sm text-slate-400">
          No historical consumption or persisted forecast points available for this selection.
        </div>
      ) : (
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="date" tick={{ fill: '#94a3b8', fontSize: 11 }} minTickGap={20} />
              <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#0f172a',
                  borderColor: '#334155',
                  color: '#f1f5f9',
                  fontSize: '12px',
                }}
              />
              <Legend wrapperStyle={{ fontSize: '12px' }} />
              <Line
                type="monotone"
                dataKey="historical"
                name="Historical Consumption"
                stroke="#38bdf8"
                strokeWidth={2}
                dot={false}
                connectNulls
              />
              {forecastData.length > 0 && (
                <Line
                  type="monotone"
                  dataKey="forecast"
                  name={`${horizonDays}-Day Forecast`}
                  stroke="#34d399"
                  strokeWidth={2}
                  strokeDasharray="5 4"
                  dot={false}
                  connectNulls
                />
              )}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      {pairForecast ? (
        <div className="mt-4 grid gap-4 border-t border-slate-800 pt-4 md:grid-cols-2">
          <div className="rounded-lg border border-slate-800 bg-navy-900/70 p-3 text-xs">
            <p className="font-semibold text-slate-200">
              Selected Model: <span className="font-mono text-cyan-300">{pairForecast.model_name}</span>
            </p>
            {pairForecast.evaluation_metrics && (
              <p className="mt-1 text-slate-400">
                MAE: <span className="font-mono text-slate-200">{pairForecast.evaluation_metrics.mae}</span> • RMSE:{' '}
                <span className="font-mono text-slate-200">{pairForecast.evaluation_metrics.rmse}</span> • WAPE:{' '}
                <span className="font-mono text-slate-200">{pairForecast.evaluation_metrics.wape}</span>
              </p>
            )}
            {horizonForecast && (
              <p className="mt-1 text-slate-400">
                Confidence indicator: <span className="text-amber-300">{horizonForecast.confidence}</span> (uncalibrated
                reliability score, not a probability)
              </p>
            )}
          </div>

          {comparisonData.length > 0 && (
            <div className="h-36 w-full rounded-lg border border-slate-800 bg-navy-900/70 p-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={comparisonData} margin={{ top: 4, right: 8, left: 0, bottom: 2 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="model" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                  <YAxis tick={{ fill: '#94a3b8', fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#334155',
                      color: '#f1f5f9',
                      fontSize: '11px',
                    }}
                  />
                  <Bar dataKey="valMae" name="Val MAE" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      ) : (
        <p className="mt-3 text-xs text-slate-400">
          Showing historical consumption from Atlas. Select a specific facility &amp; medicine with persisted forecasts
          to inspect 7/14/30-day model comparisons.
        </p>
      )}
    </section>
  )
}
