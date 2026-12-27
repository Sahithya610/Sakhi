// Vite supplies import.meta.env in the app. Node tests use the local default.
export function getApiBaseUrl(env = import.meta.env) {
  const configured = env?.VITE_API_BASE_URL?.trim()
  if (configured) return configured.replace(/\/+$/, '')
  if (env?.PROD) throw new Error('Set VITE_API_BASE_URL for production.')
  return 'http://127.0.0.1:8000/api/v1'
}
