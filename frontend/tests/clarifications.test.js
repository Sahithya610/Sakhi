import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import { activityDates, nextQuestion, validAnswer } from '../src/features/understand/clarifications.js'
import { createConversation } from '../src/features/understand/conversation.js'
import { setApiSession } from '../src/services/api.js'
import { spokenValue } from '../src/features/understand/spokenAnswer.js'
import { questionText } from '../src/features/understand/questionText.js'
import { createTurns, pausesVoice } from '../src/features/voice/turns.js'

const fields = { event_type: 'cash_sale', amount: '24.00', product_id: null, quantity: null }
function batch(missing = ['product_id', 'quantity'], values = fields) {
  return {
    utterance_id: 'source', status: missing.length ? 'clarification_required' : 'review_required',
    drafts: [
      { id: 'first', status: 'pending', missing_fields: [], fields: { event_type: 'expense' } },
      { id: 'second', status: 'pending', missing_fields: missing, fields: values,
        potential_duplicates: ['Check earlier activity'], provenance: { amount: { evidence: 'original' } } },
    ],
    clarifications: missing.length ? [{ draft_id: 'second', action: 'edit', suggested_product_id: 'suggested' }] : [],
    original_sales: { second: { unsupported_partial: false } },
    proposals: [{ intent: 'cash_query' }],
  }
}

async function start(t, initial, ...responses) {
  const calls = []
  const queue = [{ id: 'source' }, initial, ...responses]
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([options.method, new URL(url).pathname, options.body == null ? undefined : JSON.parse(options.body)])
    const result = await queue.shift()
    if (result instanceof Error) throw result
    return result instanceof Response ? result : Response.json(result)
  })
  setApiSession('test')
  t.after(() => setApiSession(null))
  let state
  const session = createConversation(value => { state = value })
  session.submit('message', 'en-IN')
  await settle()
  session.selectActivity('second')
  return { session, calls, state: () => state, last: () => state.messages.at(-1) }
}

test('Kolkata calendar dates cross the year boundary without inventing a time', async t => {
  assert.deepEqual(activityDates(Date.parse('2025-12-31T18:30:00Z')), ['2026-01-01', '2025-12-31'])
  for (const date of ['2025-02-29', '9999-01-01', '2025-12-30T10:00:00Z']) {
    assert.equal(validAnswer('occurred_at', date), false)
  }
  const initial = batch(['occurred_at'])
  initial.clarifications[0].suggested_date = '2024-01-01'
  const done = batch([], { ...fields, occurred_at: '2024-02-29' })
  const { calls, session } = await start(t, initial, done.drafts[1], done)
  assert.equal(calls.length, 2)
  await session.answer('second', 'occurred_at', '2024-02-29', '29 Feb')
  assert.deepEqual(calls[2][2], { occurred_at: '2024-02-29' })
})

test('spoken answers match the requested field and reject guesses or conflicting amounts', () => {
  const products = [{ id: 'p', is_active: true, name: 'Mango Pickle', unit: 'Jars' }]
  const value = (field, text, items = products) => spokenValue(
    { field, draft: { fields: { product_id: 'p' } } }, text, items)
  assert.equal(value('product_id', 'mango pickle.'), 'p')
  assert.equal(value('product_id', 'Pickle'), null)
  assert.equal(value('product_id', 'Mango Pickle', [...products, ...products]), null)
  assert.equal(value('quantity', 'five jars'), '5')
  assert.equal(value('quantity', '1.250'), '1.250')
  assert.equal(value('quantity', '5 kg'), null)
  assert.equal(value('quantity', '5', []), null)
  assert.equal(value('amount', 'Five hundred rupees.'), '500')
  assert.equal(value('amount', '₹50.20'), '50.20')
  assert.equal(value('amount', '500 రూపాయలు'), '500')
  assert.equal(value('amount', '500 లేదా 600 రూపాయలు'), null)
  assert.equal(value('amount', '₹500 या ₹600'), null)
  assert.equal(value('event_type', 'cash లేదా అరువు'), null)
  for (const text of ['five jars', '500 or 600', '-500', '1.333', 'about 50', 'five six', 'paid in full']) {
    assert.equal(value('amount', text), null)
  }
  assert.equal(value('occurred_at', 'Yesterday.'), activityDates()[1])
  assert.equal(value('occurred_at', 'ఈ రోజు'), activityDates()[0])
  assert.equal(value('occurred_at', '2025-02-29'), null)
  assert.equal(value('event_type', 'paid in full'), 'cash_sale')
  assert.equal(value('event_type', 'Udhaar'), 'credit_sale')
  assert.equal(value('event_type', 'partially paid'), 'partial')
  assert.equal(value('event_type', 'not sure'), null)
})

