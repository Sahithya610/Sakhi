import test from 'node:test'
import assert from 'node:assert/strict'
import { getApiBaseUrl } from '../src/config/api.js'
import { ApiError, apiRequest, hasApiSession, watchSessionIssues } from '../src/services/api.js'
import { requestOtp, verifyOtp, getCurrentUser, logout } from '../src/services/auth.js'
import { requestChallenge, requestErrorMessage } from '../src/features/auth/requestChallenge.js'
import { remainingSeconds } from '../src/utils/verification.js'
import { createAuthFlow, startSessionCheck } from '../src/features/auth/authFlow.js'
import { passwordErrors } from '../src/features/auth/passwordFields.js'
import { translate } from '../src/i18n/translate.js'

const base = 'http://127.0.0.1:8000/api/v1/auth'
const challenge = {
  challenge_id: '00000000-0000-4000-8000-000000000031',
  delivery: 'simulated',
  sms_sent: true,
  whatsapp_sent: true,
  expires_at: '2026-12-23T10:05:00Z',
  resend_at: '2026-12-23T10:01:00Z',
}
const identity = {
  user_id: '00000000-0000-4000-8000-000000000032',
  display_name: 'Test user',
  phone_number: '+919876543210',
  phone_verified_at: '2026-12-23T10:01:00Z',
  onboarding_required: true,
  csrf_token: 'test-only',
  expires_at: '2027-01-22T10:01:00Z',
}

function mockRequests(t, ...responses) {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, ...options })
    const next = responses.shift()
    if (next instanceof Error) throw next
    return next
  })
  return calls
}

test('short login passwords stay valid without weakening registration', () => {
  const fields = { username: ' Founder_2 ', password: crypto.randomUUID().slice(0, 5) }
  assert.deepEqual(passwordErrors(fields, false), {})
  assert.ok(passwordErrors(fields, true).password)
  for (const username of ['ab', 'a b', 'a'.repeat(33), 'ವ್ಯಾಪಾರ', 'abc!']) {
    assert.ok(passwordErrors({ ...fields, username }, false).username)
  }
  for (const password of [' '.repeat(15), 'a'.repeat(14), 'a'.repeat(129)]) {
    assert.ok(passwordErrors({ ...fields, password }, true).password)
  }
  for (const password of ['😀'.repeat(15), 'a'.repeat(128)]) {
    assert.ok(passwordErrors({ ...fields, password, confirmation: '' }, true).confirmation)
    assert.deepEqual(passwordErrors({ ...fields, password, confirmation: password }, true), {})
  }
})

for (const action of ['login', 'register']) {
  test(action + ' creates one session and keeps credentials out of shared state', async t => {
    const result = { ...identity, phone_number: null, phone_verified_at: null, onboarding_required: action === 'register' }
    const calls = mockRequests(t, Response.json(result, { status: action === 'login' ? 200 : 201 }),
      Response.json(result), new Response(null, { status: 204 }))
    let state
    const flow = createAuthFlow(next => { state = next })
    const password = ' ' + crypto.randomUUID() + ' '
    const promise = flow[action]('founder', password)
    assert.equal(state.pending, action)
    flow[action]('founder', password)
    await promise
    assert.equal(calls.length, 1)
    const request = calls[0]
    assert.equal(request.url, base + '/' + action)
    assert.equal(request.method, 'POST')
    assert.equal(request.credentials, 'include')
    assert.equal(request.cache, 'no-store')
    assert.deepEqual(JSON.parse(request.body), { username: 'founder', password })
    assert.equal(request.headers['X-CSRF-Token'], undefined)
    assert.equal(state.identity.onboarding_required, result.onboarding_required)
    assert.ok(!JSON.stringify(state).includes(password))
    await flow.restore()
    assert.equal(state.status, 'authenticated')
    await flow.signOut()
    assert.equal(calls[2].headers['X-CSRF-Token'], result.csrf_token)
    assert.equal(state.status, 'guest')
  })
}

