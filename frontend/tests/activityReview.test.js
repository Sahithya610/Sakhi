import assert from 'node:assert/strict'
import test from 'node:test'
import { setImmediate as settle } from 'node:timers/promises'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { setApiSession } from '../src/services/api.js'
import { createConversation } from '../src/features/understand/conversation.js'
import { activityDetails, activityStatus } from '../src/features/understand/activities.js'

const sale = {
  id: 'z', status: 'pending', fields: { event_type: 'cash_sale', product_id: 'p', quantity: '2.500', amount: '25.00' },
  missing_fields: [], potential_duplicates: ['Check previous sale'],
}
const expense = {
  id: 'a', status: 'pending', fields: { event_type: 'expense', amount: null }, missing_fields: ['amount'],
}
const batch = {
  utterance_id: 'source', status: 'clarification_required',
  drafts: [sale, expense, { ...expense, id: 'c' }],
  original_sales: { z: { supplied: { stated_total: '25.00' } } },
  proposals: [{ intent: 'stock_observation' }, { intent: 'order_check' }],
  clarifications: [{ draft_id: 'c', action: 'edit' }, { draft_id: 'a', action: 'edit' }],
}

async function setup(t, initial = batch, ...results) {
  const responses = [{ id: 'source' }, initial, ...results]
  const calls = []
  setApiSession('test')
  t.after(() => setApiSession(null))
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([options.method, new URL(url).pathname, JSON.parse(options.body)])
    const result = await responses.shift()
    return result instanceof Response ? result : Response.json(result)
  })
  let state
  const session = createConversation(next => { state = next })
  session.submit('test', 'en-IN')
  await settle()
  return { session, calls, last: () => state.messages.at(-1), state: () => state }
}

test('single draft asks directly without selection', async t => {
  const { last, session } = await setup(t, { ...batch, drafts: [expense] })
  assert.equal(last().question.draft.id, 'a')
  session.selectActivity('z')
  assert.equal(last().question.field, 'amount')
})

test('overview displays ordered rows, statuses, warnings and separate proposals', async t => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
  t.after(() => server.close())
  const { default: Review } = await server.ssrLoadModule('/src/features/understand/ActivityReview.jsx')
  const { session, last } = await setup(t)
  const render = () => renderToStaticMarkup(createElement(Review, {
    session, message: last(), catalog: { products: [{ id: 'p', name: 'Pickle', unit: 'kg' }] },
  }))
  const html = render()
  assert.match(html, /Your business activities/)
  assert.match(html, /3 activities/)
  assert.match(html, /Pickle · 2.500 kg · ₹25.00.*Expense/s)
  assert.doesNotMatch(html, /Check previous sale/)
  assert.match(html, /You may have recorded this already/)
  assert.match(html, /Needs information/)
  assert.match(html, /Review activities/)
  assert.match(html, /Correct stock.*Decide/s)
  assert.doesNotMatch(html, /Continue/)
  session.selectActivity('a')
  assert.match(render(), /Activity 2 of 3.*Continue/s)
  assert.doesNotMatch(render(), /Your business activities/)
})

test('unknown values stay absent, explicit zero and exact decimals survive', () => {
  assert.equal(activityDetails(batch, expense).details, '')
  assert.equal(activityDetails(batch, { fields: { amount: '0.00' } }).details, '₹0.00')
  assert.equal(activityDetails(batch, sale).details, 'Quantity 2.500 · ₹25.00')
})

test('confirmed and rejected require server status, unsupported activities stay separate', () => {
  const status = draft => activityStatus(batch, draft)
  assert.deepEqual([sale, expense, { ...sale, status: 'confirmed' }, { ...sale, status: 'rejected' }].map(status),
    ['Ready for review', 'Needs information', 'Already confirmed', 'Rejected'])
  for (const event_type of ['advance', 'customer_return', 'reversal', 'order_acceptance']) {
    assert.equal(status({ ...sale, fields: { event_type } }), 'Requires a separate workflow')
  }
  assert.equal(activityStatus({ ...batch, original_sales: { z: { unsupported_partial: true } } }, sale),
    'Requires a separate workflow')
  assert.equal(status({ ...sale, contradictions: ['Check total'] }), 'Needs information')
})

test('navigation isolates unfinished input and errors without writing or resolving siblings', async t => {
  const { last, state, session, calls } = await setup(t, batch, new Response(null, { status: 422 }))
  assert.equal(last().question, null)
  session.selectActivity('z')
  assert.equal(last().question, null)
  session.selectActivity('a')
  session.rememberAnswer('a', 'amount', '12.30')
  session.selectActivity('c')
  assert.equal(last().question.previousValue, undefined)
  await session.answer('a', 'amount', '12.30', '₹12.30')
  assert.equal(calls.length, 2)
  await session.answer('c', 'amount', '25', '₹25')
  assert.ok(state().correction.error)
  session.selectActivity('a')
  assert.equal(state().correction, undefined)
  assert.equal(last().question.previousValue, '12.30')
  session.selectActivity(null)
  assert.equal(last().question, null)
  session.selectActivity('c')
  assert.ok(state().correction.error)
  assert.equal(calls.length, 3)
})

test('refresh follows the actual ID across reordered drafts and keeps the rest of the batch', async t => {
  const updated = { ...expense, fields: { event_type: 'expense', amount: '12.30' }, missing_fields: [] }
  const fresh = { ...batch, drafts: [updated, sale, batch.drafts[2]], clarifications: [batch.clarifications[0]] }
  const { last, session, calls } = await setup(t, batch, updated, fresh)
  session.selectActivity('a')
  await session.answer('a', 'amount', '12.30', '₹12.30')
  assert.equal(last().selectedId, 'a')
  assert.equal(last().question, null)
  assert.deepEqual(last().batch, fresh)
  session.selectActivity('c')
  assert.equal(last().question.draft.id, 'c')
  assert.deepEqual(calls.slice(2), [
    ['PATCH', '/api/v1/drafts/a', { amount: '12.30' }],
    ['POST', '/api/v1/utterances/source/understand', {}],
  ])
})

test('reset during a correction ignores late results and prevents duplicate requests', async t => {
  const late = Promise.withResolvers()
  const { session, calls, state } = await setup(t, batch, late.promise)
  session.selectActivity('a')
  const send = () => session.answer('a', 'amount', '12.30', '₹12.30')
  const pending = send()
  await send()
  session.reset()
  late.resolve(expense)
  await pending
  assert.equal(calls.length, 3)
  assert.deepEqual(state().messages, [])
})
