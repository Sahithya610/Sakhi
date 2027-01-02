import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'
import { createConversation } from '../src/features/understand/conversation.js'
import { createTurns, pausesVoice } from '../src/features/voice/turns.js'
import { createBusinessData } from '../src/features/business/data.js'
import { reviewPolicy, reviewRows, selectedDraft, validateChanges } from '../src/features/understand/review.js'
import { reviewNarration } from '../src/features/understand/readBack.js'
import { transcriptState } from '../src/features/understand/transcript.js'
import { translate } from '../src/i18n/translate.js'
import { settlement } from '../src/features/understand/payments.js'
import { describe } from '../src/features/business/format.js'

const products = [{ id: 'p', name: 'Pickle', unit: 'Jars', is_active: true }]
const fields = {
  event_type: 'cash_sale', occurred_at: '2025-12-23', product_id: 'p', quantity: '5.125',
  amount: '1234567890123456.78', order_id: null, related_event_id: null, reverses_id: null,
}
const draft = {
  id: 'd', business_id: 'b', utterance_id: 'u', status: 'pending', fields,
  provenance: { quantity: { state: 'estimated', evidence: 'original <mention>' } },
  missing_fields: [], contradictions: [], potential_duplicates: [], ambiguities: [], corrections: [],
}
const batch = {
  utterance_id: 'u', status: 'review_required', language: 'en-IN', drafts: [draft],
  original_sales: { d: { supplied: { quantity: '5.125' } } },
  clarifications: [], proposals: [{ intent: 'records' }],
}
const event = { ...fields, id: 'e', draft_id: 'd', business_id: 'b', reconciliation_id: null }
const summary = {
  product_id: 'p', available_cash: { state: 'unknown', value: null },
  recorded_inventory: { state: 'confirmed', value: '2' },
  outstanding_receivables: { state: 'confirmed', value: '0.00' },
}
const fail = (status, code) => Response.json({ error: { code } }, { status })

async function start(t, responses = [], initial = batch, options, spoken = false) {
  setApiSession('test')
  t.after(() => setApiSession(null))
  const queue = [{ id: 'u' }, initial, ...responses]
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const path = new URL(url).pathname.replace('/api/v1', '')
    calls.push({ method: options.method, path, body: options.body && JSON.parse(options.body) })
    const result = await queue.shift()
    if (result instanceof Error) throw result
    if (result instanceof Response) return result
    return Response.json(result, { status: path.endsWith('/confirm') ? 201 : 200 })
  })
  let state
  const session = createConversation(next => { state = next }, options)
  const last = () => state.messages.at(-1)
  const act = (kind, changes) => session.reviewDraft(kind, selectedDraft(last()), products, changes)
  session.submit('Activity', 'en-IN', false, spoken)
  await settle()
  return { session, calls, last, act, state: () => state }
}

test('transcript correction awaits verified cancellation and invalidates the old approval', async t => {
  const { session, calls, last, state, act } = await start(t, [
    { ...draft, status: 'rejected' }, { id: 'new' }, { ...batch, utterance_id: 'new',
      drafts: [{ ...draft, id: 'new-draft', utterance_id: 'new' }] },
  ], batch, {}, true)
  const obsolete = selectedDraft(last())
  assert.equal(session.submit('corrected', 'kn-IN'), false)
  const cancel = act('reject')
  assert.equal(session.submit('corrected', 'kn-IN'), false)
  assert.equal(await cancel, true)
  assert.equal(transcriptState(state().messages).editable, true)
  assert.equal(session.submit('corrected', 'kn-IN'), true)
  assert.equal(session.submit('corrected', 'kn-IN'), false)
  await settle()
  await session.reviewDraft('confirm', obsolete, products)
  assert.equal(state().messages[0].text, 'Activity')
  assert.equal(obsolete.provenance.quantity.evidence, 'original <mention>')
  assert.deepEqual(calls.slice(2).map(call => call.path), ['/drafts/d/cancel', '/utterances', '/utterances/new/understand'])
  assert.equal(state().review, undefined)
})

test('uncertain cancellation never allows replacement until the rejection is verified', async t => {
  const { session, act, state, calls } = await start(t, [
    new Error(), { ...draft, status: 'rejected' },
  ], batch, {}, true)
  await act('reject')
  assert.equal(state().review.check, true)
  assert.equal(session.submit('changed', 'en-IN', true), false)
  await act('check')
  assert.equal(transcriptState(state().messages).pending, false)
  assert.deepEqual(calls.slice(2).map(c => c.path), ['/drafts/d/cancel', '/drafts/d'])
})