test('password failures stay on the form with localized, safe retry feedback', async t => {
  const statuses = [401, 409, 422, 429, 503, 403, 500, 0]
  const calls = mockRequests(t, ...statuses.map(status => status
    ? Response.json({ error: { message: 'private detail' } }, { status }) : new TypeError()))
  let state
  const flow = createAuthFlow(next => { state = next })
  for (const status of statuses) {
    await flow[status === 409 ? 'register' : 'login']('founder', crypto.randomUUID())
    assert.equal(state.status, 'guest')
    assert.ok(state.error && !state.expired && !state.error.includes('private detail'))
    for (const locale of ['te-IN', 'hi-IN', 'kn-IN']) assert.notEqual(translate(locale, state.error), state.error)
  }
  assert.equal(calls.length, statuses.length)
})

test('local demo sends the country prefix once and keeps the complete challenge', async t => {
  const calls = mockRequests(t, Response.json(challenge), Response.json({}))
  const result = await requestChallenge('9876543210')
  assert.deepEqual(JSON.parse(calls[0].body), { phone_number: identity.phone_number })
  assert.deepEqual(result, challenge)
  assert.equal(remainingSeconds(Date.parse(result.resend_at), Date.parse('2026-12-23T10:00:43Z')), 17)
  await assert.rejects(requestChallenge('9876543210'), { code: 'invalid_response' })
})

test('mobile request errors give safe guidance without automatic retries', async t => {
  const cases = [
    [422, /check your mobile number/], [429, /wait before/], [503, /unavailable/],
    [403, /local demo address/], [500, /Something went wrong/], [0, /connection/],
  ]
  const calls = mockRequests(t, ...cases.map(([status]) => status
    ? Response.json({ error: { message: 'private details' } }, { status })
    : new TypeError('private details')))
  for (const [, expected] of cases) {
    await assert.rejects(requestChallenge('9876543210'), error => {
      const message = requestErrorMessage(error)
      assert.match(message, expected)
      assert.doesNotMatch(message, /private details/)
      return true
    })
  }
  assert.equal(calls.length, cases.length)
})

function demoFlow() {
  let state
  const flow = createAuthFlow(next => { state = next })
  return { flow, current: () => state }
}

function availableChallenge() {
  return { ...challenge, resend_at: new Date(Date.now() - 1000).toISOString(),
    expires_at: new Date(Date.now() + 60000).toISOString() }
}

const signedIn = {
  status: 'authenticated',
  identity: { user_id: identity.user_id, display_name: identity.display_name, onboarding_required: true, expires_at: identity.expires_at },
}

test('protected 401 ends the session but a network error does not', async t => {
  const { flow, current } = demoFlow()
  t.after(watchSessionIssues(flow.handleIssue))
  mockRequests(t, Response.json(identity), new TypeError(), new Response(null, { status: 401 }))
  await flow.restore()
  await assert.rejects(apiRequest('/businesses/me'), { code: 'network_error' })
  assert.deepEqual(current(), signedIn)
  await assert.rejects(apiRequest('/businesses/me'), { status: 401 })
  assert.deepEqual(current(), { status: 'guest', expired: true })
  assert.equal(hasApiSession(), false)
})

test('a forbidden write refreshes CSRF without replaying the mutation', async t => {
  const { flow, current } = demoFlow()
  t.after(watchSessionIssues(flow.handleIssue))
  const calls = mockRequests(t, Response.json(identity), new Response(null, { status: 403 }),
    Response.json({ ...identity, csrf_token: 'fresh' }), new Response(null, { status: 204 }))
  await flow.restore()
  await assert.rejects(apiRequest('/businesses/me/opening-cash', { method: 'PUT' }), { status: 403 })
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(current().status, 'authenticated')
  assert.equal(calls[1].headers['X-CSRF-Token'], identity.csrf_token)
  assert.equal(calls[2].url, base + '/me')
  await flow.signOut()
  assert.equal(calls[3].headers['X-CSRF-Token'], 'fresh')
  assert.deepEqual(calls.map(call => call.method), ['GET', 'PUT', 'GET', 'POST'])
})

test('logout blocks duplicates, refreshes after 403 and requires a deliberate retry', async t => {
  const { flow, current } = demoFlow()
  const calls = mockRequests(t, Response.json(identity), new Response(null, { status: 403 }),
    Response.json(identity), new Response(null, { status: 204 }))
  await flow.restore()
  await Promise.all([flow.signOut(), flow.signOut()])
  assert.equal(calls.length, 3)
  assert.ok(current().error)
  assert.equal(current().status, 'authenticated')
  await flow.signOut()
  assert.equal(current().status, 'guest')
  assert.equal(hasApiSession(), false)
})

