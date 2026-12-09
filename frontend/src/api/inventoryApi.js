import apiClient from './client'

export const inventoryApi = {
  list: (params) => apiClient.get('/inventory', { params }).then((r) => r.data),
  listMedicines: () => apiClient.get('/medicines').then((r) => r.data),
}