test('Hindi and Kannada whole answers preserve exact digits, units, products and payment meaning', () => {
  const products = [{ id: 'p', name: 'ಉಪ್ಪಿನಕಾಯಿ', unit: 'Jars', is_active: true }]
  const parse = (field, text, items = products) => spokenValue({ field, draft: { fields: { product_id: 'p' } } }, text, items)
  for (const [text, value] of [
    ['₹१,२३,४५६.७०', '123456.70'], ['५०० रुपये।', '500'], ['ಐದು ನೂರು ರೂಪಾಯಿ', '500'],
    ['ಐನೂರು', '500'], ['पाँच सौ रुपये', '500'], ['೫೦೦.೦೫ ರೂಪಾಯಿ', '500.05'],
  ]) assert.equal(parse('amount', text), value, text)
  for (const text of ['५०० या ६००', '೫೦೦ ಅಥವಾ ೬೦೦', '५०० ६००', 'साढ़े पाँच', 'ಸುಮಾರು ಐದು',
    '₹१,२३', '೫.೧೨೩', 'ನೂರು ಎರಡು', 'ಹೌದು', 'हाँ', '₹-५', '500 रुपये या 600 रुपये']) {
    assert.equal(parse('amount', text), null, text)
  }
  assert.equal(parse('quantity', '೫.೧೨೦ ಜಾರ್‌ಗಳು'), '5.120')
  assert.equal(parse('quantity', 'पाँच जार'), '5')
  assert.equal(parse('quantity', '೧೦ ಕಿಲೋ'), null)
  assert.equal(parse('quantity', '೦ ಜಾರ್'), null)
  const variants = [...products, { ...products[0], id: 'b', unit: 'Bottles' }]
  assert.equal(parse('product_id', 'ಉಪ್ಪಿನಕಾಯಿ', variants), null)
  assert.equal(parse('product_id', 'ಉಪ್ಪಿನಕಾಯಿ ಬಾಟಲಿ', variants), 'b')
  assert.equal(parse('product_id', 'ಉಪ್ಪಿನಕಾಯಿ जार', variants), 'p')
  assert.equal(parse('product_id', 'ಉಪ್ಪಿನಕಾಯಿ किलो', variants), null)
  for (const [text, expected] of [
    ['पूरा भुगतान मिला', 'cash_sale'], ['ಪೂರ್ತಿ ಹಣ ಬಂದಿದೆ', 'cash_sale'],
    ['पैसे नहीं मिले', 'credit_sale'], ['ಸಾಲ', 'credit_sale'],
    ['कुछ पैसे मिले', 'partial'], ['ಭಾಗಶಃ ಪಾವತಿ', 'partial'],
    ['नकद या उधार', null], ['हाँ', null], ['ಹೌದು', null], ['ಸರಿ', null],
  ]) assert.equal(parse('event_type', text), expected)
})

test('spoken dates use Kolkata days and reject ambiguous or future dates', t => {
  t.mock.method(Date, 'now', () => Date.parse('2026-01-01T18:31:00Z'))
  const date = text => spokenValue({ field: 'occurred_at' }, text)
  for (const text of ['कल', 'kal', 'परसों', 'parson', 'परसो', 'parso', '२०२६-०१-०३', '೩/೪/೨೫']) {
    assert.equal(date(text), null, text)
  }
  for (const text of ['आज', 'ಇವತ್ತು', 'ಇಂದು', '೨೦೨೬-೦೧-೦೨']) assert.equal(date(text), '2026-01-02')
  for (const text of ['बीता कल', 'beeta kal', 'ನಿನ್ನೆ']) assert.equal(date(text), '2026-01-01')
  assert.equal(date('ಮೊನ್ನೆ'), '2025-12-31')
})

