import assert from 'node:assert/strict'
import test from 'node:test'
import { getApiBaseUrl } from '../src/config/api.js'
import { ApiError, hasApiSession, setApiSession, watchSessionIssues } from '../src/services/api.js'
import {
  cancelDraft, confirmDraft, createUtterance, getDraft, getProducts, getSummary,
  patchDraft, understandUtterance,
} from '../src/services/understand.js'

const source = '00000000-0000-4000-8000-000000000001'
const draft = '00000000-0000-4000-8000-000000000003'
const fields = {
  event_type: 'expense', occurred_at: '2026-12-24', amount: '50.00', quantity: null,
  product_id: null, related_event_id: null, order_id: null, reverses_id: null,
}

function mockApi(t, ...responses) {
  setApiSession('test-token')
  t.after(() => setApiSession(null))
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, ...options })
    const response = responses.shift()
    return typeof response === 'function' ? response(options) : response
  })
  return calls
}

function failure(status, code, details = []) {
  return Response.json({ error: { status, code, message: 'private diagnostics', details } }, {
    status, headers: status === 429 ? { 'Retry-After': '12' } : {},
  })
}

function check(call, method, path, body) {
  assert.equal(call.url, getApiBaseUrl() + path)
  assert.equal(call.method, method)
  assert.equal(call.credentials, 'include')
  assert.equal(call.cache, 'no-store')
  assert.deepEqual(call.headers, {
    'X-Timezone': 'Asia/Kolkata',
    ...(method === 'GET' ? {} : { 'X-CSRF-Token': 'test-token' }),
    ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
  })
  assert.deepEqual(call.body === undefined ? undefined : JSON.parse(call.body), body)
}

test('multilingual intake and explicit extraction retry keep one source and the entire batch', async t => {
  const original = '  ఈ రోజు खर्च ₹50  '
  const batch = {
    status: 'clarification_required', utterance_id: source, language: 'te-IN',
    drafts: [{ id: draft, fields }, {
      fields: { quantity: '1.250', amount: null }, missing_fields: ['amount'],
      provenance: { quantity: { state: 'estimated' } },
      contradictions: ['Check quantity'], potential_duplicates: ['Check activity'],
    }],
    clarifications: [{ draft_id: draft, questions: ['Which day?'], action: 'edit' }],
    proposals: [{ intent: 'cash_query' }], original_sales: { [draft]: {} },
  }
  const calls = mockApi(t, Response.json({ id: source, draft_ids: [] }, { status: 201 }),
    failure(504, 'extraction_timeout'), Response.json(batch))
  const record = await createUtterance(original, 'te-IN')
  check(calls[0], 'POST', '/utterances', { original_text: original, language: 'te-IN' })
  await assert.rejects(understandUtterance(record.id), { status: 504, code: 'extraction_timeout' })
  assert.equal(calls.length, 2)
  assert.deepEqual(await understandUtterance(record.id), batch)
  for (const call of calls.slice(1)) check(call, 'POST', '/utterances/' + source + '/understand', {})
})

test('explicit pending context and remaining statuses pass through', async t => {
  const batches = ['review_required', 'operations_proposed', 'closed'].map(status => ({
    status, utterance_id: source, drafts: [], proposals: [], clarifications: [], original_sales: {},
  }))
  const calls = mockApi(t, ...batches.map(batch => Response.json(batch)))
  for (const batch of batches) {
    assert.deepEqual(await understandUtterance(source, { pendingDraftId: draft }), batch)
    check(calls.at(-1), 'POST', '/utterances/' + source + '/understand', { pending_draft_id: draft })
  }
})