test('multi-activity corrections leave siblings independent and never replay a confirmed source', async t => {
  const sibling = { ...draft, id: 'other' }
  const { session, act, last, state, calls } = await start(t, [
    { ...draft, status: 'rejected' }, { ...event, draft_id: 'other' }, summary,
  ], { ...batch, drafts: [draft, sibling] }, {}, true)
  session.selectActivity('d')
  await act('reject')
  assert.equal(last().batch.drafts[1].status, 'pending')
  assert.equal(session.submit('replacement', 'en-IN'), false)
  session.selectActivity('other')
  await act('confirm')
  const turn = transcriptState(state().messages)
  assert.equal(turn.editable, false)
  assert.equal(turn.partialReplacement, true)
  assert.equal(session.submit('  ACTIVITY. ', 'en-IN'), false)
  assert.deepEqual(calls.slice(2).map(c => c.path), ['/drafts/d/cancel', '/drafts/other/confirm', '/summary'])
})

test('UUID-specific read-backs follow selection, reject stale language and never replace questions', () => {
  const first = 'ಒಟ್ಟು ₹500.00'
  const second = 'ಒಟ್ಟು ₹600.00'
  const message = { batch: { ...batch, drafts: [draft, { ...draft, id: 'other' }],
    read_backs: { other: second, d: first } } }
  assert.equal(reviewNarration(message, 'kn-IN'), undefined)
  message.selectedId = 'd'
  assert.equal(reviewNarration(message, 'kn-IN'), first)
  message.selectedId = 'other'
  assert.equal(reviewNarration(message, 'kn-IN'), second)
  const fallback = 'Please check these details before you confirm.'
  assert.equal(reviewNarration(message, 'hi-IN'), translate('hi-IN', fallback))
  assert.equal(reviewNarration({ ...message, question: {} }, 'kn-IN'), undefined)
  delete message.batch.read_backs.other
  assert.equal(reviewNarration(message, 'kn-IN'), translate('kn-IN', fallback))
})

test('edit refreshes Hindi narration, rejection invalidates it and neither posts a transaction', async t => {
  const updated = { ...draft, fields: { ...fields, amount: '450.00' } }
  const fresh = { ...batch, drafts: [updated], read_backs: { d: 'कुल ₹450.00' } }
  const { act, last, calls } = await start(t, [updated, fresh, { ...updated, status: 'rejected' }],
    { ...batch, read_backs: { d: 'पुराना विवरण' } })
  assert.equal(reviewNarration(last(), 'hi-IN'), 'पुराना विवरण')
  await act('edit', { ...fields, amount: '450.00' })
  assert.equal(reviewNarration(last(), 'hi-IN'), 'कुल ₹450.00')
  await act('reject')
  assert.equal(reviewNarration(last(), 'hi-IN'), undefined)
  assert.equal(last().batch.read_backs.d, undefined)
  assert.ok(!calls.some(call => call.path.endsWith('/confirm')))
})

test('expense extraction speaks review and receipt once, waits for explicit confirmation and continuation', async t => {
  const expense = { ...fields, event_type: 'expense', quantity: null, product_id: null, amount: '500' }
  const initial = { ...batch, proposals: [], original_sales: {},
    drafts: [{ ...draft, fields: expense, provenance: {} }] }
  const turns = createTurns()
  turns.begin()
  const { session, calls, last, act } = await start(t, [{ ...event, ...expense }, summary], initial)
  const next = (busy = false, playback = { status: 'idle' }) => turns.next({
    message: last(), blocked: pausesVoice(last()), visible: true, mode: 'ready', busy, playback,
  })
  function readLockedReply() {
    const id = last().id
    assert.equal(pausesVoice(last()), true)
    assert.equal(next(true), undefined)
    assert.equal(next(), 'speak')
    for (const status of ['starting', 'speaking']) assert.equal(next(false, { status, id }), undefined)
    assert.equal(next(false, { status: 'idle', completedId: id }), undefined)
    assert.equal(next(), undefined)
  }
  assert.match(last().text, /check these details/)
  readLockedReply()
  assert.deepEqual(calls.map(c => c.path), ['/utterances', '/utterances/u/understand'])
  await act('confirm')
  assert.equal(last().event.event_type, 'expense')
  readLockedReply()
  assert.equal(calls.filter(c => c.path.endsWith('/confirm')).length, 1)
  session.continueConversation(false)
  assert.equal(next(), 'speak')
  assert.equal(next(false, { status: 'idle', completedId: last().id }), 'listen')
})