test('late private data, old timers and late 401 cannot affect a subsequent session', async t => {
  const { flow, current } = demoFlow()
  t.after(watchSessionIssues(flow.handleIssue))
  const read = Promise.withResolvers()
  const denied = Promise.withResolvers()
  mockRequests(t, Response.json(identity), read.promise, denied.promise,
    new Response(null, { status: 204 }), Response.json(identity))
  await flow.restore()
  const old = current().identity
  const data = apiRequest('/businesses/me')
  const stale = apiRequest('/products')
  await flow.signOut()
  await flow.restore()
  flow.expire(old)
  read.resolve(Response.json({}))
  denied.resolve(new Response(null, { status: 401 }))
  await assert.rejects(data, { code: 'stale_session' })
  await assert.rejects(stale, { code: 'stale_session' })
  assert.deepEqual(current(), signedIn)
  flow.expire(current().identity)
  assert.equal(hasApiSession(), false)
  assert.equal(current().expired, true)
})

test('StrictMode setup, cleanup and setup make one session check and restore logout CSRF', async t => {
  const calls = mockRequests(t, Response.json(identity), new Response(null, { status: 204 }))
  const { flow, current } = demoFlow()
  startSessionCheck(flow)()
  const dispose = startSessionCheck(flow)
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.deepEqual(current(), signedIn)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, base + '/me')
  assert.equal(calls[0].credentials, 'include')
  assert.equal(calls[0].cache, 'no-store')
  assert.equal(calls[0].headers['X-Timezone'], 'Asia/Kolkata')
  await flow.signOut()
  assert.equal(calls[1].headers['X-CSRF-Token'], identity.csrf_token)
  assert.deepEqual(current(), { status: 'guest' })
  dispose()
})

test('401 forgets identity and CSRF, while other failures allow deliberate retry', async t => {
  const unauthorized = () => new Response(null, { status: 401 })
  const calls = mockRequests(t, Response.json(identity), unauthorized(), unauthorized(),
    new TypeError(), new Response(null, { status: 503 }), new Response(null, { status: 403 }),
    Response.json({ ...identity, expires_at: 'invalid' }),
    Response.json({ ...identity, onboarding_required: false }))
  const { flow, current } = demoFlow()
  await flow.restore()
  await flow.restore()
  assert.deepEqual(current(), { status: 'guest', expired: true })
  await assert.rejects(logout(), { status: 401 })
  assert.equal(calls[2].url, base + '/me')
  for (let i = 0; i < 4; i++) {
    const pending = flow.restore()
    assert.equal(current().status, 'checking')
    await pending
    assert.equal(current().status, 'check-error')
  }
  await flow.restore()
  assert.equal(current().status, 'authenticated')
  assert.equal(current().identity.onboarding_required, false)
  assert.equal(calls.length, 8)
})

test('late session responses cannot replace a login, clear newer CSRF or undo logout', async t => {
  const first = Promise.withResolvers()
  const second = Promise.withResolvers()
  const calls = mockRequests(t, Response.json(availableChallenge()), first.promise,
    Response.json(identity), second.promise, new Response(null, { status: 204 }))
  const { flow, current } = demoFlow()
  await flow.request('9876543210')
  const beforeLogin = flow.restore()
  await flow.restore()
  await flow.verify('001234')
  first.resolve(new Response(null, { status: 401 }))
  await beforeLogin
  assert.deepEqual(current(), signedIn)
  const beforeLogout = flow.restore()
  await flow.signOut()
  second.resolve(Response.json(identity))
  await beforeLogout
  assert.deepEqual(current(), { status: 'guest' })
  assert.equal(calls.length, 5)
  assert.equal(calls[4].headers['X-CSRF-Token'], identity.csrf_token)
  assert.ok(calls[1].signal.aborted && calls[3].signal.aborted)
})

