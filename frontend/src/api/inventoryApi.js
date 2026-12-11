import apiClient from './client'

export const inventoryApi = {
  list: (params) => apiClient.get('/inventory', { params }).then((r) => r.data),
  getByFacility: (facilityId) => apiClient.get(`/inventory/${facilityId}`).then((r) => r.data),
  listMedicines: (params = { page: 1, page_size: 100 }) =>
    apiClient.get('/medicines', { params }).then((r) => r.data),
  createMedicine: (payload) => apiClient.post('/medicines', payload).then((r) => r.data),
  updateMedicine: (id, payload) => apiClient.put(`/medicines/${id}`, payload).then((r) => r.data),
  receiveStock: (payload, idempotencyKey) =>
    apiClient
      .post('/inventory/receive', payload, { headers: { 'Idempotency-Key': idempotencyKey } })
      .then((r) => r.data),
  issueStock: (payload, idempotencyKey) =>
    apiClient
      .post('/inventory/outward', payload, { headers: { 'Idempotency-Key': idempotencyKey } })
      .then((r) => r.data),
  adjustStock: (payload, idempotencyKey) =>
    apiClient
      .post('/inventory/adjust', payload, { headers: { 'Idempotency-Key': idempotencyKey } })
      .then((r) => r.data),
  listMovements: (params) => apiClient.get('/inventory/movements', { params }).then((r) => r.data),
}