test('review and success cards keep server fields and effects but hide evidence', async t => {
  const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => vite.close())
  const { default: Review } = await vite.ssrLoadModule('/src/features/understand/DraftReview.jsx')
  const { default: Success } = await vite.ssrLoadModule('/src/components/ui/TransactionConfirmationCard.jsx')
  const examples = {
    opening_stock: ['Stock increase'], production: ['Stock increase'],
    gift: ['Stock reduction'], damage: ['Stock reduction'],
    cash_sale: ['Cash received', 'Stock reduction'], credit_sale: ['Udhaar increase', 'Stock reduction'],
    expense: ['Cash paid'], credit_repayment: ['Cash received', 'Udhaar reduction'],
  }
  for (const [type, effects] of Object.entries(examples)) {
    const stock = effects.some(label => label.startsWith('Stock'))
    const money = !stock || type.endsWith('_sale')
    const values = { ...fields, event_type: type, product_id: stock ? 'p' : null,
      quantity: stock ? fields.quantity : null, amount: money ? fields.amount : null }
    const message = { id: 1, batch: { ...batch, drafts: [{ ...draft, fields: values }] } }
    const html = renderToStaticMarkup(createElement(Review, { messages: [message], catalog: { products } }))
    assert.match(html, /Confirm &amp; record/)
    assert.doesNotMatch(html, /original &lt;mention&gt;|Original details|provenance|Draft for review/)
    assert.match(html, /Not recorded yet/)
    assert.match(html, /Don&#x27;t record this/)
    for (const label of effects) assert.ok(html.includes(label))
    assert.equal(html.includes('Total amount'), money)
    assert.equal(html.includes('Pickle'), stock)
    if (money) assert.ok(html.includes(fields.amount))
    if (type === 'credit_sale') assert.doesNotMatch(html, /Cash received/)
  }
  const html = renderToStaticMarkup(createElement(Success, { event, products }))
  assert.ok(html.includes(event.amount))
  assert.match(html, /Sale recorded/)
  assert.doesNotMatch(html, /demo transaction/i)
})

test('receipt edits validate paise exactly, including beyond safe integer range', () => {
  const sale = { ...fields, event_type: 'credit_sale', received: '1234567890123456.77' }
  assert.equal(settlement(sale).due, '0.01')
  assert.equal(settlement({ ...sale, received: '0' }).partial, false)
  assert.equal(settlement({ ...sale, received: sale.amount }).type, 'cash_sale')
  for (const received of ['-1', '0.001', '1234567890123456.79']) {
    assert.ok(validateChanges(sale, { received }, products).errors.received)
  }
  assert.equal(describe(sale, []).title, 'Partially paid')
})

test('one joint approval carries the receipt, stock proposal and revision', async t => {
  const sale = { ...fields, event_type: 'credit_sale', amount: '650.00', received: '400.00' }
  const item = { ...draft, fields: sale, corrections: [{ received: '400.00' }] }
  const inventory = { d: { kind: 'opening_stock', review_id: 'stock', counted: '10', increase: '10', remaining: '4.875' } }
  const initial = { ...batch, drafts: [item], inventory }
  const { calls, act, last } = await start(t, [{ ...event, ...sale }, summary], initial)
  assert.ok(reviewRows(sale, products).some(([, value]) => value === '250.00'))
  await act('confirm')
  assert.equal(calls[2].body.revision, 1)
  assert.equal(calls[2].body.stock_review_id, 'stock')
  assert.deepEqual(calls[2].body.fields, sale)
  assert.deepEqual(calls.slice(2).map(c => c.path), ['/drafts/d/confirm', '/summary'])
  assert.equal(last().event.received, '400.00')
})

test('unknown, zero, precision and calendar validation remain distinct', () => {
  const allow = amount => reviewPolicy(batch, { ...draft, fields: { ...fields, amount } }, null, products).confirm
  assert.equal(allow(null), false)
  assert.equal(allow('0.00'), true)
  assert.equal(reviewRows({ ...fields, amount: null }, products).at(-1)[1], 'Unknown')
  const invalid = validateChanges(fields, { amount: '0.001', quantity: '0', occurred_at: '2025-02-29',
    event_type: 'advance', product_id: 'inactive' }, products)
  assert.equal(Object.keys(invalid.errors).length, 5)
  assert.deepEqual(invalid.changes, {})
})

