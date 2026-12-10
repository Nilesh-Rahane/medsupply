import { LogOut, Menu, ShieldCheck, UserCheck, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'

export default function Topbar({ onMenuClick }) {
  const { user, logout } = useAuth()

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-slate-800/80 bg-navy-900/90 px-4 md:px-6 backdrop-blur">
      <div className="flex items-center gap-3">
        <button
          onClick={onMenuClick}
          className="rounded-lg p-2 text-slate-400 hover:bg-navy-800 hover:text-white lg:hidden"
          aria-label="Open navigation"
        >
          <Menu className="h-5 w-5" />
        </button>
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
          Healthcare Supply Chain Intelligence
        </span>
      </div>

      <div className="flex items-center gap-3">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-400">
          <ShieldCheck className="h-3.5 w-3.5" />
          Simulation Mode
        </span>
        {user && (
          <div className="flex items-center gap-2 border-l border-slate-800 pl-3">
            {user.role === 'admin' && (
              <Link
                to="/admin/users"
                className="inline-flex items-center gap-1.5 rounded-lg border border-electric-500/40 bg-electric-500/10 px-2.5 py-1 text-xs font-medium text-electric-300 hover:bg-electric-500/20"
              >
                <Users className="h-3.5 w-3.5" />
                <span className="hidden md:inline">User Approvals</span>
              </Link>
            )}
            <span className="hidden sm:inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-navy-950 px-2.5 py-1 text-xs text-slate-300">
              <UserCheck className="h-3.5 w-3.5 text-cyan-400" />
              <span>{user.username || user.actor_id}</span>
              <span className="rounded bg-navy-800 px-1.5 py-0.5 font-mono text-[10px] uppercase text-cyan-300">
                {user.role}
              </span>
            </span>
            <button
              type="button"
              onClick={logout}
              aria-label="Log out"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-navy-950 px-2.5 py-1 text-xs text-slate-300 hover:border-rose-500/40 hover:text-rose-300"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Logout</span>
            </button>
          </div>
        )}
      </div>
    </header>
  )
}
