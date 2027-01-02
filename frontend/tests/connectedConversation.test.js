import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import { createConversation } from '../src/features/understand/conversation.js'
import { queryOnly, queryText } from '../src/features/understand/queryAnswers.js'
import { translate } from '../src/i18n/translate.js'
import { nextQuestion } from '../src/features/understand/clarifications.js'
import { questionText } from '../src/features/understand/questionText.js'
import { createTurns, pausesVoice } from '../src/features/voice/turns.js'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'

const receipt = { id: 'one' }

for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
  test('spoken stock starter asks for origin before any write in ' + locale, async t => {
    const { session, calls, last } = setup(t, receipt, batch)
    const phrase = translate(locale, 'I want to add stock')
    assert.ok(session.submit(phrase + '.', locale, false, true))
    assert.equal(last().stockChoice, true)
    assert.equal(pausesVoice(last()), false)
    assert.equal(calls.length, 0)
    const choice = translate(locale, 'I made more stock')
    assert.ok(session.submit(choice, locale))
    await settle()
    assert.equal(JSON.parse(calls[0].body).original_text, choice)
    assert.equal(calls.length, 2)
  })

  test('unit question preserves the registered name and unit in ' + locale, () => {
    const draft = { id: 'd', status: 'pending', fields: { event_type: 'production' },
      missing_fields: ['product_id', 'quantity'],
      extracted_product_name: 'Mango Pickle' }
    const help = { draft_id: 'd', suggested_product_name: 'Mango Pickle', suggested_unit: 'kg' }
    const prompt = questionText(nextQuestion({ ...batch, drafts: [draft], clarifications: [help] }), locale)
    assert.ok(prompt.includes('Mango Pickle') && prompt.includes('kg'))
    assert.equal(prompt.includes('convert'), locale === 'en-IN')
  })
}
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

test('message limit counts Unicode code points and unsupported turns give actionable guidance', async t => {
  const rejected = Response.json({ error: { code: 'unsupported_utterance' } }, { status: 422 })
  const { session, calls, last } = setup(t, receipt, rejected)
  assert.equal(session.submit('a'.repeat(4001), 'en-IN'), false)
  assert.equal(calls.length, 0)
  assert.equal(session.submit('🙂'.repeat(4000), 'en-IN'), true)
  await settle()
  assert.match(last().text, /product, quantity, total/)
  assert.equal(last().retryable, false)
  assert.equal(calls.length, 2)
})

test('automatic voice intake displays recognized words and never confirms the resulting draft', async t => {
  const { session, calls, states, last } = setup(t, receipt, { ...batch, status: 'review_required' })
  const turns = createTurns()
  turns.begin()
  const clip = { clip: {}, text: 'I spent five hundred rupees', language: 'en-IN' }
  assert.equal(turns.submitTranscript(clip, session.submit), true)
  assert.equal(turns.submitTranscript(clip, session.submit), false)
  await settle()
  assert.equal(states.at(-1).messages[0].text, clip.text)
  assert.equal(pausesVoice(last()), true)
  assert.deepEqual(calls.map(call => call.path), ['/api/v1/utterances', '/api/v1/utterances/one/understand'])
})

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

test('spoken 502 waits for deliberate retry, reuses the saved ID and reads the locked review', async t => {
  const { session, calls, last } = setup(t, receipt, new Response(null, { status: 502 }),
    new Response(null, { status: 504 }), { ...batch, status: 'review_required' })
  const turns = createTurns()
  turns.begin()
  const next = completedId => turns.next({ message: last(), blocked: pausesVoice(last()),
    visible: true, mode: 'ready', playback: { status: 'idle', completedId } })
  session.submit('I sold five jars', 'en-IN')
  await settle()
  assert.match(last().text, /read the result/)
  const original = last().id
  assert.equal(next(), 'speak')
  assert.equal(next(original), undefined)
  await settle()
  assert.equal(calls.length, 2)
  session.retry()
  session.retry()
  await settle()
  assert.notEqual(last().id, original)
  assert.equal(last().utteranceId, receipt.id)
  assert.equal(next(original), 'speak')
  assert.equal(next(last().id), undefined)
  assert.equal(calls.length, 3)
  session.retry()
  await settle()
  assert.equal(next(), 'speak')
  assert.equal(next(last().id), undefined)
  assert.deepEqual(calls.map(call => call.path), ['/api/v1/utterances',
    ...Array(3).fill('/api/v1/utterances/one/understand')])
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

const salesReply = {
  ...batch, status: 'operations_proposed', drafts: [], clarifications: [], original_sales: {},
  proposals: [{ intent: 'sales_query' }], query_context: [{ intent: 'sales_query' }],
  answers: [{ metric: 'sales_query', state: 'confirmed', period: 'range', unit: 'INR',
    value: '650.00', start_date: '2026-12-24', end_date: '2026-12-24' }],
}

test('spoken query resumes after playback and retries with only the prior metric', async t => {
  const { session, calls, last } = setup(t, receipt, salesReply, { id: 'two' },
    new Response(null, { status: 503 }), { ...salesReply, utterance_id: 'two',
      proposals: [{ intent: 'period_query' }], answers: [{ ...salesReply.answers[0], value: '0.00',
        start_date: '2026-12-23', end_date: '2026-12-23' }] })
  const turns = createTurns()
  turns.begin()
  session.submit('How much did I sell today?', 'en-IN', false, true)
  await settle()
  assert.ok(queryOnly(last().batch))
  assert.equal(pausesVoice(last()), false)
  assert.equal(queryText(last().batch, 'en-IN'), '2026-12-24\nTotal sales were ₹650.00.')
  const next = completedId => turns.next({ message: last(), blocked: pausesVoice(last()),
    visible: true, mode: 'ready', playback: { status: 'idle', completedId } })
  assert.equal(next(), 'speak')
  assert.equal(next(last().id), 'listen')
  session.submit('What about yesterday?', 'en-IN')
  await settle()
  assert.equal(last().batch, undefined)
  session.retry()
  await settle()
  assert.equal(calls.length, 5)
  assert.equal(calls[3].path, calls[4].path)
  assert.deepEqual(JSON.parse(calls[4].body), { previous_queries: salesReply.query_context })
  assert.match(queryText(last().batch, 'en-IN'), /2026-12-23\nTotal sales were ₹0\.00/)
})

test('switching accounts drops an in-flight business answer', async t => {
  const late = Promise.withResolvers()
  const { session, states } = setup(t, receipt, late.promise)
  session.submit('Sales today?', 'en-IN')
  await settle()
  setApiSession('another-founder')
  late.resolve(salesReply)
  await settle()
  assert.deepEqual(states.at(-1).messages, [])
})

test('reset clears answers and ignores a late query even when fetch ignores abort', async t => {
  const late = Promise.withResolvers()
  const { session, last, states } = setup(t, receipt, salesReply, receipt, late.promise)
  session.submit('Sales today?', 'en-IN')
  await settle()
  assert.ok(queryOnly(last().batch))
  session.submit('Yesterday?', 'en-IN')
  await settle()
  session.reset()
  late.resolve(salesReply)
  await settle()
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
