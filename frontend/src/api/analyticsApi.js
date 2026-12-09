import apiClient from './client'

export const analyticsApi = {
  getOverview: (params) => apiClient.get('/analytics/overview', { params }).then((r) => r.data),
  getInventory: (params) => apiClient.get('/analytics/inventory', { params }).then((r) => r.data),
  getFacilityInventory: (facilityId, params) =>
    apiClient.get(`/analytics/inventory/${facilityId}`, { params }).then((r) => r.data),
  getMedicineAnalytics: (medicineId, params) =>
    apiClient.get(`/analytics/medicine/${medicineId}`, { params }).then((r) => r.data),
  getConsumption: (params) => apiClient.get('/analytics/consumption', { params }).then((r) => r.data),
}
