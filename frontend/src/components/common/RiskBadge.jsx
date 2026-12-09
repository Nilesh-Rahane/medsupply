const styles = {
  healthy: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  watch: 'bg-cyan-500/15 text-cyan-400 border-cyan-500/30',
  high: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  critical: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
}

export default function RiskBadge({ level = 'healthy' }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
        styles[level] || styles.healthy
      }`}
    >
      {level}
    </span>
  )
}
