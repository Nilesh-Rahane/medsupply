import PageHeader from '../components/common/PageHeader'

export default function ProcurementPage() {
  return (
    <div>
      <PageHeader
        title="Intelligent Procurement Planning"
        subtitle="Net purchase recommendations accounting for demand, lead times, incoming transfers, and open orders."
      />
      <div className="rounded-xl border border-slate-800 bg-navy-800/70 p-6 text-sm text-slate-400">
        Procurement planning module scaffolded.
      </div>
    </div>
  )
}