test('only matching regional backend questions and answers target the selected draft', async t => {
  const initial = batch(['amount'], { ...fields, amount: null })
  const done = batch([], fields)
  initial.clarifications[0].questions = ['untrusted', 'मात्रा कितनी थी?', 'कुल राशि कितनी थी?', 'ಒಟ್ಟು ಮೊತ್ತ ಎಷ್ಟು?']
  const { session, calls, last } = await start(t, initial, done.drafts[1], done)
  const q = last().question
  assert.equal(questionText(q, 'hi-IN'), 'कुल राशि कितनी थी?')
  assert.equal(questionText(q, 'kn-IN'), 'ಒಟ್ಟು ಮೊತ್ತ ಎಷ್ಟು?')
  assert.equal(questionText(q, 'en-IN'), q.text)
  assert.equal(session.answerTranscript(q, 'हाँ'), false)
  assert.equal(session.answerTranscript(q, 'ಹೌದು'), false)
  assert.equal(session.answerTranscript(q, '२४ रुपये'), true)
  assert.equal(session.answerTranscript(q, '೨೪ ರೂಪಾಯಿ'), false)
  await settle()
  assert.deepEqual(calls.slice(2), [
    ['PATCH', '/api/v1/drafts/second', { amount: '24' }],
    ['POST', '/api/v1/utterances/source/understand', {}],
  ])
})

test('voice patches only the selected draft once, ignores stale clips and stops at review', async t => {
  const initial = batch(['amount'], { ...fields, amount: null })
  const done = batch([], fields)
  const { session, calls, last } = await start(t, initial, done.drafts[1], done)
  const stale = last().question
  session.selectActivity('first')
  assert.equal(session.answerTranscript(stale, '20'), false)
  session.selectActivity('second')
  assert.equal(session.answerTranscript(stale, '20'), false)
  const question = last().question
  assert.equal(session.answerTranscript(question, '20 or 24'), false)
  assert.equal(calls.length, 2)
  const turns = createTurns()
  turns.begin()
  const next = playback => turns.next({ message: last(), visible: true, mode: 'ready',
    blocked: pausesVoice(last()), playback: { status: 'idle', ...playback } })
  assert.equal(next(), 'speak')
  assert.equal(next({ completedId: last().id }), 'listen')
  const clip = { clip: {}, text: '24 rupees' }
  const send = text => session.answerTranscript(question, text)
  assert.equal(turns.submitTranscript(clip, send), true)
  assert.equal(turns.submitTranscript(clip, send), false)
  assert.equal(send('25'), false)
  await settle()
  assert.deepEqual(calls.slice(2), [
    ['PATCH', '/api/v1/drafts/second', { amount: '24' }],
    ['POST', '/api/v1/utterances/source/understand', {}],
  ])
  assert.equal(send('30'), false)
  assert.equal(next(), 'speak')
  assert.equal(next({ completedId: last().id }), undefined)
  assert.equal(calls.length, 4)
})

test('decimal validation keeps quantity positive and allows a zero amount', () => {
  for (const value of ['0', '0.000', '-1', '1.2345', '1e3', '1234567890123456']) {
    assert.equal(validAnswer('quantity', value), false)
  }
  assert.ok(validAnswer('quantity', '123456789012345.123'))
  for (const value of ['-2', '1.234', '1,000', '', '12345678901234567']) {
    assert.equal(validAnswer('amount', value), false)
  }
  assert.ok(validAnswer('amount', '0.00'))
  assert.ok(validAnswer('amount', '1234567890123456.99'))
})

test('explicit selection advances only on server review and preserves original evidence', async t => {
  const initial = batch()
  const selected = batch(['quantity'], { ...fields, product_id: 'chosen' })
  const done = batch([], { ...selected.drafts[1].fields, quantity: '1.250' })
  const { session, calls, state, last } = await start(t, initial, selected.drafts[1], selected, done.drafts[1], done)
  assert.equal(last().question.field, 'product_id')
  await session.answer('first', 'product_id', 'wrong', 'wrong')
  await session.answer('second', 'quantity', '2', 'wrong')
  assert.equal(calls.length, 2)
  const select = () => session.answer('second', 'product_id', 'chosen', 'Product')
  await Promise.all([select(), select()])
  assert.equal(last().question.field, 'quantity')
  await session.answer('second', 'quantity', '1.250', '1.250 kg')
  assert.deepEqual(calls.filter(([method]) => method === 'PATCH'), [
    ['PATCH', '/api/v1/drafts/second', { product_id: 'chosen' }],
    ['PATCH', '/api/v1/drafts/second', { quantity: '1.250' }],
  ])
  assert.deepEqual(state().messages[1].batch, initial)
  assert.deepEqual(last().batch, done)
  assert.match(last().text, /ready for review/)
  assert.equal(calls.length, 6)
  assert.ok(calls.every(([, url]) => !/confirm|cancel/.test(url)))
})