test('edit sends only explicit changes, retains evidence and never recalculates totals', async t => {
  const edited = { ...draft, fields: { ...fields, quantity: '1.001' }, provenance: { quantity: { state: 'confirmed' } } }
  const refreshed = { ...batch, drafts: [edited] }
  const { act, last, calls, state } = await start(t, [edited, refreshed])
  await act('edit', { ...fields, quantity: '1.001', invented: 'no' })
  assert.deepEqual(calls[2], { method: 'PATCH', path: '/drafts/d', body: { quantity: '1.001' } })
  assert.deepEqual(last().batch, refreshed)
  assert.deepEqual(state().messages[1].batch, batch)
  assert.equal(calls.length, 4)
})

test('pending confirmation locks duplicate and conflicting actions and refreshes balances once', async t => {
  const pending = Promise.withResolvers()
  const { act, last, calls, state, session } = await start(t, [pending.promise, summary])
  const first = act('confirm')
  await act('confirm')
  await act('reject')
  await act('edit', { quantity: '2' })
  assert.equal(session.submit('next', 'en-IN'), false)
  assert.equal(calls.length, 3)
  assert.equal(last().event, undefined)
  assert.deepEqual(calls[2].body.fields, fields)
  assert.ok(calls[2].body.idempotency_key)
  pending.resolve(event)
  await first
  assert.deepEqual(last().event, event)
  assert.deepEqual(state().summary, summary)
  assert.equal(calls[3].path, '/summary')
  session.continueConversation(true)
  assert.equal(last().closing, true)
  assert.equal(calls.length, 4)
})

test('uncertain confirmation checks pending state and reuses identical intent only on deliberate retry', async t => {
  const { act, calls, state } = await start(t, [new Error('offline'), draft, batch, event, summary])
  await act('confirm')
  assert.ok(state().review.check)
  await act('confirm')
  assert.equal(calls.length, 3)
  await act('check')
  assert.equal(calls.length, 5)
  assert.equal(calls[3].method, 'GET')
  await act('confirm')
  assert.deepEqual(calls[5], calls[2])
})

test('lost receipt recovers the actual event without any replay', async t => {
  const { act, calls, last } = await start(t, [new Error(), { ...draft, status: 'confirmed' }, [event], summary])
  await act('confirm')
  await act('check')
  assert.deepEqual(last().event, event)
  assert.deepEqual(calls.slice(3).map(c => c.path), ['/drafts/d', '/events', '/summary'])
})

test('editing after recovery invalidates the earlier confirmation intent', async t => {
  const edited = { ...draft, fields: { ...fields, amount: '1.23' } }
  const { act, calls } = await start(t, [new Error(), draft, batch, edited, { ...batch, drafts: [edited] },
    { ...event, amount: '1.23' }, summary])
  await act('confirm')
  await act('check')
  await act('edit', { amount: '1.23' })
  await act('confirm')
  assert.notEqual(calls[7].body.idempotency_key, calls[2].body.idempotency_key)
  assert.deepEqual(calls[7].body.fields, edited.fields)
})

test('stale confirmation requires fresh review and rejects old UI callbacks', async t => {
  const edited = { ...draft, fields: { ...fields, quantity: '1' } }
  const { act, last, calls, session } = await start(t, [fail(409, 'stale_draft'), edited, { ...batch, drafts: [edited] }])
  const old = selectedDraft(last())
  await act('confirm')
  await act('check')
  await session.reviewDraft('confirm', old, products)
  assert.equal(calls.length, 5)
  assert.equal(selectedDraft(last()).fields.quantity, '1')
})

test('rejection requires explicit action and a verified rejected response', async t => {
  const { act, calls, last } = await start(t, [{ ...draft, status: 'rejected' }])
  assert.equal(calls.length, 2)
  await act('reject')
  assert.deepEqual(calls[2], { method: 'POST', path: '/drafts/d/cancel', body: undefined })
  assert.equal(selectedDraft(last()).status, 'rejected')
  assert.equal(last().event, undefined)
  assert.equal(calls.length, 3)
})

