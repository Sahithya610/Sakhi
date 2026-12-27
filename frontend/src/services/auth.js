import { ApiError, apiRequest } from './api.js'

// Only the browser handles the HttpOnly session cookie.
let csrfToken

async function authRequest(path, options) {
  try {
    const data = await apiRequest('/auth' + path, options)
    options?.signal?.throwIfAborted()
    return data
  } catch (error) {
    // Restore the session before another protected write. Never replay the write.
    if (!options?.signal?.aborted && (error.status === 401 || error.status === 403)) csrfToken = undefined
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
  csrfToken = identity?.csrf_token
  if (typeof csrfToken !== 'string' || !csrfToken.trim() || !identity.user_id ||
      typeof identity.onboarding_required !== 'boolean') {
    csrfToken = undefined
    throw new ApiError(200, 'invalid_response', 'Missing session information.')
  }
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

export async function getCurrentUser(signal) {
  return rememberSession(await authRequest('/me', { signal }))
}

export async function logout(signal) {
  // A reload clears module state but can leave a valid session cookie.
  if (!csrfToken) await getCurrentUser(signal)
  await authRequest('/logout', { method: 'POST', csrfToken, signal })
  csrfToken = undefined
}
