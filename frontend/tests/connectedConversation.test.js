import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import { createConversation } from '../src/features/understand/conversation.js'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'

const receipt = { id: 'one' }
const batch = {
  utterance_id: 'one', language: 'te-IN', status: 'clarification_required',
  drafts: [{ id: 'a', provenance: { amount: { state: 'unknown' } } }, { id: 'b' }],
  clarifications: [{ draft_id: 'a', questions: ['Which day?'] }],
  proposals: [{ intent: 'cash_query' }], original_sales: { b: {} },
}

function setup(t, ...results) {
  const calls = []
  const states = []
  setApiSession('test')
  t.after(() => setApiSession(null))
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ path: new URL(url).pathname, ...options })
    const result = await results.shift()
    if (result instanceof Error) throw result
    return result instanceof Response ? result : Response.json(result)
  })
  const session = createConversation(state => states.push(state))
  return { session, calls, states, last: () => states.at(-1).messages.at(-1) }
}

for (const status of ['review_required', 'clarification_required', 'operations_proposed', 'closed']) {
  test('connected text preserves the entire response for ' + status, async t => {
    const response = { ...batch, status }
    const { session, calls, states, last } = setup(t, receipt, response)
    const text = '  ఈ రోజు खर्च  '
    assert.equal(session.submit('  ', 'te-IN'), false)
    assert.equal(session.submit(text, 'te-IN'), true)
    assert.equal(session.submit(text, 'te-IN'), false)
    assert.equal(states[0].messages[0].text, text)
    await settle()
    assert.deepEqual(states.map(s => s.phase), ['submitting', 'understanding', 'received'])
    assert.deepEqual(JSON.parse(calls[0].body), { original_text: text, language: 'te-IN' })
    assert.deepEqual(calls.map(c => c.path), ['/api/v1/utterances', '/api/v1/utterances/one/understand'])
    assert.deepEqual(last().batch, response)
    assert.doesNotMatch(last().text, /confirmed/i)
  })
}

test('unavailable extraction retries only the acknowledged ID, once per click group', async t => {
  const { session, calls, last } = setup(t, receipt, new Response(null, { status: 503 }), batch)
  session.submit('I sold something today', 'en-IN')
  await settle()
  assert.match(last().text, /Your message is safe/)
  session.retry()
  session.retry()
  await settle()
  assert.equal(calls.length, 3)
  assert.equal(calls[2].path, calls[1].path)
  assert.deepEqual(last().batch, batch)
})

test('unverified intake needs a deliberate new submission and never falls back to demo', async t => {
  const { session, calls, states, last } = setup(t, new Error('offline'), receipt, batch)
  session.submit('I sold something today', 'en-IN')
  await settle()
  assert.equal(states.at(-1).phase, 'submission-uncertain')
  assert.doesNotMatch(last().text, /safe|What did you sell/)
  session.retry()
  assert.equal(session.submit('new', 'en-IN'), false)
  assert.equal(calls.length, 1)
  assert.equal(session.submit('new', 'en-IN', true), true)
  await settle()
  assert.equal(states.at(-1).phase, 'received')
})

test('invalid input and malformed extraction stay distinct', async t => {
  const { session, states, last } = setup(t, new Response(null, { status: 422 }), receipt, {})
  session.submit('input', 'en-IN')
  await settle()
  assert.equal(states.at(-1).phase, 'submission-failed')
  session.submit('corrected', 'en-IN')
  await settle()
  assert.equal(states.at(-1).phase, 'extraction-failed')
  assert.equal(last().retryable, true)
})

test('server backoff blocks retries and new messages', async t => {
  const limit = new Response(null, { status: 429, headers: { 'Retry-After': '30' } })
  const { session, calls, last } = setup(t, receipt, limit)
  session.submit('test', 'en-IN')
  await settle()
  assert.ok(last().retryAt > Date.now())
  session.retry()
  assert.equal(session.submit('new', 'en-IN'), false)
  assert.equal(calls.length, 2)
})

test('expiry passes through the shared authentication lifecycle', async t => {
  const issues = []
  t.after(watchSessionIssues(status => issues.push(status)))
  const { session, states } = setup(t, receipt, new Response(null, { status: 401 }))
  session.submit('test', 'en-IN')
  await settle()
  assert.deepEqual(issues, [401])
  assert.deepEqual(states.at(-1).messages, [])
})

test('reset and unmount invalidate late responses even when fetch ignores abort', async t => {
  const first = Promise.withResolvers()
  const second = Promise.withResolvers()
  const { session, calls, states } = setup(t, first.promise, receipt, second.promise)
  session.submit('first', 'en-IN')
  session.reset()
  session.submit('second', 'en-IN')
  first.resolve(receipt)
  await settle()
  assert.equal(calls[0].signal.aborted, true)
  assert.equal(calls.length, 3)
  assert.equal(states.at(-1).messages[0].text, 'second')
  const count = states.length
  session.dispose()
  second.resolve(batch)
  await settle()
  assert.ok(calls[2].signal.aborted)
  assert.equal(states.length, count)
})