test('partial choice requests an explicit receipt and retains the sale total', async t => {
  const initial = batch(['event_type'], { event_type: null })
  assert.equal(nextQuestion(initial).field, undefined)
  initial.clarifications[0].action = 'review_payment'
  assert.equal(nextQuestion(initial).field, 'event_type')
  const waiting = batch(['received'], { event_type: 'credit_sale', amount: '650.00', received: null })
  waiting.drafts[1].corrections = [{ received: null }]
  const done = batch([], { ...waiting.drafts[1].fields, received: '400.00' })
  const { session, calls, last } = await start(t, initial, waiting.drafts[1], waiting, done.drafts[1], done)
  await session.answer('second', 'event_type', 'partial', 'Partially paid')
  assert.equal(last().question.field, 'received')
  assert.deepEqual(calls[2][2], { received: null })
  await session.answer('second', 'event_type', 'cash_sale', 'Paid')
  assert.equal(calls.length, 4)
  assert.equal(session.followUp('₹400'), true)
  await settle()
  assert.deepEqual(calls[4][2], { received: '400' })
  assert.equal(last().batch.drafts[1].fields.amount, '650.00')
  assert.ok(calls.every(([, url]) => !url.includes('/confirm')))
  initial.original_sales.second.unsupported_partial = true
  assert.equal(nextQuestion(initial).field, undefined)
  assert.match(nextQuestion(initial).text, /Check the payment/)
})

for (const event_type of ['cash_sale', 'credit_sale']) {
  test('payment selection patches only ' + event_type, async t => {
    const initial = batch(['event_type'], { event_type: null })
    initial.clarifications[0].action = 'review_payment'
    const done = batch([], { event_type })
    const { session, calls } = await start(t, initial, done.drafts[1], done)
    await session.answer('second', 'event_type', event_type, 'Answer')
    assert.deepEqual(calls[2][2], { event_type })
  })
}

test('uncertain correction checks current review without repeating the write', async t => {
  const initial = batch(['amount'], { event_type: 'expense', amount: null })
  const { session, state, calls } = await start(t, initial, new Error('offline'), initial)
  await session.answer('second', 'amount', '12.30', '₹12.30')
  assert.ok(state().correction.refresh)
  await session.answer('second', 'amount', '12.30', '₹12.30')
  await session.answer('second', 'amount', null, '', true)
  assert.deepEqual(calls[2][2], { amount: '12.30' })
  assert.deepEqual(calls[3], ['POST', '/api/v1/utterances/source/understand', {}])
  assert.equal(calls.length, 4)
  assert.equal(state().messages.at(-1).question.previousValue, '12.30')
})

test('conflicts, immutable evidence and separate workflows never get ordinary controls', () => {
  const initial = batch()
  const draft = initial.drafts[1]
  for (const event_type of ['advance', 'reversal', 'order_acceptance', 'customer_return']) {
    draft.fields = { event_type }
    assert.equal(nextQuestion(initial).field, undefined)
  }
  draft.fields = fields
  draft.missing_fields = []
  draft.contradictions = ['Amounts conflict']
  initial.clarifications[0].action = 'cancel_and_replace'
  initial.clarifications[0].questions = ['Check the original evidence']
  const question = nextQuestion(initial)
  assert.equal(question.field, undefined)
  assert.deepEqual(question.notes, ['Amounts conflict', 'Check the original evidence'])
})

test('a stale draft requires a refresh and a failed refresh never repeats PATCH', async t => {
  const initial = batch()
  const { session, calls, state } = await start(t, initial, new Response(null, { status: 409 }),
    new Error('offline'), initial)
  await session.answer('second', 'product_id', 'chosen', 'Product')
  assert.ok(state().correction.refresh)
  await session.answer('second', 'product_id', null, 'Product', true)
  await session.answer('second', 'product_id', null, 'Product', true)
  assert.equal(calls.filter(([method]) => method === 'PATCH').length, 1)
  assert.equal(state().phase, 'received')
})

test('validation leaves the question active and reset ignores late correction', async t => {
  const late = Promise.withResolvers()
  const { session, calls, state, last } = await start(t, batch(), new Response(null, { status: 422 }), late.promise)
  await session.answer('second', 'product_id', 'chosen', 'Product')
  assert.equal(state().phase, 'correction-failed')
  assert.equal(last().question.field, 'product_id')
  const pending = session.answer('second', 'product_id', 'chosen', 'Product')
  session.reset()
  late.resolve(batch().drafts[1])
  await pending
  assert.equal(state().phase, 'idle')
  assert.equal(calls.length, 4)
})

