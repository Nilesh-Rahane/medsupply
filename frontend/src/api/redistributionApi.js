import apiClient from './client'

export const redistributionApi = {
  optimize: (payload = {}) => apiClient.post('/redistribution/optimize', payload).then((r) => r.data),
  listRecommendations: (params) =>
    apiClient.get('/redistribution/recommendations', { params }).then((r) => r.data),
  getRecommendation: (id) =>
    apiClient.get(`/redistribution/recommendations/${id}`).then((r) => r.data),
  getSummary: () => apiClient.get('/redistribution/summary').then((r) => r.data),
  listProposals: (params) => apiClient.get('/redistribution/proposals', { params }).then((r) => r.data),
  approve: (id, payload = {}) =>
    apiClient.post(`/redistribution/recommendations/${id}/approve`, payload).then((r) => r.data),
  reject: (id, payload) =>
    apiClient.post(`/redistribution/recommendations/${id}/reject`, payload).then((r) => r.data),
  cancel: (id, payload) =>
    apiClient.post(`/redistribution/recommendations/${id}/cancel`, payload).then((r) => r.data),
  dispatch: (id, payload) =>
    apiClient.post(`/redistribution/recommendations/${id}/dispatch`, payload).then((r) => r.data),
  complete: (id, payload) =>
    apiClient.post(`/redistribution/recommendations/${id}/complete`, payload).then((r) => r.data),
  getAuditTrail: (id, params) =>
    apiClient.get(`/audit/transfer/${id}`, { params }).then((r) => r.data),
}