test('verify once, retain minimal identity, and allow deliberate logout retry', async t => {
  const calls = mockRequests(t, Response.json(availableChallenge()), Response.json(identity),
    new TypeError(), new Response(null, { status: 204 }))
  const { flow, current } = demoFlow()
  await flow.request('9876543210')
  const pending = flow.verify('001234')
  assert.equal(current().pending, 'verify')
  flow.verify('001234')
  flow.request('9876543210')
  await pending
  assert.equal(calls.length, 2)
  assert.deepEqual(JSON.parse(calls[1].body), { challenge_id: challenge.challenge_id, otp: '001234' })
  assert.deepEqual(current(), signedIn)
  await flow.signOut()
  assert.ok(current().identity)
  assert.match(current().error, /logout/)
  await flow.signOut()
  assert.deepEqual(current(), { status: 'guest' })
  assert.equal(calls.length, 4)
})

test('verification errors preserve the challenge without guessing expiry or attempts', async t => {
  const first = availableChallenge()
  const calls = mockRequests(t, Response.json(first),
    Response.json({ error: { code: 'invalid_otp' } }, { status: 400 }),
    Response.json({ error: { code: 'rate_limited' } }, { status: 429 }),
    new TypeError(), Response.json({}))
  const { flow, current } = demoFlow()
  await flow.request('9876543210')
  for (const expected of [/incorrect or has expired/, /wait/, /connect/, /confirm verification/]) {
    await flow.verify('001234')
    assert.match(current().error, expected)
    assert.deepEqual(current().challenge, first)
    assert.equal(current().identity, undefined)
  }
  assert.equal(calls.length, 5)
})

test('expired challenges block verification, failed resend preserves state, replacement resets both timers', async t => {
  const first = { ...availableChallenge(), expires_at: new Date(Date.now() - 1).toISOString() }
  const replacement = { ...availableChallenge(), challenge_id: '00000000-0000-4000-8000-000000000033',
    resend_at: new Date(Date.now() + 30000).toISOString() }
  const calls = mockRequests(t, Response.json(first), new TypeError(),
    Response.json(replacement), Response.json(identity))
  const { flow, current } = demoFlow()
  await flow.request('9876543210')
  await flow.verify('001234')
  assert.equal(calls.length, 1)
  await flow.request('9876543210')
  assert.deepEqual(current().challenge, first)
  assert.ok(current().error)
  const resend = flow.request('9876543210')
  assert.equal(current().pending, 'resend')
  flow.request('9876543210')
  await resend
  assert.deepEqual(current(), { status: 'guest', challenge: replacement })
  await flow.request('9876543210')
  assert.equal(calls.length, 3)
  await flow.verify('001234')
  assert.equal(JSON.parse(calls[3].body).challenge_id, replacement.challenge_id)
})

test('a late resend cannot overwrite a new number’s challenge even if fetch ignores abort', async t => {
  let finish
  const delayed = new Promise(resolve => { finish = resolve })
  const newer = { ...availableChallenge(), challenge_id: '00000000-0000-4000-8000-000000000034' }
  const calls = mockRequests(t, Response.json(availableChallenge()), delayed, Response.json(newer))
  const { flow, current } = demoFlow()
  await flow.request('9876543210')
  const pending = flow.request('9876543210')
  flow.reset()
  assert.equal(calls[1].signal.aborted, true)
  await flow.request('9876543211')
  finish(Response.json(availableChallenge()))
  await pending
  assert.deepEqual(current(), { status: 'guest', challenge: newer })
})

test('local default, configurable public URL and no production fallback', () => {
  assert.equal(getApiBaseUrl({ DEV: true }) + '/auth', base)
  assert.equal(getApiBaseUrl({ VITE_API_BASE_URL: 'https://example.test/api/v1/' }),
    'https://example.test/api/v1')
  assert.throws(() => getApiBaseUrl({ PROD: true }), /VITE_API_BASE_URL/)
})