test('spoken partial choice opens the receipt prompt and ignores stale speech', async t => {
  const initial = batch(['event_type'], { event_type: null })
  initial.clarifications[0].action = 'review_payment'
  const waiting = batch(['received'], { event_type: 'credit_sale', amount: '650.00' })
  const { session, calls, last } = await start(t, initial, waiting.drafts[1], waiting)
  const question = last().question
  assert.equal(session.answerTranscript(question, 'ಭಾಗಶಃ ಪಾವತಿ'), true)
  await settle()
  assert.equal(last().question.field, 'received')
  assert.equal(spokenValue(last().question, '400 रुपये'), '400')
  assert.equal(session.answerTranscript(question, 'नकद'), false)
  assert.equal(calls.length, 4)
})

test('contextual price, payment and correction use the selected draft and its current revision', async t => {
  const initial = batch(['event_type', 'amount', 'occurred_at'],
    { event_type: null, product_id: 'saree', quantity: '5.000' })
  initial.drafts[1].corrections = []
  Object.assign(initial.clarifications[0], { action: 'review_payment', resolved_product_name: 'Sarees' })
  const dated = batch(['occurred_at'], { event_type: 'cash_sale', product_id: 'saree', quantity: '5', amount: '2500.00' })
  dated.drafts[1].corrections = [{ amount: '2500.00', event_type: 'cash_sale' }]
  const done = batch([], { ...dated.drafts[1].fields, occurred_at: '2026-12-26' })
  done.drafts[1].corrections = [...dated.drafts[1].corrections, { occurred_at: '2026-12-26' }]
  const changed = structuredClone(done)
  changed.drafts[1].fields.quantity = '6'
  changed.drafts[1].corrections.push({ quantity: '6' })
  const { session, calls, last } = await start(t, initial, dated, done, changed)
  const q = last().question
  assert.equal(q.field, 'amount')
  assert.equal(questionText(q, 'en-IN'), 'Got it, 5 Sarees. What was the total selling price?')
  for (const locale of ['te-IN', 'hi-IN', 'kn-IN']) {
    assert.match(questionText(q, locale), /5 Sarees/)
    assert.doesNotMatch(questionText(q, locale), /selling price|[{]/)
  }
  assert.equal(session.answerTranscript(q, '2500 rupees, cash'), true)
  assert.equal(session.followUp('duplicate'), false)
  await settle()
  assert.equal(last().question.field, 'occurred_at')
  assert.equal(session.followUp('yesterday'), true)
  await settle()
  assert.equal(last().question, null)
  assert.equal(session.followUp('Actually, it was 6 sarees.'), true)
  await settle()
  assert.equal(last().batch.drafts[1].fields.quantity, '6')
  assert.deepEqual(calls.slice(2), ['2500 rupees, cash', 'yesterday', 'Actually, it was 6 sarees.']
    .map((answer, revision) => ['POST', '/api/v1/utterances/source/understand',
      { pending_draft_id: 'second', answer, revision }]))
})

test('reopening a pending conversation fetches the authorized review without replaying a write', async t => {
  const id = 'c3988e95-61ca-4f17-967a-fe056108c81e'
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'history')
  const history = { state: { existing: 'keep' }, replaceState(data) { this.state = data } }
  Object.defineProperty(globalThis, 'history', { configurable: true, value: history })
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, 'history', previous)
    else delete globalThis.history
  })
  const response = batch(['amount'])
  response.drafts = [{ ...response.drafts[1], id, utterance_id: 'source', corrections: [] }]
  response.clarifications[0].draft_id = id
  const { calls } = await start(t, response, response.drafts[0], response,
    { ...response.drafts[0], status: 'confirmed' })
  assert.deepEqual(history.state, { existing: 'keep', sakhiPending: id })
  let current
  const session = createConversation(next => { current = next })
  await session.resume()
  assert.equal(current.messages.at(-1).question.draft.id, id)
  assert.deepEqual(calls.slice(2), [
    ['GET', '/api/v1/drafts/' + id, undefined],
    ['POST', '/api/v1/utterances/source/understand', {}],
  ])
  const after = createConversation(next => { current = next })
  await after.resume()
  assert.equal(current.phase, 'idle')
  assert.deepEqual(history.state, { existing: 'keep' })
  assert.equal(calls.length, 5)
})
