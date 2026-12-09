import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'

export default function ProtectedRoute({ allowedRoles }) {
  const { user, loading } = useAuth()
  const location = useLocation()

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-navy-950 text-sm text-slate-300">
        Verifying MedSupply session...
      </div>
    )
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-navy-950 px-4 text-center text-slate-200">
        <div className="rounded-xl border border-rose-500/30 bg-navy-900 p-6 max-w-md">
          <h2 className="text-lg font-semibold text-rose-300">Access Restricted</h2>
          <p className="mt-2 text-xs text-slate-400">
            Your current role ({user.role}) does not have permission to view this section.
          </p>
        </div>
      </div>
    )
  }

  return <Outlet />
}
