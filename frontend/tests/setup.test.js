import test from 'node:test'
import assert from 'node:assert/strict'
import { setApiSession } from '../src/services/api.js'
import { createAuthFlow } from '../src/features/auth/authFlow.js'
import { formatCash } from '../src/features/onboarding/answers.js'
import { mergeSaved, readSetup, submitSetup } from '../src/features/onboarding/setup.js'

const business = { id: 'b', owner_id: 'u', name: 'Kitchen', opening_cash: null }
const product = { id: 'p', business_id: 'b', is_active: true, name: 'Pickle', unit: 'Jars' }
const answers = { business: 'Kitchen', product: 'Pickle', unit: 'Jars', confirmed: null }
const missing = () => Response.json({ error: { code: 'missing_business' } }, { status: 404 })
const created = data => Response.json(data, { status: 201 })
const signal = () => new AbortController().signal

function mock(t, ...responses) {
  setApiSession('mock')
  t.after(() => setApiSession(null))
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ ...options, path: new URL(url).pathname.slice('/api/v1'.length) })
    const response = responses.shift()
    if (response instanceof Error) throw response
    return response
  })
  return calls
}

function submit(confirmed = null, abort = signal()) {
  return submitSetup({ ...answers, confirmed }, 'u', abort, () => {})
}

for (const amount of [null, '0.00', '9999999999999999.99']) {
  test('exact setup writes for ' + (amount ?? 'skipped cash'), async t => {
    const saved = { ...business, opening_cash: amount }
    const calls = mock(t, missing(), created(business), created(product),
      ...(amount === null ? [] : [Response.json(saved)]), Response.json(saved), Response.json([product]))
    const result = await submit(amount)
    assert.equal(result.business.opening_cash, amount)
    const writes = calls.filter(c => c.method !== 'GET')
    assert.deepEqual(writes.map(c => [c.path, c.method, JSON.parse(c.body)]), [
      ['/businesses', 'POST', { name: 'Kitchen' }],
      ['/products', 'POST', { name: 'Pickle', unit: 'Jars' }],
      ...(amount === null ? [] : [['/businesses/me/opening-cash', 'PUT', { opening_cash: amount }]]),
    ])
    for (const call of calls) {
      assert.equal(call.credentials, 'include')
      assert.equal(call.headers['X-Timezone'], 'Asia/Kolkata')
      if (call.method !== 'GET') assert.equal(call.headers['X-CSRF-Token'], 'mock')
    }
  })
}

test('partial business resumes at product registration and ignores archived products', async t => {
  const calls = mock(t, missing(), created(business), new Response(null, { status: 503 }),
    Response.json(business), Response.json([{ ...product, is_active: false }]),
    created(product), Response.json(business), Response.json([product]))
  await assert.rejects(submit(), { status: 503 })
  assert.equal(calls.length, 3)
  await submit()
  assert.equal(calls.filter(c => c.method === 'POST' && c.path === '/businesses').length, 1)
})

test('lost cash response requires reconciliation, no repeated financial write', async t => {
  const saved = { ...business, opening_cash: '125000.01' }
  const calls = mock(t, Response.json(business), Response.json([product]), new TypeError(),
    Response.json(saved), Response.json([product]), Response.json(saved), Response.json([product]))
  await assert.rejects(submit('125000.01'), { code: 'network_error' })
  assert.equal(calls.length, 3)
  await submit('125000.01')
  assert.equal(calls.filter(c => c.method === 'PUT').length, 1)
  assert.equal(formatCash('125000.01'), '₹1,25,000.01')
  assert.equal(formatCash('9999999999999999.99'), '₹9,99,99,99,99,99,99,999.99')
})

test('business, product or cash conflicts require review before any further write', async t => {
  const saved = { ...business, opening_cash: '0.00' }
  const calls = mock(t, missing(), new Response(null, { status: 409 }),
    Response.json({ ...business, name: 'Another' }), Response.json([]),
    Response.json(business), Response.json([{ ...product, unit: 'box' }]),
    Response.json(saved), Response.json([product]))
  await assert.rejects(submit(), { status: 409 })
  await assert.rejects(submit())
  await assert.rejects(submit())
  await assert.rejects(submit('1.00'))
  assert.equal(calls.filter(c => c.method !== 'GET').length, 1)
  assert.equal(mergeSaved(answers, { business: saved }).confirmed, '0.00')
})

test('unrelated 404 and cancelled reads never authorize creation', async t => {
  const pending = Promise.withResolvers()
  const calls = mock(t, new Response(null, { status: 404 }), pending.promise)
  await assert.rejects(submit(), { status: 404 })
  const controller = new AbortController()
  const result = submit(null, controller.signal)
  controller.abort()
  pending.resolve(missing())
  await assert.rejects(result)
  assert.equal(calls.length, 2)
})

test('only a verified identity with completed onboarding permits continuation', async t => {
  const user = { user_id: 'u', csrf_token: 'mock', expires_at: '2030-01-01T00:00:00Z', onboarding_required: true }
  const calls = mock(t, Response.json(user), Response.json(user), Response.json({ ...user, onboarding_required: false }),
    Response.json({ error: { code: 'unauthorized' } }, { status: 401 }))
  let session
  const flow = createAuthFlow(value => { session = value })
  await flow.restore()
  await assert.rejects(flow.verifySetup(signal()))
  assert.equal(session.identity.onboarding_required, true)
  await flow.verifySetup(signal())
  assert.equal(session.identity.onboarding_required, false)
  assert.ok(calls.every(c => c.path === '/auth/me'))
  await assert.rejects(readSetup('u', signal()), { status: 401 })
})
