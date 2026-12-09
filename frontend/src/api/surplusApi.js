import apiClient from './client'

export const surplusApi = {
  getOverview: (params) => apiClient.get('/surplus/overview', { params }).then((r) => r.data),
  getFacilities: (params) => apiClient.get('/surplus/facilities', { params }).then((r) => r.data),
}
