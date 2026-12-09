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

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1',
  timeout: 15000,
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
    const normalized = {
      status,
      code: backendError?.code || (error.code === 'ECONNABORTED' ? 'TIMEOUT' : 'NETWORK_ERROR'),
      message:
        backendError?.message ||
        error.response?.data?.detail ||
        error.message ||
        'An unexpected network error occurred.',
      details: backendError?.details ?? null,
    }
    return Promise.reject(normalized)
  }
)

export default apiClient