test('login, restore and logout use the wire contract without browser storage', async t => {
  let storageAccessed = false
  for (const key of ['localStorage', 'sessionStorage']) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, {
      configurable: true,
      get() {
        storageAccessed = true
        return undefined
      },
    })
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original)
      else delete globalThis[key]
    })
  }

  const restored = { ...identity, csrf_token: 'restored' }
  const calls = mockRequests(t, Response.json(challenge), Response.json(identity),
    Response.json(restored), new Response(null, { status: 204 }))
  assert.deepEqual(await requestOtp(identity.phone_number), challenge)
  assert.deepEqual(await verifyOtp(challenge.challenge_id, '001234'), identity)
  assert.deepEqual(await getCurrentUser(), restored)
  assert.equal(await logout(), undefined)
  assert.equal(storageAccessed, false)
  assert.deepEqual(calls.map(({ method, url }) => [method, url]), [
    ['POST', base + '/request-otp'], ['POST', base + '/verify-otp'],
    ['GET', base + '/me'], ['POST', base + '/logout'],
  ])
  for (const call of calls) {
    assert.equal(call.credentials, 'include')
    assert.equal(call.cache, 'no-store')
  }
  assert.deepEqual(JSON.parse(calls[0].body), { phone_number: identity.phone_number })
  assert.deepEqual(JSON.parse(calls[1].body), { challenge_id: challenge.challenge_id, otp: '001234' })
  for (const call of calls.slice(0, 2)) {
    assert.deepEqual(call.headers, { 'Content-Type': 'application/json' })
  }
  assert.deepEqual(calls[2].headers, { 'X-Timezone': 'Asia/Kolkata' })
  assert.deepEqual(calls[3].headers, { 'X-CSRF-Token': restored.csrf_token })
  assert.equal(calls[2].body, undefined)
  assert.equal(calls[3].body, undefined)
})

test('verification supplies CSRF directly, logout clears it and 403 never replays a write', async t => {
  const calls = mockRequests(t, Response.json(identity), new Response(null, { status: 204 }),
    Response.json(identity), Response.json({ error: { code: 'forbidden' } }, { status: 403 }),
    Response.json({ error: { code: 'unauthorized' } }, { status: 401 }))
  await verifyOtp(challenge.challenge_id, '001234')
  await logout()
  assert.equal(calls[1].headers['X-CSRF-Token'], identity.csrf_token)
  await assert.rejects(logout(), { status: 403, code: 'forbidden' })
  assert.equal(calls.length, 4)
  assert.equal(calls[2].url, base + '/me')
  await assert.rejects(logout(), { status: 401, code: 'unauthorized' })
  assert.equal(calls[4].url, base + '/me')
  assert.equal(calls.length, 5)
})

test('backend errors retain codes, details and optional retry information without retries', async t => {
  const cases = [
    [400, 'invalid_otp'], [422, 'validation_error'], [429, 'rate_limited'],
    [503, 'auth_unavailable'], [503, 'delivery_failed'],
  ]
  const details = [{ location: ['body', 'otp'], code: 'missing', message: 'Required field' }]
  const calls = mockRequests(t, ...cases.map(([status, code]) => Response.json({
    error: { status, code, message: 'Request failed', details: status === 422 ? details : undefined },
  }, { status, headers: status === 429 ? { 'Retry-After': '15' } : {} })))
  for (const [status, code] of cases) {
    await assert.rejects(verifyOtp(challenge.challenge_id, '001234'), {
      name: 'ApiError', status, code, message: 'Request failed',
      details: status === 422 ? details : [], retryAfter: status === 429 ? '15' : null,
    })
  }
  assert.equal(calls.length, cases.length)
})

test('header fallback, malformed responses and network failures remain safe', async t => {
  const calls = mockRequests(t,
    new Response(null, { status: 404, headers: { 'X-Error-Code': 'not_found' } }),
    new Response('not JSON'), Response.json({}), new TypeError('private transport details'))
  await assert.rejects(verifyOtp(challenge.challenge_id, 123456), TypeError)
  assert.equal(calls.length, 0)
  await assert.rejects(getCurrentUser(), { code: 'not_found', status: 404 })
  await assert.rejects(getCurrentUser(), { code: 'invalid_response' })
  await assert.rejects(logout(), { code: 'invalid_response' })
  await assert.rejects(requestOtp(identity.phone_number), error =>
    error instanceof ApiError && error.code === 'network_error' && error.status === 0 &&
    !error.message.includes('private'))
  assert.equal(calls.length, 4)
})
