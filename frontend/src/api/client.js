import axios from 'axios'

let unauthorizedHandler = null

export function registerUnauthorizedHandler(handler) {
  unauthorizedHandler = handler
}

function readCookie(name) {
  if (typeof document === 'undefined' || !document.cookie) return ''
  const match = document.cookie
    .split('; ')
    .find((row) => row.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.split('=').slice(1).join('=')) : ''
}

const DEFAULT_API_BASE_URL = import.meta.env.PROD
  ? '/api/v1'
  : 'http://localhost:8000/api/v1'

const apiClient = axios.create({
  baseURL: (import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL).trim(),
  timeout: 30000,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

apiClient.interceptors.request.use((config) => {
  const method = (config.method || 'get').toLowerCase()
  if (['post', 'put', 'patch', 'delete'].includes(method)) {
    const csrfToken = readCookie('medsupply_csrf')
    if (csrfToken) {
      config.headers = config.headers || {}
      config.headers['X-CSRF-Token'] = csrfToken
    }
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status ?? null
    const requestUrl = error.config?.url || ''
    if (
      status === 401 &&
      unauthorizedHandler &&
      !requestUrl.includes('/auth/login') &&
      !requestUrl.includes('/auth/me')
    ) {
      unauthorizedHandler()
    }
    const backendError = error.response?.data?.error
    const isTimeout = error.code === 'ECONNABORTED' || error.message?.toLowerCase().includes('timeout')
    const normalized = {
      status,
      code: backendError?.code || (isTimeout ? 'TIMEOUT' : 'NETWORK_ERROR'),
      message:
        backendError?.message ||
        error.response?.data?.detail ||
        (isTimeout
          ? 'Request timed out while waiting for the server. Please try again.'
          : error.message) ||
        'An unexpected network error occurred.',
      details: backendError?.details ?? null,
    }
    return Promise.reject(normalized)
  }
)

export default apiClient
