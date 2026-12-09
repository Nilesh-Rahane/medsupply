export default function MetricCard({
  title,
  value,
  hint,
  accent = 'blue',
  icon: Icon = null,
  loading = false,
  error = false,
  badge = null,
}) {
  const accentMap = {
    blue: 'border-electric-500/30 text-electric-400',
    cyan: 'border-cyan-500/30 text-cyan-400',
    green: 'border-emerald-500/30 text-emerald-400',
    red: 'border-rose-500/30 text-rose-400',
    amber: 'border-amber-500/30 text-amber-400',
  }

  const displayValue = loading ? '…' : error ? 'Error' : value ?? '—'

  return (
    <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wider text-slate-400">{title}</p>
        {Icon && <Icon className={`h-4 w-4 shrink-0 ${accentMap[accent] || accentMap.blue}`} aria-hidden="true" />}
      </div>
      {loading ? (
        <div className="mt-2 h-8 w-24 animate-pulse rounded bg-slate-700/60" aria-label={`Loading ${title}`} />
      ) : (
        <p className={`mt-2 font-mono text-2xl font-semibold ${accentMap[accent] || accentMap.blue}`}>
          {displayValue}
        </p>
      )}
      <div className="mt-1 flex items-center justify-between gap-2">
        {hint && <p className="text-xs text-slate-400">{hint}</p>}
        {badge && (
          <span className="shrink-0 rounded border border-slate-700 bg-navy-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
            {badge}
          </span>
        )}
      </div>
    </div>
  )
}
