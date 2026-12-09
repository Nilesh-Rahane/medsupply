import apiClient from './client'

export const procurementApi = {
  generatePlan: (payload = {}) => apiClient.post('/procurement/plan', payload).then((r) => r.data),
  listRecommendations: (params) =>
    apiClient.get('/procurement/recommendations', { params }).then((r) => r.data),
  getRecommendation: (id) =>
    apiClient.get(`/procurement/recommendations/${id}`).then((r) => r.data),
  getSummary: () => apiClient.get('/procurement/summary').then((r) => r.data),
  listOrders: (params) => apiClient.get('/procurement/orders', { params }).then((r) => r.data),
  approve: (id, payload = {}) =>
    apiClient.post(`/procurement/recommendations/${id}/approve`, payload).then((r) => r.data),
  reject: (id, payload) =>
    apiClient.post(`/procurement/recommendations/${id}/reject`, payload).then((r) => r.data),
  placeOrder: (id, payload) =>
    apiClient.post(`/procurement/recommendations/${id}/place-order`, payload).then((r) => r.data),
  receive: (id, payload) =>
    apiClient.post(`/procurement/recommendations/${id}/receive`, payload).then((r) => r.data),
  cancel: (id, payload) =>
    apiClient.post(`/procurement/recommendations/${id}/cancel`, payload).then((r) => r.data),
}