test('draft reads, explicit corrections, bodyless cancellation and business reads', async t => {
  const path = '/drafts/' + draft
  const summary = { net_cash_movement: null }
  const calls = mockApi(t, Response.json({ fields }), Response.json({ fields: { amount: null } }),
    Response.json({ status: 'rejected' }), Response.json([]), Response.json(summary))
  assert.deepEqual(await getDraft(draft), { fields })
  await patchDraft(draft, { amount: null, quantity: undefined })
  assert.equal((await cancelDraft(draft)).status, 'rejected')
  assert.deepEqual(await getProducts(), [])
  assert.deepEqual(await getSummary(), summary)
  check(calls[0], 'GET', path)
  check(calls[1], 'PATCH', path, { amount: null })
  check(calls[2], 'POST', path + '/cancel')
  check(calls[3], 'GET', '/products')
  check(calls[4], 'GET', '/summary')
})

test('uncertain writes never replay and explicit confirmation retries use the reviewed snapshot and key', async t => {
  function offline() { throw new TypeError('offline') }
  const calls = mockApi(t, offline, offline, Response.json({ fields }, { status: 201 }))
  await assert.rejects(createUtterance('test', 'en-IN'), { code: 'network_error' })
  await assert.rejects(confirmDraft(draft, fields), TypeError)
  assert.equal(calls.length, 1)
  const confirm = () => confirmDraft(draft, fields, 'stable-key')
  await assert.rejects(confirm(), { code: 'network_error' })
  assert.equal(calls.length, 2)
  assert.deepEqual(await confirm(), { fields })
  for (const call of calls.slice(1)) {
    check(call, 'POST', '/drafts/' + draft + '/confirm', { fields, idempotency_key: 'stable-key' })
  }
})

test('cancellation before and during fetch stays distinguishable from network failures', async t => {
  const controller = new AbortController()
  const calls = mockApi(t, () => {
    controller.abort()
    throw controller.signal.reason
  })
  const options = { signal: controller.signal }
  await assert.rejects(understandUtterance(source, options), { name: 'AbortError' })
  await assert.rejects(cancelDraft(draft, options), { name: 'AbortError' })
  assert.equal(calls.length, 1)
  assert.equal(calls[0].signal, controller.signal)
})

test('preserves structured errors and backoff, suppresses provider diagnostics', async t => {
  const details = [{ location: ['body', 'amount'], code: 'missing', message: 'Required field' }]
  const cases = [[429, 'rate_limited'], [502, 'invalid_extraction'], [503, 'extraction_unavailable']]
  const calls = mockApi(t,
    new Response('{}', { status: 404, headers: { 'X-Error-Code': 'missing_draft' } }),
    failure(409, 'conflict'), failure(422, 'validation_error', details),
    ...cases.map(([status, code]) => failure(status, code, ['private diagnostics'])))
  await assert.rejects(getDraft(draft), { status: 404, code: 'missing_draft' })
  await assert.rejects(confirmDraft(draft, fields, 'key'), { status: 409 })
  await assert.rejects(patchDraft(draft, {}), { status: 422, details })
  for (const [status, code] of cases) {
    await assert.rejects(understandUtterance(source), error => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, status)
      assert.equal(error.code, code)
      assert.equal(error.retryAfter, status === 429 ? '12' : null)
      assert.doesNotMatch(error.message, /private diagnostics/)
      assert.deepEqual(error.details, [])
      return true
    })
  }
  assert.equal(calls.length, 6)
})

test('session issues use the existing lifecycle and stale private results are discarded', async t => {
  const issues = []
  t.after(watchSessionIssues(status => issues.push(status)))
  const calls = mockApi(t, failure(401, 'unauthorized'), failure(403, 'forbidden'), Response.json([]))
  for (const status of [401, 403]) {
    setApiSession('test-token')
    await assert.rejects(cancelDraft(draft), { status })
    assert.equal(hasApiSession(), false)
  }
  assert.deepEqual(issues, [401, 403])
  await assert.rejects(getProducts(), { status: 401 })
  setApiSession('test-token')
  const pending = getProducts()
  setApiSession(null)
  await assert.rejects(pending, { code: 'stale_session' })
  assert.equal(calls.length, 3)
})
