import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Edit3,
  Eye,
  Plus,
  RefreshCw,
  X,
} from 'lucide-react'
import { inventoryApi } from '../../api/inventoryApi'

const CATEGORIES = [
  'endocrine',
  'antibiotic',
  'emergency',
  'cardiovascular',
  'respiratory',
  'iv_fluid',
  'vaccine',
  'analgesic',
  'consumable',
]

const ISSUE_TYPES = [
  { value: 'AUTHORIZED_USAGE', label: 'Authorized Usage' },
  { value: 'DEPARTMENT_ISSUE', label: 'Department Issue' },
  { value: 'APPROVED_TRANSFER', label: 'Approved Transfer' },
  { value: 'OTHER', label: 'Other' },
]

function makeIdempotencyKey(prefix) {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

function todayIso() {
  return new Date().toISOString().slice(0, 10)
}

function ConfirmTransactionDialog({ title, summary, onConfirm, onCancel, busy }) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
    >
      <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-navy-900 p-6 shadow-2xl space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-semibold text-white">{title}</h3>
          <button
            type="button"
            onClick={onCancel}
            aria-label="Close confirmation dialog"
            className="text-slate-400 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="rounded-xl border border-slate-800 bg-navy-950 p-3 text-xs text-slate-300 space-y-1">
          {summary.map((line) => (
            <div key={line.label} className="flex justify-between gap-3">
              <span className="text-slate-400">{line.label}:</span>
              <span className="font-medium text-slate-100 text-right">{line.value}</span>
            </div>
          ))}
        </div>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="rounded-lg bg-electric-500 px-4 py-1.5 text-xs font-semibold text-white hover:bg-electric-400 disabled:opacity-50"
          >
            {busy ? 'Processing...' : 'Confirm Operation'}
          </button>
        </div>
      </div>
    </div>
  )
}

