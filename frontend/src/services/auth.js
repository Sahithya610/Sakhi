import { ApiError, apiRequest, hasApiSession, setApiSession } from './api.js'

async function authRequest(path, options) {
  try {
    const data = await apiRequest('/auth' + path, { ...options, public: path !== '/logout' })
    options?.signal?.throwIfAborted()
    return data
  } catch (error) {
    // Restore the session before another protected write. Never replay the write.
    if (!options?.signal?.aborted && (error.status === 401 || error.status === 403)) setApiSession(null)
    throw error
  }
}

export function requestOtp(phoneNumber, signal) {
  return authRequest('/request-otp', {
    method: 'POST',
    body: { phone_number: phoneNumber },
    signal,
  })
}

function rememberSession(identity) {
  const csrfToken = identity?.csrf_token
  if (typeof csrfToken !== 'string' || !csrfToken.trim() ||
      typeof identity.user_id !== 'string' || !identity.user_id.trim() ||
      typeof identity.expires_at !== 'string' || !Number.isFinite(Date.parse(identity.expires_at)) ||
      typeof identity.onboarding_required !== 'boolean') {
    setApiSession(null)
    throw new ApiError(200, 'invalid_response', 'Missing session information.')
  }
  setApiSession(csrfToken)
  return identity
}

export async function verifyOtp(challengeId, otp, signal) {
  if (typeof otp !== 'string') throw new TypeError('Pass the verification code as a string.')
  const identity = await authRequest('/verify-otp', {
    method: 'POST',
    body: { challenge_id: challengeId, otp },
    signal,
  })
  return rememberSession(identity)
}

export async function login(username, password, signal) {
  return rememberSession(await authRequest('/login', {
    method: 'POST', body: { username, password }, signal,
  }))
}

export async function register(username, password, signal) {
  return rememberSession(await authRequest('/register', {
    method: 'POST', body: { username, password }, signal,
  }))
}

export async function getCurrentUser(signal) {
  return rememberSession(await authRequest('/me', { signal, timezone: 'Asia/Kolkata' }))
}

export async function logout(signal) {
  // A reload clears module state but can leave a valid session cookie.
  if (!hasApiSession()) await getCurrentUser(signal)
  const result = await authRequest('/logout', { method: 'POST', signal })
  if (result !== undefined) throw new ApiError(200, 'invalid_response', 'Logout was not confirmed.')
  setApiSession(null)
}
