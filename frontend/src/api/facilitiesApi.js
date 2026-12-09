import apiClient from './client'

export const facilitiesApi = {
  list: (params) => apiClient.get('/facilities', { params }).then((r) => r.data),
  getAnalyticsDetail: (facilityId, params) =>
    apiClient.get(`/analytics/inventory/${facilityId}`, { params }).then((r) => r.data),
  getInventoryDetail: (facilityId) =>
    apiClient.get(`/inventory/${facilityId}`).then((r) => r.data),
}
