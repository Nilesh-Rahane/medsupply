import apiClient from './client'

export const predictionsApi = {
  run: (payload = {}) => apiClient.post('/predictions/run', payload).then((r) => r.data),
  getOverview: (params) => apiClient.get('/predictions/overview', { params }).then((r) => r.data),
  list: (params) => apiClient.get('/predictions', { params }).then((r) => r.data),
  getById: (predictionId) => apiClient.get(`/predictions/${predictionId}`).then((r) => r.data),
  getByFacility: (facilityId, params) =>
    apiClient.get(`/predictions/facility/${facilityId}`, { params }).then((r) => r.data),
  getByMedicine: (medicineId, params) =>
    apiClient.get(`/predictions/medicine/${medicineId}`, { params }).then((r) => r.data),
  getPairForecast: (facilityId, medicineId) =>
    apiClient.get(`/predictions/forecast/${facilityId}/${medicineId}`).then((r) => r.data),
  getModelPerformance: () => apiClient.get('/predictions/model-performance').then((r) => r.data),
}
