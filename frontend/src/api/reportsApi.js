import apiClient from './client'

export const reportsApi = {
  getOverview: () => apiClient.get('/reports/overview').then((r) => r.data),
  getAuditLogs: (params) => apiClient.get('/reports/audit-logs', { params }).then((r) => r.data),
}