test('only the selected activity is posted and sibling statuses and proposals survive', async t => {
  const siblings = ['confirmed', 'rejected', 'pending'].map(status => ({ ...draft, status, id: status }))
  const { act, session, calls, last } = await start(t, [event, summary], { ...batch, drafts: [...siblings, draft] })
  await act('confirm')
  assert.equal(calls.length, 2)
  session.selectActivity('d')
  await act('confirm')
  assert.deepEqual(last().batch.drafts.slice(0, 3), siblings)
  assert.deepEqual(last().batch.proposals, batch.proposals)
  assert.equal(selectedDraft(last()).status, 'confirmed')
  session.selectActivity('pending')
  assert.equal(selectedDraft(last()).status, 'pending')
  assert.equal(calls.length, 4)
})

test('confirmation replaces the shared Home balance even after a failed refresh', async t => {
  const business = createBusinessData({ user_id: 'owner' })
  const { act, calls, last, session } = await start(t, [
    { id: 'b', owner_id: 'owner', name: 'Kitchen', opening_cash: null },
    [{ ...products[0], business_id: 'b' }],
    { ...summary, recorded_inventory: { state: 'confirmed', value: '7.125' } },
    event, new Error(), summary,
  ], batch, { business })
  assert.equal((await business.summary()).recorded_inventory.value, '7.125')
  await act('confirm')
  assert.deepEqual(last().event, event)
  await session.retrySummary()
  assert.deepEqual(await business.summary(), summary)
  assert.deepEqual(calls.slice(5).map(c => c.path), ['/drafts/d/confirm', '/summary', '/summary'])
})

test('My Business reads both confirmed entries and fresh balances after joint approval', async t => {
  const business = createBusinessData({ user_id: 'owner' })
  const inventory = { d: { product: 'Pickle', unit: 'Jars', recorded: '0', version: 0,
    kind: 'opening_stock', review_id: 'joint', counted: '7.125', increase: '7.125', remaining: '2' } }
  const opening = { ...event, id: 'opening', draft_id: 'other', event_type: 'opening_stock',
    quantity: '7.125', amount: null }
  const page = events => ({ business_id: 'b', offset: 0, limit: 5, total_events: events.length,
    products, confirmed_activity: {}, events })
  const { act, calls } = await start(t, [
    { id: 'b', owner_id: 'owner', name: 'Kitchen', opening_cash: null },
    [{ ...products[0], business_id: 'b' }],
    { ...summary, recorded_inventory: { state: 'confirmed', value: '0' } },
    page([]), event, summary, page([opening, event]),
  ], { ...batch, inventory }, { business })
  const diary = () => business.readRecords('b', { size: 5 }, new AbortController().signal)
  assert.equal((await business.summary()).recorded_inventory.value, '0')
  assert.equal((await diary()).total_events, 0)
  await act('confirm')
  assert.deepEqual(await business.summary(), summary)
  assert.deepEqual((await diary()).events.map(item => item.event_type), ['cash_sale', 'opening_stock'])
  assert.deepEqual(calls.slice(-3).map(call => call.path), ['/drafts/d/confirm', '/summary', '/records'])
})

test('summary failure keeps confirmed event and retry reads only balances', async t => {
  const { act, calls, state, last, session } = await start(t, [event, new Error(), summary])
  await act('confirm')
  assert.ok(state().summaryError)
  assert.deepEqual(last().event, event)
  await act('confirm')
  await session.retrySummary()
  assert.deepEqual(calls.slice(3).map(c => c.path), ['/summary', '/summary'])
  assert.equal(state().summaryError, false)
})

test('dedicated operations, incomplete, partial and contradictory drafts cannot confirm', async t => {
  for (const event_type of ['order_acceptance', 'advance', 'reversal', 'customer_return']) {
    assert.ok(!reviewPolicy(batch, { ...draft, fields: { ...fields, event_type } }, null, products).confirm)
  }
  for (const extra of [{ missing_fields: ['amount'] }, { contradictions: ['Check price'] }]) {
    assert.ok(!reviewPolicy(batch, { ...draft, ...extra }, null, products).confirm)
  }
  assert.ok(!reviewPolicy({ ...batch, original_sales: { d: { unsupported_partial: true } } }, draft, null, products).confirm)
  const { act, calls } = await start(t, [], batch, { reconciliation: true })
  await act('confirm')
  await act('reject')
  assert.equal(calls.length, 2)
})

