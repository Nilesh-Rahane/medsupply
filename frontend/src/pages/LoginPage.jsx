import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, CheckCircle2, LockKeyhole, ShieldCheck, UserPlus } from 'lucide-react'
import { authApi } from '../api/authApi'
import { useAuth } from '../context/AuthContext'

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [activeTab, setActiveTab] = useState('login')

  // Login state
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)

  // Signup state
  const [fullName, setFullName] = useState('')
  const [organization, setOrganization] = useState('')
  const [signupEmail, setSignupEmail] = useState('')
  const [signupPassword, setSignupPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [signupSubmitting, setSignupSubmitting] = useState(false)
  const [signupError, setSignupError] = useState(null)
  const [signupSuccess, setSignupSuccess] = useState(null)

  const redirectTo = location.state?.from?.pathname || '/'

  if (user) {
    return <Navigate to={redirectTo} replace />
  }

  const switchTab = (tab) => {
    setActiveTab(tab)
    setError(null)
    setSignupError(null)
    if (tab === 'login') {
      setSignupSuccess(null)
    }
  }

  const handleLoginSubmit = async (e) => {
    e.preventDefault()
    if (!identifier.trim() || !password || submitting) return
    setError(null)
    setSubmitting(true)
    try {
      await login(identifier.trim(), password)
      navigate(redirectTo, { replace: true })
    } catch (err) {
      setError(err?.message || 'Invalid username or password.')
    } finally {
      setSubmitting(false)
    }
  }

  const validateSignup = () => {
    if (fullName.trim().length < 2) {
      return 'Full name must be at least 2 characters.'
    }
    if (organization.trim().length < 2) {
      return 'Organization / Hospital name must be at least 2 characters.'
    }
    if (!EMAIL_REGEX.test(signupEmail.trim())) {
      return 'Please enter a valid email address.'
    }
    if (signupPassword.length < 10) {
      return 'Password must be at least 10 characters.'
    }
    if (signupPassword !== confirmPassword) {
      return 'Password and confirm password do not match.'
    }
    return null
  }

  const handleSignupSubmit = async (e) => {
    e.preventDefault()
    if (signupSubmitting) return
    const validationError = validateSignup()
    if (validationError) {
      setSignupError(validationError)
      return
    }
    setSignupError(null)
    setSignupSubmitting(true)
    try {
      const res = await authApi.signup({
        full_name: fullName.trim(),
        organization: organization.trim(),
        email: signupEmail.trim().toLowerCase(),
        password: signupPassword,
        confirm_password: confirmPassword,
      })
      setSignupSuccess(
        res?.message ||
          'Your registration has been submitted successfully. Your account is pending administrator approval.'
      )
      setFullName('')
      setOrganization('')
      setSignupEmail('')
      setSignupPassword('')
      setConfirmPassword('')
    } catch (err) {
      setSignupError(err?.message || 'Registration could not be completed. Please try again.')
    } finally {
      setSignupSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-navy-950 px-4 py-8 text-slate-100">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-navy-900/90 p-8 shadow-2xl">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-white">MedSupply</h1>
            <p className="text-xs font-medium text-cyan-400">Predict. Plan. Prevent.</p>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-400">
            <ShieldCheck className="h-3.5 w-3.5" />
            SIMULATED
          </span>
        </div>

        <div className="mb-5 grid grid-cols-2 rounded-lg border border-slate-800 bg-navy-950 p-1" role="tablist" aria-label="Authentication mode">
          <button
            id="tab-login"
            type="button"
            role="tab"
            aria-selected={activeTab === 'login'}
            aria-controls="panel-login"
            onClick={() => switchTab('login')}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
              activeTab === 'login'
                ? 'bg-electric-500 text-white'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Login
          </button>
          <button
            id="tab-signup"
            type="button"
            role="tab"
            aria-selected={activeTab === 'signup'}
            aria-controls="panel-signup"
            onClick={() => switchTab('signup')}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
              activeTab === 'signup'
                ? 'bg-electric-500 text-white'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Sign Up
          </button>
        </div>

        {activeTab === 'login' ? (
          <div id="panel-login" role="tabpanel" aria-labelledby="tab-login">
            <h2 className="text-lg font-semibold text-slate-100">Sign in to MedSupply</h2>
            <p className="mt-1 text-xs text-slate-400">
              Authenticated HttpOnly session with facility-scoped RBAC.
            </p>

            <form onSubmit={handleLoginSubmit} className="mt-6 space-y-4">
              <div>
                <label htmlFor="login-identifier" className="block text-xs font-medium text-slate-300 mb-1.5">
                  Username or Email
                </label>
                <input
                  id="login-identifier"
                  type="text"
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  autoComplete="username"
                  required
                  placeholder="operator@medsupply.local"
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                />
              </div>

              <div>
                <label htmlFor="login-password" className="block text-xs font-medium text-slate-300 mb-1.5">
                  Password
                </label>
                <input
                  id="login-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                  placeholder="Enter password"
                  className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                />
              </div>

              {error && (
                <div
                  role="alert"
                  className="flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300"
                >
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting || !identifier.trim() || !password}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-electric-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-electric-400 disabled:opacity-50"
              >
                <LockKeyhole className="h-4 w-4" aria-hidden="true" />
                <span>{submitting ? 'Signing in...' : 'Sign In'}</span>
              </button>
            </form>
          </div>
        ) : (
          <div id="panel-signup" role="tabpanel" aria-labelledby="tab-signup">
            <h2 className="text-lg font-semibold text-slate-100">Request MedSupply Access</h2>
            <p className="mt-1 text-xs text-slate-400">
              New accounts start as read-only Viewer and require administrator approval.
            </p>

            {signupSuccess ? (
              <div className="mt-6 space-y-4">
                <div
                  role="status"
                  className="flex items-start gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs text-emerald-300"
                >
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{signupSuccess}</span>
                </div>
                <button
                  type="button"
                  onClick={() => switchTab('login')}
                  className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-700 bg-navy-950 px-4 py-2.5 text-sm font-semibold text-slate-200 hover:border-electric-500/50 hover:text-white"
                >
                  Return to Login
                </button>
              </div>
            ) : (
              <form onSubmit={handleSignupSubmit} className="mt-5 space-y-3.5" noValidate>
                <div>
                  <label htmlFor="signup-full-name" className="block text-xs font-medium text-slate-300 mb-1">
                    Full Name
                  </label>
                  <input
                    id="signup-full-name"
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    autoComplete="name"
                    required
                    placeholder="Dr. Priya Nair"
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="signup-organization" className="block text-xs font-medium text-slate-300 mb-1">
                    Organization / Hospital Name
                  </label>
                  <input
                    id="signup-organization"
                    type="text"
                    value={organization}
                    onChange={(e) => setOrganization(e.target.value)}
                    autoComplete="organization"
                    required
                    placeholder="Metro General Hospital"
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="signup-email" className="block text-xs font-medium text-slate-300 mb-1">
                    Email Address
                  </label>
                  <input
                    id="signup-email"
                    type="email"
                    value={signupEmail}
                    onChange={(e) => setSignupEmail(e.target.value)}
                    autoComplete="email"
                    required
                    placeholder="priya.nair@hospital.org"
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="signup-password" className="block text-xs font-medium text-slate-300 mb-1">
                    Password
                  </label>
                  <input
                    id="signup-password"
                    type="password"
                    value={signupPassword}
                    onChange={(e) => setSignupPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                    placeholder="Minimum 10 characters"
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="signup-confirm-password" className="block text-xs font-medium text-slate-300 mb-1">
                    Confirm Password
                  </label>
                  <input
                    id="signup-confirm-password"
                    type="password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                    placeholder="Re-enter password"
                    className="w-full rounded-lg border border-slate-700 bg-navy-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-electric-500 focus:outline-none"
                  />
                </div>

                {signupError && (
                  <div
                    role="alert"
                    className="flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0" />
                    <span>{signupError}</span>
                  </div>
                )}

                <button
                  type="submit"
                  disabled={signupSubmitting}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-electric-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-electric-400 disabled:opacity-50"
                >
                  <UserPlus className="h-4 w-4" aria-hidden="true" />
                  <span>{signupSubmitting ? 'Submitting...' : 'Submit Registration'}</span>
                </button>
              </form>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
