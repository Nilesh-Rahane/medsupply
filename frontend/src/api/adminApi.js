import apiClient from './client'

export const adminApi = {
  seed: () => apiClient.post('/admin/seed').then((r) => r.data),
  health: () => apiClient.get('/health').then((r) => r.data),
  listUsers: (status) =>
    apiClient.get('/admin/users', { params: status ? { status } : undefined }).then((r) => r.data),
  approveUser: (userId, payload) =>
    apiClient.post(`/admin/users/${userId}/approve`, payload).then((r) => r.data),
  rejectUser: (userId, payload) =>
    apiClient.post(`/admin/users/${userId}/reject`, payload).then((r) => r.data),
  disableUser: (userId, payload) =>
    apiClient.post(`/admin/users/${userId}/disable`, payload).then((r) => r.data),
}
