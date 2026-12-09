import PageHeader from '../components/common/PageHeader'

export default function InventoryPage() {
  return (
    <div>
      <PageHeader
        title="Medicine Inventory Management"
        subtitle="Track facility-level stock, FEFO batch quantities, safety stock, and consumption."
      />
      <div className="rounded-xl border border-slate-800 bg-navy-800/70 p-6 text-sm text-slate-400">
        Inventory matrix &amp; batch management module scaffolded.
      </div>
    </div>
  )
}
