import apiClient from './client'

export const adminApi = {
  seed: () => apiClient.post('/admin/seed').then((r) => r.data),
  health: () => apiClient.get('/health').then((r) => r.data),
}
