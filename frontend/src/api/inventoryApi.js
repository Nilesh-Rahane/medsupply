import apiClient from './client'

export const inventoryApi = {
  list: (params) => apiClient.get('/inventory', { params }).then((r) => r.data),
  getByFacility: (facilityId) => apiClient.get(`/inventory/${facilityId}`).then((r) => r.data),
  listMedicines: (params = { page: 1, page_size: 100 }) =>
    apiClient.get('/medicines', { params }).then((r) => r.data),
}
