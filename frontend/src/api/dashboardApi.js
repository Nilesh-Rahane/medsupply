import apiClient from './client'

const get = (url, params) => apiClient.get(url, { params }).then((r) => r.data)

export const dashboardApi = {
  getAnalyticsOverview: (params) => get('/analytics/overview', params),
  getAnalyticsInventory: (params) => get('/analytics/inventory', params),
  getConsumptionAnalytics: (params) => get('/analytics/consumption', params),
  getFacilities: (params) => get('/facilities', { page: 1, page_size: 100, ...params }),
  getMedicines: (params) => get('/medicines', { page: 1, page_size: 100, ...params }),
  getExpiryOverview: (params) => get('/expiry/overview', params),
  getExpiryBatches: (params) => get('/expiry/batches', params),
  getSurplusOverview: (params) => get('/surplus/overview', params),
  getSurplusFacilities: (params) => get('/surplus/facilities', params),
  getRedistributionSummary: () => get('/redistribution/summary'),
  getRedistributionRecommendations: (params) => get('/redistribution/recommendations', params),
  getProcurementSummary: () => get('/procurement/summary'),
  getProcurementRecommendations: (params) => get('/procurement/recommendations', params),
  getPredictionsOverview: (horizonDays = 14) =>
    get('/predictions/overview', { horizon_days: horizonDays }),
  getModelPerformance: () => get('/predictions/model-performance'),
  getPairForecast: async (facilityId, medicineId) => {
    if (!facilityId || !medicineId) return null
    try {
      return await get(`/predictions/forecast/${facilityId}/${medicineId}`)
    } catch (err) {
      if (err?.status === 404) return null
      throw err
    }
  },
}
