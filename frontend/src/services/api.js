import { getApiBaseUrl } from '../config/api.js'

export class ApiError extends Error {
  constructor(status, code, message, details = [], retryAfter = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.retryAfter = retryAfter
  }
}

export async function apiRequest(path, { method = 'GET', body, csrfToken, signal } = {}) {
  const url = getApiBaseUrl() + path
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken

  let response
  try {
    response = await fetch(url, {
      method,
      signal,
      credentials: 'include',
      cache: 'no-store',
      redirect: 'error',
      headers,
      body: JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'Could not reach the service.')
  }

  if (response.status === 204) return
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = data?.error
    throw new ApiError(
      response.status,
      error?.code ?? response.headers.get('X-Error-Code') ?? 'http_error',
      error?.message ?? 'Request failed.',
      error?.details,
      response.headers.get('Retry-After'),
    )
  }
  if (data === null) {
    throw new ApiError(response.status, 'invalid_response', 'Expected a JSON response.')
  }
  return data
}
