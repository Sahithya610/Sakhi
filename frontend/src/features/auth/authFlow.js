import { ApiError, setApiSession, watchSessionIssues } from '../../services/api.js'
import { getCurrentUser, login, register, verifyOtp, logout } from '../../services/auth.js'
import { requestChallenge, requestErrorMessage } from './requestChallenge.js'

function messageFor(action, error) {
  if (action === 'login' || action === 'register') {
    switch (error.status) {
      case 401: return 'Check your username and password and try again.'
      case 409: return 'That username is unavailable. Choose another one.'
      case 422: return 'Check your username and password and try again.'
      case 429: return 'Too many attempts. Please wait before trying again.'
      case 503: return 'Sign-in and registration are unavailable. Please try again later.'
      case 403:
      case 0: return 'Unable to connect. Check your connection and the local demo address, then try again.'
      default: return 'Something went wrong. Please try again.'
    }
  }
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

function authenticated({ user_id, display_name, onboarding_required, expires_at }) {
  const name = typeof display_name === 'string' ? display_name.trim() : ''
  return { status: 'authenticated', identity: { user_id, display_name: name, onboarding_required, expires_at } }
}

export function watchExpiry(identity, expire) {
  if (!identity) return
  let timer
  function check() {
    clearTimeout(timer)
    const remaining = Date.parse(identity.expires_at) - Date.now()
    if (remaining <= 0) expire(identity)
    // The demo lifetime can exceed the browser's maximum timeout.
    else timer = setTimeout(check, Math.min(remaining, 2147483647))
  }
  check()
  window.addEventListener('pageshow', check)
  return () => {
    clearTimeout(timer)
    window.removeEventListener('pageshow', check)
  }
}

// Defer the request until StrictMode has finished its setup/cleanup rehearsal.
export function startSessionCheck(flow) {
  const unsubscribe = watchSessionIssues(flow.handleIssue)
  const timer = setTimeout(flow.restore, 0)
  return () => {
    clearTimeout(timer)
    unsubscribe()
    flow.cancel()
  }
}

export function createAuthFlow(onChange, onLogout) {
  let state = { status: 'guest' }
  let active

  function update(next) {
    state = { status: 'guest', ...next }
    onChange(state)
  }

  function cancel() {
    active?.abort()
    active = undefined
  }

  function expire(identity = state.identity) {
    if (!identity || identity !== state.identity) return
    cancel()
    setApiSession(null)
    update({ expired: true })
  }

  async function refreshAfterForbidden(signal, action) {
    try {
      const restored = authenticated(await getCurrentUser(signal))
      if (restored.identity.user_id !== state.identity.user_id) return restored
      const error = action === 'logout'
        ? 'Logout was blocked. Check the app address and try logging out again.'
        : 'Access was blocked. Check the app address and try the action again.'
      return { ...restored, error, retryLogout: action === 'logout' }
    } catch (error) {
      if (error.status === 401) return { expired: true }
      return { status: 'check-error' }
    }
  }

  function handleIssue(status) {
    if (!state.identity) return
    if (status === 401) expire()
    else if (status === 403) run('refresh', signal => refreshAfterForbidden(signal))
  }

  async function run(action, operation) {
    // A user action takes precedence over an outstanding read.
    if (active?.action === 'restore' && action !== 'restore') cancel()
    if (active) return
    const previous = state
    const request = new AbortController()
    active = { action, abort: () => request.abort() }
    if (action === 'restore') {
      onChange({ status: 'checking', pending: action })
    } else {
      onChange({ ...previous, pending: action, error: '' })
    }
    let next
    try {
      next = await operation(request.signal)
    } catch (error) {
      if (error.status === 401 && action !== 'login' && action !== 'register') next = previous.identity ? { expired: true } : {}
      else if (action === 'logout' && error.status === 403) next = await refreshAfterForbidden(request.signal, action)
      else if (action === 'restore') next = { status: 'check-error' }
      else next = { ...previous, error: messageFor(action, error), retryLogout: action === 'logout' }
    }
    if (request.signal.aborted) return
    active = undefined
    if (action === 'logout' && !next.identity && next.status !== 'check-error') onLogout?.()
    update(next)
  }

  return {
    cancel,
    expire,
    handleIssue,
    async verifySetup(signal) {
      const owner = state.identity
      if (!owner || active) throw new Error('Session unavailable')
      try {
        const next = authenticated(await getCurrentUser(signal))
        signal.throwIfAborted()
        if (owner !== state.identity || active) throw new Error('Session changed')
        if (next.identity.user_id !== owner.user_id) {
          expire(owner)
          throw new Error('Account changed')
        }
        if (next.identity.onboarding_required) throw new Error('Setup still required')
        update(next)
      } catch (error) {
        if (!signal.aborted && owner === state.identity) {
          if (error.status === 401) expire(owner)
          else if (error.status === 403 || error.code === 'invalid_response') {
            update({ status: 'check-error' })
          }
        }
        throw error
      }
    },
    restore() {
      return run('restore', async signal => authenticated(await getCurrentUser(signal)))
    },
    reset() {
      cancel()
      update({})
    },
    clearError() {
      if (state.error) update({ ...state, error: '' })
    },
    login(username, password) {
      if (!state.identity) return run('login', async signal =>
        authenticated(await login(username, password, signal)))
    },
    register(username, password) {
      if (!state.identity) return run('register', async signal =>
        authenticated(await register(username, password, signal)))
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
      return run('verify', async signal =>
        authenticated(await verifyOtp(challenge.challenge_id, code, signal)))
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
