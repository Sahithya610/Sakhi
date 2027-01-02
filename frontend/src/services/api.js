import { getApiBaseUrl } from '../config/api.js'

// Each session gets a distinct object, even if the same person signs in again.
let session
let sessionIssue

export function setApiSession(csrfToken) {
  session = csrfToken ? { csrfToken } : undefined
}

export function hasApiSession() {
  return Boolean(session)
}

export function watchSessionIssues(listener) {
  sessionIssue = listener
  return () => {
    if (sessionIssue === listener) sessionIssue = undefined
  }
}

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

export async function apiRequest(path, options = {}) {
  // Login and restoration manage their own errors. Private results belong
  // only to the session that initiated the request.
  const owner = options.public ? undefined : session
  if (!options.public && !owner) throw new ApiError(401, 'unauthorized', 'Sign in to continue.')
  let result
  try {
    result = await send(path, options, owner)
  } catch (error) {
    if (owner && owner !== session) throw new ApiError(0, 'stale_session', 'Session changed.')
    if (owner && !options.signal?.aborted && (error.status === 401 || error.status === 403)) {
      setApiSession(null)
      if (path !== '/auth/logout') sessionIssue?.(error.status)
    }
    throw error
  }
  if (owner && owner !== session) throw new ApiError(0, 'stale_session', 'Session changed.')
  return result
}

async function send(path, { method = 'GET', body, signal, timezone, responseType }, owner) {
  const url = getApiBaseUrl() + path
  const headers = {}
  if (timezone) headers['X-Timezone'] = timezone
  const multipart = body instanceof FormData
  if (body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
  if (owner && method !== 'GET') headers['X-CSRF-Token'] = owner.csrfToken

  let response
  try {
    response = await fetch(url, {
      method,
      signal,
      credentials: 'include',
      cache: 'no-store',
      redirect: 'error',
      headers,
      body: multipart ? body : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'Could not reach the service.')
  }

  if (response.ok && responseType === 'mp3') {
    if (response.status === 200 && response.headers.get('Content-Type')?.split(';')[0] === 'audio/mpeg') {
      const audio = await response.blob().catch(() => null)
      if (audio?.size) return audio
    }
    throw new ApiError(response.status, 'invalid_audio', 'Playback was interrupted.')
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
