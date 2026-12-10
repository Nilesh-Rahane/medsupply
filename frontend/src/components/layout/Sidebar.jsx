import { NavLink } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  BarChart3,
  Bot,
  Building2,
  Clock,
  LayoutDashboard,
  Package,
  ShoppingCart,
  X,
} from 'lucide-react'

const navItems = [
  { to: '/', label: 'Executive Dashboard', icon: LayoutDashboard },
  { to: '/facilities', label: 'Facilities', icon: Building2 },
  { to: '/inventory', label: 'Inventory & Batches', icon: Package },
  { to: '/stockout-intelligence', label: 'Stockout Intelligence', icon: AlertTriangle },
  { to: '/expiry-intelligence', label: 'Expiry Intelligence', icon: Clock },
  { to: '/redistribution', label: 'Smart Redistribution', icon: ArrowLeftRight },
  { to: '/procurement', label: 'Procurement Planning', icon: ShoppingCart },
  { to: '/assistant', label: 'MedSupply AI Assistant', icon: Bot },
  { to: '/reports', label: 'Reports & Analytics', icon: BarChart3 },
]

export default function Sidebar({ mobileOpen, onClose }) {
  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 lg:hidden"
          onClick={onClose}
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-50 w-64 bg-navy-900 border-r border-slate-800/80 flex flex-col transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between px-5 py-5 border-b border-slate-800/80">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-electric-500/20 text-cyan-400 border border-electric-500/30">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">MedSupply</h1>
              <p className="text-[11px] font-medium text-cyan-400">Predict. Plan. Prevent.</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="lg:hidden text-slate-400 hover:text-white"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <nav aria-label="Primary navigation" className="flex-1 space-y-1 p-3 overflow-y-auto">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              onClick={onClose}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-electric-500/15 text-electric-400 border border-electric-500/30'
                    : 'text-slate-400 hover:bg-navy-800 hover:text-slate-100'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-slate-800/80 p-4 text-xs text-slate-400">
          Simulated Supply-Chain Decision Support
        </div>
      </aside>
    </>
  )
}
