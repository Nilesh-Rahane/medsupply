import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import ProtectedRoute from './components/auth/ProtectedRoute'
import AppShell from './components/layout/AppShell'
import { AuthProvider } from './context/AuthContext'
import AdminUsersPage from './pages/AdminUsersPage'
import AssistantPage from './pages/AssistantPage'
import DashboardPage from './pages/DashboardPage'
import ExpiryIntelligencePage from './pages/ExpiryIntelligencePage'
import FacilitiesPage from './pages/FacilitiesPage'
import InventoryPage from './pages/InventoryPage'
import LoginPage from './pages/LoginPage'
import ProcurementPage from './pages/ProcurementPage'
import RedistributionPage from './pages/RedistributionPage'
import ReportsPage from './pages/ReportsPage'
import StockoutIntelligencePage from './pages/StockoutIntelligencePage'

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route element={<AppShell />}>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/facilities" element={<FacilitiesPage />} />
              <Route path="/inventory" element={<InventoryPage />} />
              <Route path="/stockout-intelligence" element={<StockoutIntelligencePage />} />
              <Route path="/expiry-intelligence" element={<ExpiryIntelligencePage />} />
              <Route path="/redistribution" element={<RedistributionPage />} />
              <Route path="/procurement" element={<ProcurementPage />} />
              <Route path="/assistant" element={<AssistantPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route element={<ProtectedRoute allowedRoles={['admin']} />}>
                <Route path="/admin/users" element={<AdminUsersPage />} />
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}
