import apiClient from './client'

export const expiryApi = {
  getOverview: (params) => apiClient.get('/expiry/overview', { params }).then((r) => r.data),
  getBatches: (params) => apiClient.get('/expiry/batches', { params }).then((r) => r.data),
  getCritical: (params) => apiClient.get('/expiry/critical', { params }).then((r) => r.data),
}
