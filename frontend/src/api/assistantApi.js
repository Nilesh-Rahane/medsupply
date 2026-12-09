import apiClient from './client'

const buildHeaders = (token) =>
  token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : undefined

const ASSISTANT_CHAT_TIMEOUT_MS = 75000

export const assistantApi = {
  getHealth: () => apiClient.get('/assistant/health').then((r) => r.data),
  getRagStatus: (token) =>
    apiClient
      .get('/assistant/rag/status', { headers: buildHeaders(token) })
      .then((r) => r.data),
  getSuggestions: (token) =>
    apiClient
      .get('/assistant/suggestions', { headers: buildHeaders(token) })
      .then((r) => r.data),
  chat: (payload, token) =>
    apiClient
      .post('/assistant/chat', payload, {
        headers: buildHeaders(token),
        timeout: ASSISTANT_CHAT_TIMEOUT_MS,
      })
      .then((r) => r.data),
  query: (payload, token) =>
    apiClient
      .post('/assistant/chat', payload, {
        headers: buildHeaders(token),
        timeout: ASSISTANT_CHAT_TIMEOUT_MS,
      })
      .then((r) => r.data),
}
