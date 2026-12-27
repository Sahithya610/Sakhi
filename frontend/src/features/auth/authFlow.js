import { ApiError } from '../../services/api.js'
import { verifyOtp, logout } from '../../services/auth.js'
import { requestChallenge, requestErrorMessage } from './requestChallenge.js'

function messageFor(action, error) {
  if (action === 'request' || action === 'resend') return requestErrorMessage(error)
  if (action === 'logout') return 'We couldn’t confirm logout. Check your connection and try again.'
  if (error instanceof ApiError) {
    if (error.code === 'invalid_otp') {
      return 'That code is incorrect or has expired. Please try again or request a new code.'
    }
    switch (error.status) {
      case 422: return 'Check the digits or request a new code.'
      case 429: return 'Too many attempts. Please wait before trying again.'
      case 503: return 'Verification is unavailable. Please try again later.'
      case 403:
      case 0: return 'Unable to connect. Check your connection and the local demo address, then try again.'
    }
  }
  return 'We couldn’t confirm verification. Please try again.'
}

// One flow per mounted screen. Only the active request may publish a result.
export function createAuthFlow(onChange) {
  let state = {}
  let active

  function update(next) {
    state = next
    onChange(next)
  }

  function cancel() {
    active?.abort()
    active = undefined
  }

  async function run(action, operation) {
    if (active) return
    const previous = state
    const request = new AbortController()
    active = request
    update({ ...previous, pending: action, error: '' })
    let next
    try {
      next = await operation(request.signal)
    } catch (error) {
      next = action === 'logout' && error.status === 401
        ? {}
        : { ...previous, error: messageFor(action, error) }
    }
    if (request.signal.aborted) return
    active = undefined
    update(next)
  }

  return {
    cancel,
    reset() {
      cancel()
      update({})
    },
    clearError() {
      if (state.error) update({ ...state, error: '' })
    },
    request(number) {
      if (state.identity || Date.now() < Date.parse(state.challenge?.resend_at)) return
      return run(state.challenge ? 'resend' : 'request', async signal => ({
        challenge: await requestChallenge(number, signal),
      }))
    },
    verify(code) {
      const { challenge } = state
      if (!challenge || Date.now() >= Date.parse(challenge.expires_at)) return
      return run('verify', async signal => {
        const identity = await verifyOtp(challenge.challenge_id, code, signal)
        // Keep the session-bound CSRF token in the service only.
        return { identity: { user_id: identity.user_id, onboarding_required: identity.onboarding_required } }
      })
    },
    signOut() {
      if (!state.identity) return
      return run('logout', async signal => {
        await logout(signal)
        return {}
      })
    },
  }
}