export function MedicineMasterSection({
  medicines,
  canManageMedicines,
  openAddTrigger,
  onClearAddTrigger,
  onSaved,
}) {
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [editingMed, setEditingMed] = useState(null)
  const [detailMed, setDetailMed] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [feedback, setFeedback] = useState(null)

  const [form, setForm] = useState({
    name: '',
    generic_name: '',
    sku: '',
    category: 'analgesic',
    dosage_form: 'Tablet',
    strength: '',
    unit: 'Tablets',
    manufacturer: '',
    safety_stock: 100,
    reorder_threshold: 200,
    description: '',
    is_critical: false,
    requires_cold_chain: false,
  })

  useEffect(() => {
    if (openAddTrigger) {
      setEditingMed(null)
      setForm({
        name: '',
        generic_name: '',
        sku: '',
        category: 'analgesic',
        dosage_form: 'Tablet',
        strength: '',
        unit: 'Tablets',
        manufacturer: '',
        safety_stock: 100,
        reorder_threshold: 200,
        description: '',
        is_critical: false,
        requires_cold_chain: false,
      })
      setFormOpen(true)
      onClearAddTrigger?.()
    }
  }, [openAddTrigger, onClearAddTrigger])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return medicines.filter((m) => {
      if (categoryFilter && m.category !== categoryFilter) return false
      if (q) {
        const hay = `${m.name || ''} ${m.generic_name || ''} ${m.sku || ''} ${m.manufacturer || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [medicines, search, categoryFilter])

  const startEdit = (med) => {
    setEditingMed(med)
    setForm({
      name: med.name || '',
      generic_name: med.generic_name || '',
      sku: med.sku || '',
      category: med.category || 'analgesic',
      dosage_form: med.dosage_form || '',
      strength: med.strength || '',
      unit: med.unit || 'Tablets',
      manufacturer: med.manufacturer || '',
      safety_stock: med.safety_stock ?? 0,
      reorder_threshold: med.reorder_threshold ?? 0,
      description: med.description || '',
      is_critical: Boolean(med.is_critical),
      requires_cold_chain: Boolean(med.requires_cold_chain),
    })
    setFormOpen(true)
    setFeedback(null)
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (submitting) return
    setSubmitting(true)
    setFeedback(null)
    try {
      const payload = {
        ...form,
        safety_stock: Number(form.safety_stock) || 0,
        reorder_threshold: Number(form.reorder_threshold) || 0,
      }
      if (editingMed) {
        await inventoryApi.updateMedicine(editingMed.id, payload)
        setFeedback({ type: 'success', text: `Updated medicine ${payload.name} (${payload.sku}).` })
      } else {
        await inventoryApi.createMedicine(payload)
        setFeedback({ type: 'success', text: `Added medicine ${payload.name} (${payload.sku}).` })
      }
      setFormOpen(false)
      setEditingMed(null)
      await onSaved()
    } catch (err) {
      setFeedback({ type: 'error', text: err?.message || 'Unable to save medicine record.' })
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-3 flex-1">
          <input
            aria-label="Search medicines"
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, generic, SKU, manufacturer..."
            className="w-full sm:w-72 rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-400 focus:border-cyan-500 focus:outline-none"
          />
          <select
            aria-label="Filter medicines by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-navy-900 px-3 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            <option value="">All Categories</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
        {canManageMedicines && (
          <button
            type="button"
            onClick={() => {
              setEditingMed(null)
              setFormOpen((v) => !v)
              setFeedback(null)
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-electric-500 px-3.5 py-2 text-xs font-semibold text-white hover:bg-electric-400"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Add Medicine
          </button>
        )}
      </div>

      {feedback && (
        <div
          role={feedback.type === 'error' ? 'alert' : 'status'}
          className={`flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs ${
            feedback.type === 'error'
              ? 'border-rose-500/40 bg-rose-500/10 text-rose-200'
              : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
          }`}
        >
          {feedback.type === 'error' ? (
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {formOpen && (
        <form
          onSubmit={handleSubmit}
          aria-label={editingMed ? 'Edit Medicine Form' : 'Add Medicine Form'}
          className="rounded-xl border border-electric-500/40 bg-navy-900 p-5 space-y-4"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              {editingMed ? `Edit Medicine: ${editingMed.name}` : 'Add New Medicine'}
            </h3>
            <button
              type="button"
              onClick={() => setFormOpen(false)}
              className="text-xs text-slate-400 hover:text-white"
            >
              Cancel
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label htmlFor="med-name" className="block text-xs text-slate-300 mb-1">Medicine Name</label>
              <input id="med-name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div>
              <label htmlFor="med-generic" className="block text-xs text-slate-300 mb-1">Generic Name</label>
              <input id="med-generic" required value={form.generic_name} onChange={(e) => setForm({ ...form, generic_name: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div>
              <label htmlFor="med-sku" className="block text-xs text-slate-300 mb-1">Medicine Code / SKU</label>
              <input id="med-sku" required value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100 uppercase" />
            </div>
            <div>
              <label htmlFor="med-category" className="block text-xs text-slate-300 mb-1">Category</label>
              <select id="med-category" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
                {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="med-dosage" className="block text-xs text-slate-300 mb-1">Dosage Form</label>
              <input id="med-dosage" value={form.dosage_form} onChange={(e) => setForm({ ...form, dosage_form: e.target.value })} placeholder="Tablet, Vial, Syrup" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div>
              <label htmlFor="med-strength" className="block text-xs text-slate-300 mb-1">Strength</label>
              <input id="med-strength" value={form.strength} onChange={(e) => setForm({ ...form, strength: e.target.value })} placeholder="500 mg" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div>
              <label htmlFor="med-unit" className="block text-xs text-slate-300 mb-1">Unit of Measurement</label>
              <input id="med-unit" required value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} placeholder="Tablets, Vials" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div>
              <label htmlFor="med-mfg" className="block text-xs text-slate-300 mb-1">Manufacturer</label>
              <input id="med-mfg" value={form.manufacturer} onChange={(e) => setForm({ ...form, manufacturer: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="med-safety" className="block text-xs text-slate-300 mb-1">Safety Stock</label>
                <input id="med-safety" type="number" min="0" value={form.safety_stock} onChange={(e) => setForm({ ...form, safety_stock: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
              </div>
              <div>
                <label htmlFor="med-reorder" className="block text-xs text-slate-300 mb-1">Reorder Threshold</label>
                <input id="med-reorder" type="number" min="0" value={form.reorder_threshold} onChange={(e) => setForm({ ...form, reorder_threshold: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
              </div>
            </div>
          </div>
          <div>
            <label htmlFor="med-desc" className="block text-xs text-slate-300 mb-1">Description</label>
            <input id="med-desc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-4 text-xs text-slate-300">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={form.is_critical} onChange={(e) => setForm({ ...form, is_critical: e.target.checked })} />
                Critical Essential Medicine
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={form.requires_cold_chain} onChange={(e) => setForm({ ...form, requires_cold_chain: e.target.checked })} />
                Cold Chain Required
              </label>
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {submitting ? 'Saving...' : editingMed ? 'Save Changes' : 'Create Medicine'}
            </button>
          </div>
        </form>
      )}

      <div className="w-full max-w-full overflow-x-auto rounded-xl border border-slate-800 bg-navy-800/80">
        <table className="w-full text-left text-xs" aria-label="Medicine master catalog">
          <caption className="sr-only">Hospital and simulated medicine master catalog</caption>
          <thead className="border-b border-slate-800 bg-navy-900/70 text-[11px] uppercase text-slate-400">
            <tr>
              <th scope="col" className="px-4 py-3">SKU</th>
              <th scope="col" className="px-4 py-3">Medicine</th>
              <th scope="col" className="px-4 py-3">Category</th>
              <th scope="col" className="px-4 py-3">Form / Unit</th>
              <th scope="col" className="px-4 py-3">Safety / Reorder</th>
              <th scope="col" className="px-4 py-3">Source</th>
              <th scope="col" className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {filtered.map((m) => (
              <tr key={m.id} className="hover:bg-navy-900/40">
                <td className="px-4 py-3 font-mono text-cyan-300">{m.sku}</td>
                <td className="px-4 py-3">
                  <div className="font-medium text-slate-100">{m.name}</div>
                  <div className="text-[11px] text-slate-400">{m.generic_name}</div>
                </td>
                <td className="px-4 py-3 capitalize text-slate-300">{m.category}</td>
                <td className="px-4 py-3 text-slate-300">
                  {[m.dosage_form, m.strength, m.unit].filter(Boolean).join(' • ')}
                </td>
                <td className="px-4 py-3 font-mono text-slate-300">
                  {m.safety_stock ?? 0} / {m.reorder_threshold ?? 0}
                </td>
                <td className="px-4 py-3">
                  <span className="rounded border border-slate-700 bg-navy-950 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                    {m.data_label || 'SIMULATED'}
                  </span>
                </td>
                <td className="px-4 py-3 text-right space-x-2">
                  <button
                    type="button"
                    onClick={() => setDetailMed(m)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:text-white"
                  >
                    <Eye className="h-3 w-3" aria-hidden="true" />
                    View Details
                  </button>
                  {canManageMedicines && (
                    <button
                      type="button"
                      onClick={() => startEdit(m)}
                      className="inline-flex items-center gap-1 rounded border border-cyan-500/40 px-2 py-1 text-[11px] text-cyan-300 hover:bg-cyan-500/10"
                    >
                      <Edit3 className="h-3 w-3" aria-hidden="true" />
                      Edit
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {detailMed && (
        <div role="dialog" aria-modal="true" aria-label="Medicine details" className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-navy-900 p-6 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">{detailMed.name}</h3>
              <button type="button" onClick={() => setDetailMed(null)} aria-label="Close medicine details" className="text-slate-400 hover:text-white">
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2 text-slate-300">
              <div><span className="text-slate-400">SKU:</span> {detailMed.sku}</div>
              <div><span className="text-slate-400">Generic:</span> {detailMed.generic_name}</div>
              <div><span className="text-slate-400">Category:</span> {detailMed.category}</div>
              <div><span className="text-slate-400">Dosage/Strength:</span> {[detailMed.dosage_form, detailMed.strength].filter(Boolean).join(' ') || '—'}</div>
              <div><span className="text-slate-400">Manufacturer:</span> {detailMed.manufacturer || '—'}</div>
              <div><span className="text-slate-400">Unit:</span> {detailMed.unit}</div>
            </div>
            {detailMed.description && <p className="text-slate-300 border-t border-slate-800 pt-2">{detailMed.description}</p>}
          </div>
        </div>
      )}
    </div>
  )
}

export function ReceiveStockSection({ facilities, medicines, canReceive, onCompleted }) {
  const [form, setForm] = useState({
    facility_id: '',
    medicine_id: '',
    batch_number: '',
    quantity_received: '',
    unit: 'Tablets',
    manufacture_date: '',
    expiry_date: '',
    supplier: '',
    purchase_order_reference: '',
    invoice_number: '',
    unit_purchase_price: '1.00',
    received_date: todayIso(),
    remarks: '',
  })
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [pendingKey, setPendingKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState(null)

  if (!canReceive) {
    return (
      <div role="status" className="rounded-xl border border-slate-800 bg-navy-800/80 p-6 text-xs text-slate-300">
        Only <span className="font-semibold text-white">ADMIN</span> or <span className="font-semibold text-white">INVENTORY_OPERATOR</span> roles can receive stock inward.
      </div>
    )
  }

  const handleRequestSubmit = (e) => {
    e.preventDefault()
    setFeedback(null)
    setPendingKey(makeIdempotencyKey('rcv'))
    setConfirmOpen(true)
  }

  const handleConfirm = async () => {
    if (busy) return
    setBusy(true)
    try {
      const res = await inventoryApi.receiveStock(
        {
          ...form,
          quantity_received: Number(form.quantity_received),
          unit_purchase_price: Number(form.unit_purchase_price),
          purchase_order_reference: form.purchase_order_reference || undefined,
          invoice_number: form.invoice_number || undefined,
          remarks: form.remarks || undefined,
        },
        pendingKey
      )
      setFeedback({ type: 'success', text: res?.message || 'Stock received successfully.' })
      setConfirmOpen(false)
      setForm((prev) => ({ ...prev, batch_number: '', quantity_received: '', remarks: '' }))
      await onCompleted()
    } catch (err) {
      setFeedback({ type: 'error', text: err?.message || 'Failed to receive stock.' })
      setConfirmOpen(false)
    } finally {
      setBusy(false)
    }
  }

  const selectedMed = medicines.find((m) => m.id === form.medicine_id)
  const selectedFac = facilities.find((f) => f.id === form.facility_id)

  return (
    <div className="space-y-4">
      {feedback && (
        <div role={feedback.type === 'error' ? 'alert' : 'status'} className={`rounded-xl border px-4 py-3 text-xs ${feedback.type === 'error' ? 'border-rose-500/40 bg-rose-500/10 text-rose-200' : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'}`}>
          {feedback.text}
        </div>
      )}

      <form onSubmit={handleRequestSubmit} className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 space-y-4">
        <h3 className="text-sm font-semibold text-white">Receive Stock (Inventory Inward)</h3>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label htmlFor="rcv-fac" className="block text-xs text-slate-300 mb-1">Facility</label>
            <select id="rcv-fac" required value={form.facility_id} onChange={(e) => setForm({ ...form, facility_id: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select facility...</option>
              {facilities.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.code})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="rcv-med" className="block text-xs text-slate-300 mb-1">Medicine</label>
            <select id="rcv-med" required value={form.medicine_id} onChange={(e) => setForm({ ...form, medicine_id: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select medicine...</option>
              {medicines.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.sku})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="rcv-batch" className="block text-xs text-slate-300 mb-1">Batch Number</label>
            <input id="rcv-batch" required value={form.batch_number} onChange={(e) => setForm({ ...form, batch_number: e.target.value })} placeholder="BATCH-2026-01" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-qty" className="block text-xs text-slate-300 mb-1">Quantity Received</label>
            <input id="rcv-qty" type="number" min="1" required value={form.quantity_received} onChange={(e) => setForm({ ...form, quantity_received: e.target.value })} placeholder="1000" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-unit" className="block text-xs text-slate-300 mb-1">Unit</label>
            <input id="rcv-unit" value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-price" className="block text-xs text-slate-300 mb-1">Unit Purchase Price</label>
            <input id="rcv-price" type="number" step="0.01" min="0.01" required value={form.unit_purchase_price} onChange={(e) => setForm({ ...form, unit_purchase_price: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-mfg-date" className="block text-xs text-slate-300 mb-1">Manufacturing Date</label>
            <input id="rcv-mfg-date" type="date" required value={form.manufacture_date} onChange={(e) => setForm({ ...form, manufacture_date: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-exp-date" className="block text-xs text-slate-300 mb-1">Expiry Date</label>
            <input id="rcv-exp-date" type="date" required value={form.expiry_date} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-rec-date" className="block text-xs text-slate-300 mb-1">Received Date</label>
            <input id="rcv-rec-date" type="date" required value={form.received_date} onChange={(e) => setForm({ ...form, received_date: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-supplier" className="block text-xs text-slate-300 mb-1">Supplier</label>
            <input id="rcv-supplier" required value={form.supplier} onChange={(e) => setForm({ ...form, supplier: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-po" className="block text-xs text-slate-300 mb-1">Purchase Order Reference</label>
            <input id="rcv-po" value={form.purchase_order_reference} onChange={(e) => setForm({ ...form, purchase_order_reference: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="rcv-inv" className="block text-xs text-slate-300 mb-1">Invoice Number</label>
            <input id="rcv-inv" value={form.invoice_number} onChange={(e) => setForm({ ...form, invoice_number: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
        </div>
        <div>
          <label htmlFor="rcv-remarks" className="block text-xs text-slate-300 mb-1">Remarks</label>
          <input id="rcv-remarks" value={form.remarks} onChange={(e) => setForm({ ...form, remarks: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
        </div>
        <button type="submit" className="rounded-lg bg-electric-500 px-4 py-2 text-xs font-semibold text-white hover:bg-electric-400">
          Receive Stock
        </button>
      </form>

      {confirmOpen && (
        <ConfirmTransactionDialog
          title="Confirm Stock Receipt"
          busy={busy}
          onCancel={() => setConfirmOpen(false)}
          onConfirm={handleConfirm}
          summary={[
            { label: 'Facility', value: selectedFac?.name || form.facility_id },
            { label: 'Medicine', value: selectedMed?.name || form.medicine_id },
            { label: 'Batch Number', value: form.batch_number },
            { label: 'Quantity', value: `${form.quantity_received} ${form.unit}` },
            { label: 'Expiry Date', value: form.expiry_date },
          ]}
        />
      )}
    </div>
  )
}

export function StockOutwardSection({ facilities, medicines, batches, canIssue, onCompleted }) {
  const [form, setForm] = useState({
    facility_id: '',
    medicine_id: '',
    batch_id: '',
    use_fefo: true,
    quantity_issued: '',
    issue_date: todayIso(),
    issue_type: 'AUTHORIZED_USAGE',
    reference_number: '',
    authorized_by: '',
    remarks: '',
  })
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [pendingKey, setPendingKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState(null)

  const eligibleBatches = useMemo(
    () =>
      batches.filter(
        (b) =>
          b.facility_id === form.facility_id &&
          b.medicine_id === form.medicine_id &&
          b.expiry_status !== 'expired' &&
          Number(b.available_quantity || 0) > 0
      ),
    [batches, form.facility_id, form.medicine_id]
  )

  if (!canIssue) {
    return (
      <div role="status" className="rounded-xl border border-slate-800 bg-navy-800/80 p-6 text-xs text-slate-300">
        Only <span className="font-semibold text-white">ADMIN</span> or <span className="font-semibold text-white">INVENTORY_OPERATOR</span> roles can record stock outward movements.
      </div>
    )
  }

  const handleRequestSubmit = (e) => {
    e.preventDefault()
    setFeedback(null)
    setPendingKey(makeIdempotencyKey('out'))
    setConfirmOpen(true)
  }

  const handleConfirm = async () => {
    if (busy) return
    setBusy(true)
    try {
      const res = await inventoryApi.issueStock(
        {
          facility_id: form.facility_id,
          medicine_id: form.medicine_id,
          batch_id: form.use_fefo ? undefined : form.batch_id || undefined,
          use_fefo: form.use_fefo,
          quantity_issued: Number(form.quantity_issued),
          issue_date: form.issue_date,
          issue_type: form.issue_type,
          reference_number: form.reference_number,
          authorized_by: form.authorized_by || undefined,
          remarks: form.remarks || undefined,
        },
        pendingKey
      )
      setFeedback({ type: 'success', text: res?.message || 'Stock outward recorded.' })
      setConfirmOpen(false)
      setForm((prev) => ({ ...prev, quantity_issued: '', reference_number: '', remarks: '' }))
      await onCompleted()
    } catch (err) {
      setFeedback({ type: 'error', text: err?.message || 'Unable to issue stock.' })
      setConfirmOpen(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      {feedback && (
        <div role={feedback.type === 'error' ? 'alert' : 'status'} className={`rounded-xl border px-4 py-3 text-xs ${feedback.type === 'error' ? 'border-rose-500/40 bg-rose-500/10 text-rose-200' : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'}`}>
          {feedback.text}
        </div>
      )}

      <form onSubmit={handleRequestSubmit} className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 space-y-4">
        <h3 className="text-sm font-semibold text-white">Stock Outward (FEFO or Authorized Batch)</h3>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label htmlFor="out-fac" className="block text-xs text-slate-300 mb-1">Facility</label>
            <select id="out-fac" required value={form.facility_id} onChange={(e) => setForm({ ...form, facility_id: e.target.value, batch_id: '' })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select facility...</option>
              {facilities.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.code})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="out-med" className="block text-xs text-slate-300 mb-1">Medicine</label>
            <select id="out-med" required value={form.medicine_id} onChange={(e) => setForm({ ...form, medicine_id: e.target.value, batch_id: '' })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select medicine...</option>
              {medicines.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.sku})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="out-qty" className="block text-xs text-slate-300 mb-1">Quantity Issued</label>
            <input id="out-qty" type="number" min="1" required value={form.quantity_issued} onChange={(e) => setForm({ ...form, quantity_issued: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="out-date" className="block text-xs text-slate-300 mb-1">Issue Date</label>
            <input id="out-date" type="date" required value={form.issue_date} onChange={(e) => setForm({ ...form, issue_date: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="out-type" className="block text-xs text-slate-300 mb-1">Issue Type</label>
            <select id="out-type" value={form.issue_type} onChange={(e) => setForm({ ...form, issue_type: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              {ISSUE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="out-ref" className="block text-xs text-slate-300 mb-1">Reference Number</label>
            <input id="out-ref" required value={form.reference_number} onChange={(e) => setForm({ ...form, reference_number: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="out-auth" className="block text-xs text-slate-300 mb-1">Authorized By</label>
            <input id="out-auth" value={form.authorized_by} onChange={(e) => setForm({ ...form, authorized_by: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div className="sm:col-span-2">
            <label className="inline-flex items-center gap-2 text-xs text-slate-300 mb-2 cursor-pointer">
              <input type="checkbox" checked={form.use_fefo} onChange={(e) => setForm({ ...form, use_fefo: e.target.checked })} />
              Use automatic FEFO batch selection (earliest non-expired batch first)
            </label>
            {!form.use_fefo && (
              <select aria-label="Manual batch selection" required value={form.batch_id} onChange={(e) => setForm({ ...form, batch_id: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
                <option value="">Select non-expired batch...</option>
                {eligibleBatches.map((b) => (
                  <option key={b.batch_id} value={b.batch_id}>
                    {b.batch_number} — {b.available_quantity} avail (exp {b.expiry_date})
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div>
          <label htmlFor="out-remarks" className="block text-xs text-slate-300 mb-1">Remarks</label>
          <input id="out-remarks" value={form.remarks} onChange={(e) => setForm({ ...form, remarks: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
        </div>
        <button type="submit" className="rounded-lg bg-electric-500 px-4 py-2 text-xs font-semibold text-white hover:bg-electric-400">
          Issue Stock
        </button>
      </form>

      {confirmOpen && (
        <ConfirmTransactionDialog
          title="Confirm Stock Outward"
          busy={busy}
          onCancel={() => setConfirmOpen(false)}
          onConfirm={handleConfirm}
          summary={[
            { label: 'Quantity Issued', value: form.quantity_issued },
            { label: 'Selection Mode', value: form.use_fefo ? 'Automatic FEFO' : 'Manual Batch' },
            { label: 'Issue Type', value: form.issue_type },
            { label: 'Reference', value: form.reference_number },
          ]}
        />
      )}
    </div>
  )
}

export function StockAdjustmentSection({ facilities, medicines, batches, canAdjust, onCompleted }) {
  const [form, setForm] = useState({
    facility_id: '',
    medicine_id: '',
    batch_id: '',
    counted_quantity: '',
    reason: '',
    supporting_reference: '',
    authorized_by: '',
  })
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [pendingKey, setPendingKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState(null)

  const matchingBatches = useMemo(
    () => batches.filter((b) => b.facility_id === form.facility_id && b.medicine_id === form.medicine_id),
    [batches, form.facility_id, form.medicine_id]
  )
  const selectedBatch = matchingBatches.find((b) => b.batch_id === form.batch_id)
  const systemQty = selectedBatch ? Number(selectedBatch.quantity_on_hand || 0) : null
  const diff =
    systemQty !== null && form.counted_quantity !== '' ? Number(form.counted_quantity) - systemQty : null

  if (!canAdjust) {
    return (
      <div role="status" className="rounded-xl border border-slate-800 bg-navy-800/80 p-6 text-xs text-slate-300">
        Elevated authorization (<span className="font-semibold text-white">ADMIN</span> or <span className="font-semibold text-white">FACILITY_MANAGER</span>) is required to perform stock adjustments.
      </div>
    )
  }

  const handleRequestSubmit = (e) => {
    e.preventDefault()
    setFeedback(null)
    setPendingKey(makeIdempotencyKey('adj'))
    setConfirmOpen(true)
  }

  const handleConfirm = async () => {
    if (busy) return
    setBusy(true)
    try {
      const res = await inventoryApi.adjustStock(
        {
          facility_id: form.facility_id,
          medicine_id: form.medicine_id,
          batch_id: form.batch_id,
          counted_quantity: Number(form.counted_quantity),
          reason: form.reason,
          supporting_reference: form.supporting_reference,
          authorized_by: form.authorized_by || undefined,
        },
        pendingKey
      )
      setFeedback({ type: 'success', text: res?.message || 'Stock adjustment recorded.' })
      setConfirmOpen(false)
      setForm((prev) => ({ ...prev, counted_quantity: '', reason: '', supporting_reference: '' }))
      await onCompleted()
    } catch (err) {
      setFeedback({ type: 'error', text: err?.message || 'Failed to adjust stock.' })
      setConfirmOpen(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      {feedback && (
        <div role={feedback.type === 'error' ? 'alert' : 'status'} className={`rounded-xl border px-4 py-3 text-xs ${feedback.type === 'error' ? 'border-rose-500/40 bg-rose-500/10 text-rose-200' : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'}`}>
          {feedback.text}
        </div>
      )}

      <form onSubmit={handleRequestSubmit} className="rounded-xl border border-slate-800 bg-navy-800/80 p-5 space-y-4">
        <h3 className="text-sm font-semibold text-white">Stock Adjustment (Physical Count Correction)</h3>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label htmlFor="adj-fac" className="block text-xs text-slate-300 mb-1">Facility</label>
            <select id="adj-fac" required value={form.facility_id} onChange={(e) => setForm({ ...form, facility_id: e.target.value, batch_id: '' })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select facility...</option>
              {facilities.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.code})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="adj-med" className="block text-xs text-slate-300 mb-1">Medicine</label>
            <select id="adj-med" required value={form.medicine_id} onChange={(e) => setForm({ ...form, medicine_id: e.target.value, batch_id: '' })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select medicine...</option>
              {medicines.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.sku})</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="adj-batch" className="block text-xs text-slate-300 mb-1">Batch</label>
            <select id="adj-batch" required value={form.batch_id} onChange={(e) => setForm({ ...form, batch_id: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
              <option value="">Select batch...</option>
              {matchingBatches.map((b) => (
                <option key={b.batch_id} value={b.batch_id}>
                  {b.batch_number} (System: {b.quantity_on_hand})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-300 mb-1">System Quantity</label>
            <div className="rounded-lg border border-slate-800 bg-navy-950 px-3 py-1.5 font-mono text-xs text-slate-300">
              {systemQty !== null ? systemQty : '—'}
            </div>
          </div>
          <div>
            <label htmlFor="adj-counted" className="block text-xs text-slate-300 mb-1">Physically Counted Quantity</label>
            <input id="adj-counted" type="number" min="0" required value={form.counted_quantity} onChange={(e) => setForm({ ...form, counted_quantity: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label className="block text-xs text-slate-300 mb-1">Difference</label>
            <div className={`rounded-lg border border-slate-800 bg-navy-950 px-3 py-1.5 font-mono text-xs ${diff !== null && diff < 0 ? 'text-rose-300' : 'text-emerald-300'}`}>
              {diff !== null ? (diff > 0 ? `+${diff}` : diff) : '—'}
            </div>
          </div>
          <div className="sm:col-span-2">
            <label htmlFor="adj-reason" className="block text-xs text-slate-300 mb-1">Adjustment Reason (Required)</label>
            <input id="adj-reason" required minLength={5} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Cycle count variance / damaged stock" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
          <div>
            <label htmlFor="adj-ref" className="block text-xs text-slate-300 mb-1">Supporting Reference</label>
            <input id="adj-ref" required value={form.supporting_reference} onChange={(e) => setForm({ ...form, supporting_reference: e.target.value })} placeholder="CYCLE-2026-12" className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
          </div>
        </div>
        <button type="submit" className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500">
          Adjust Stock
        </button>
      </form>

      {confirmOpen && (
        <ConfirmTransactionDialog
          title="Confirm Stock Adjustment"
          busy={busy}
          onCancel={() => setConfirmOpen(false)}
          onConfirm={handleConfirm}
          summary={[
            { label: 'Batch', value: selectedBatch?.batch_number || form.batch_id },
            { label: 'System Quantity', value: String(systemQty ?? '—') },
            { label: 'Counted Quantity', value: form.counted_quantity },
            { label: 'Difference', value: diff !== null ? String(diff) : '—' },
            { label: 'Reason', value: form.reason },
          ]}
        />
      )}
    </div>
  )
}

export function MovementHistorySection({ facilities, medicines }) {
  const [movements, setMovements] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [facilityId, setFacilityId] = useState('')
  const [medicineId, setMedicineId] = useState('')
  const [movementType, setMovementType] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [selected, setSelected] = useState(null)

  const loadMovements = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      if (typeof inventoryApi.listMovements !== 'function') {
        setMovements([])
        setTotal(0)
        return
      }
      const res = await inventoryApi.listMovements({
        facility_id: facilityId || undefined,
        medicine_id: medicineId || undefined,
        movement_type: movementType || undefined,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        search: search || undefined,
        page: 1,
        page_size: 50,
      })
      setMovements(res?.items || [])
      setTotal(res?.total || 0)
    } catch (err) {
      setError(err?.message || 'Unable to load inventory movement history.')
    } finally {
      setLoading(false)
    }
  }, [facilityId, medicineId, movementType, startDate, endDate, search])

  useEffect(() => {
    loadMovements()
  }, [loadMovements])

  return (
    <div className="space-y-4">
      <div className="grid gap-3 rounded-xl border border-slate-800 bg-navy-800/80 p-4 sm:grid-cols-2 lg:grid-cols-6">
        <input aria-label="Search movement history" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search batch, reference, user..." className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100 placeholder-slate-400" />
        <select aria-label="Filter movements by facility" value={facilityId} onChange={(e) => setFacilityId(e.target.value)} className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
          <option value="">All Facilities</option>
          {facilities.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
        <select aria-label="Filter movements by medicine" value={medicineId} onChange={(e) => setMedicineId(e.target.value)} className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
          <option value="">All Medicines</option>
          {medicines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
        <select aria-label="Filter movements by type" value={movementType} onChange={(e) => setMovementType(e.target.value)} className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100">
          <option value="">All Movement Types</option>
          <option value="INWARD">INWARD</option>
          <option value="OUTWARD">OUTWARD</option>
          <option value="ADJUSTMENT">ADJUSTMENT</option>
        </select>
        <input aria-label="Start date" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
        <input aria-label="End date" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="rounded-lg border border-slate-700 bg-navy-950 px-3 py-1.5 text-xs text-slate-100" />
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200 flex justify-between">
          <span>{error}</span>
          <button type="button" onClick={loadMovements} className="underline">Retry</button>
        </div>
      )}

      <div className="flex items-center justify-between text-xs text-slate-400">
        <span>Append-only Inventory Audit History ({total} records)</span>
        <button type="button" onClick={loadMovements} className="inline-flex items-center gap-1 text-cyan-300 hover:text-cyan-200">
          <RefreshCw className="h-3 w-3" aria-hidden="true" /> Refresh History
        </button>
      </div>

      {loading ? (
        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-8 text-center text-xs text-slate-400">Loading movement history...</div>
      ) : movements.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-navy-800/80 p-8 text-center text-xs text-slate-400">No inventory movements match the selected filters.</div>
      ) : (
        <div className="w-full max-w-full overflow-x-auto rounded-xl border border-slate-800 bg-navy-800/80">
          <table className="w-full text-left text-xs" aria-label="Inventory movement history">
            <caption className="sr-only">Append-only audit log of inward, outward, and adjustment stock movements</caption>
            <thead className="border-b border-slate-800 bg-navy-900/70 text-[11px] uppercase text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Timestamp</th>
                <th scope="col" className="px-4 py-3">Type</th>
                <th scope="col" className="px-4 py-3">Medicine / Batch</th>
                <th scope="col" className="px-4 py-3">Facility</th>
                <th scope="col" className="px-4 py-3">Prev → Change → New</th>
                <th scope="col" className="px-4 py-3">User</th>
                <th scope="col" className="px-4 py-3 text-right">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {movements.map((mv) => (
                <tr key={mv.id} className="hover:bg-navy-900/40">
                  <td className="px-4 py-3 text-slate-300">{new Date(mv.timestamp).toLocaleString()}</td>
                  <td className="px-4 py-3 font-mono font-semibold text-cyan-300">{mv.movement_type}</td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-100">{mv.medicine_name || mv.medicine_id}</div>
                    <div className="text-[11px] text-slate-400 font-mono">{mv.batch_number || '—'}</div>
                  </td>
                  <td className="px-4 py-3 text-slate-300">{mv.facility_name || mv.facility_id}</td>
                  <td className="px-4 py-3 font-mono text-slate-200">
                    {mv.previous_quantity} → {mv.quantity_changed > 0 ? `+${mv.quantity_changed}` : mv.quantity_changed} → {mv.new_quantity}
                  </td>
                  <td className="px-4 py-3 text-slate-300">{mv.actor_id}</td>
                  <td className="px-4 py-3 text-right">
                    <button type="button" onClick={() => setSelected(mv)} className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:text-white">
                      View Details
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div role="dialog" aria-modal="true" aria-label="Movement details" className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-navy-900 p-6 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">Movement Audit Details</h3>
              <button type="button" onClick={() => setSelected(null)} aria-label="Close movement details" className="text-slate-400 hover:text-white">
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <div className="space-y-1.5 text-slate-300">
              <div><span className="text-slate-400">Type:</span> {selected.movement_type}</div>
              <div><span className="text-slate-400">Reference:</span> {selected.reference_number || '—'}</div>
              <div><span className="text-slate-400">Reason:</span> {selected.reason || '—'}</div>
              <div><span className="text-slate-400">Idempotency Key:</span> <span className="font-mono">{selected.idempotency_key || '—'}</span></div>
              <div><span className="text-slate-400">Actor:</span> {selected.actor_id} ({selected.actor_role || 'user'})</div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