test('insufficient stock leaves the review open without posting or retrying automatically', async t => {
  const { act, calls, state, last } = await start(t, [fail(409, 'insufficient_stock'), draft, batch, event, summary])
  await act('confirm')
  assert.equal(state().review.insufficientStock, true)
  assert.match(state().review.error, /Not recorded.*stock/)
  assert.ok(state().review.check && !state().review.intent)
  assert.equal(selectedDraft(last()).status, 'pending')
  await act('confirm')
  assert.deepEqual(calls.slice(2).map(call => call.path), ['/drafts/d/confirm'])
  await act('check')
  await act('confirm')
  assert.equal(selectedDraft(last()).status, 'confirmed')
  assert.equal(last().event.id, event.id)
  assert.deepEqual(calls.slice(3).map(call => call.path), ['/drafts/d', '/utterances/u/understand', '/drafts/d/confirm', '/summary'])
})

test('server reservation disables further ordinary writes', async t => {
  const { act, calls, state } = await start(t, [fail(409, 'reserved_draft')])
  await act('confirm')
  assert.ok(state().review.reserved)
  await act('reject')
  await act('confirm')
  assert.equal(calls.length, 3)
})

test('validation failure and mismatched event never produce a receipt or refresh balances', async t => {
  const { act, calls, last, state } = await start(t, [
    fail(422, 'invalid_event'), { ...event, draft_id: 'sibling' },
  ])
  await act('confirm')
  assert.equal(selectedDraft(last()).status, 'pending')
  assert.match(state().review.error, /date and amounts/)
  await act('confirm')
  assert.ok(state().review.check)
  assert.equal(last().event, undefined)
  assert.ok(!calls.some(call => call.path === '/summary'))
})

test('lost rejection response requires a read and never simulates recording', async t => {
  const { act, last, calls } = await start(t, [new Error(), { ...draft, status: 'rejected' }])
  await act('reject')
  assert.equal(selectedDraft(last()).status, 'pending')
  await act('reject')
  await act('check')
  assert.equal(selectedDraft(last()).status, 'rejected')
  assert.equal(last().event, undefined)
  assert.deepEqual(calls.slice(2).map(call => call.path), ['/drafts/d/cancel', '/drafts/d'])
})

test('an unresolved stock observation prevents individual posting', async t => {
  const { act, calls } = await start(t, [], { ...batch, proposals: [{ intent: 'stock_observation' }] })
  await act('confirm')
  assert.equal(calls.length, 2)
})

test('expiry clears private review state', async t => {
  const statuses = []
  t.after(watchSessionIssues(status => statuses.push(status)))
  const { act, state } = await start(t, [fail(401, 'unauthorized')])
  await act('confirm')
  assert.deepEqual(statuses, [401])
  assert.deepEqual(state().messages, [])
})

for (const reason of ['reset', 'logout']) {
  test('late confirmation ignored after ' + reason, async t => {
    const late = Promise.withResolvers()
    const { session, act, calls, state } = await start(t, [late.promise])
    const request = act('confirm')
    if (reason === 'reset') session.reset()
    else setApiSession(null)
    late.resolve(event)
    await request
    assert.deepEqual(state().messages, [])
    assert.equal(calls.length, 3)
  })
}

test('inventory review keeps the sale unchanged and requires a separate explicit joint approval', async t => {
  const check = { product: 'Pickle', unit: 'Jars', recorded: '2', kind: 'stock_adjustment', version: 1, review_id: null }
  const initial = { ...batch, inventory: { d: check } }
  const reviewed = { ...batch, inventory: { d: { ...check, review_id: 'proposal', counted: '10', increase: '8', remaining: '4.875' } } }
  const { session, calls, act, last } = await start(t, [reviewed, event, summary], initial)
  assert.equal(last().question.field, 'stock_count')
  assert.equal(reviewPolicy(initial, draft, null, products).confirm, false)
  await act('confirm')
  assert.ok(session.followUp('No'))
  assert.ok(session.followUp('हाँ'))
  assert.equal(calls.length, 2)
  assert.ok(session.answerTranscript(last().question, 'I had ten jars'))
  await settle()
  assert.equal(last().question, null)
  assert.equal(calls.length, 3)
  assert.deepEqual(calls[2].body, { answer: 'I had ten jars', pending_draft_id: 'd', revision: 0,
    stock: { version: 1, review_id: null } })
  assert.equal(reviewPolicy(reviewed, draft, null, products).confirm, true)
  assert.equal(reviewPolicy(reviewed, draft, { error: 'Invalid new count' }, products).confirm, false)
  await act('confirm')
  assert.deepEqual(calls[3].body.fields, fields)
  assert.equal(calls[3].body.stock_review_id, 'proposal')
  assert.deepEqual(calls.slice(3).map(call => call.path), ['/drafts/d/confirm', '/summary'])
  assert.equal(last().event.id, event.id)
})
