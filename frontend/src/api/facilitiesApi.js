import apiClient from './client'

export const facilitiesApi = {
  list: (params) => apiClient.get('/facilities', { params }).then((r) => r.data),
  getById: (id) => apiClient.get(`/facilities/${id}`).then((r) => r.data),
}
