import apiClient from './client'

export const authApi = {
  login: (credentials) => apiClient.post('/auth/login', credentials).then((r) => r.data),
  signup: (payload) => apiClient.post('/auth/signup', payload).then((r) => r.data),
  me: () => apiClient.get('/auth/me').then((r) => r.data),
  logout: () => apiClient.post('/auth/logout').then((r) => r.data),
}
