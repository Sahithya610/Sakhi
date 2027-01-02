import test from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import { createConversation } from '../src/features/understand/conversation.js'
import { stockAnswer, stockText, stockLabels } from '../src/features/understand/stockIntent.js'
import { translate } from '../src/i18n/translate.js'
import { setApiSession } from '../src/services/api.js'
import { createCheck } from '../src/features/reconcile/flow.js'
import { createDemo } from '../src/previews/stockDemo.js'
import { activityDates } from '../src/features/understand/clarifications.js'

const stock = { kind: 'ambiguous', product_id: 'rice', product: 'Rice', unit: 'kg', quantity: '8', recorded: '2', version: 1 }
const batch = { utterance_id: 'source', stock_intent: stock, status: 'clarification_required',
  clarifications: [], original_sales: {}, proposals: [], drafts: [] }

function connect(t, ...responses) {
  setApiSession('founder')
  t.after(() => setApiSession(null))
  const calls = []
  const states = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ path: new URL(url).pathname, body: JSON.parse(options.body) })
    const response = await responses.shift()
    return response instanceof Response ? response : Response.json(response)
  })
  const session = createConversation(state => states.push(state), { quickStock: true })
  return { session, calls, states, last: () => states.at(-1).messages.at(-1) }
}

for (const [locale, total, more] of [
  ['en-IN', 'eight kg in total', '8 kg more'], ['te-IN', 'మొత్తం', 'అదనంగా'],
  ['hi-IN', 'कुल 8 kg', 'और'], ['kn-IN', 'ಒಟ್ಟು', 'ಹೆಚ್ಚು'],
]) {
  test('whole spoken and typed stock answers in ' + locale, () => {
    assert.equal(stockAnswer(stock, total, locale).kind, 'count')
    const next = stockAnswer(stock, more, locale)
    assert.equal(next.kind, 'more')
    for (const kind of ['production', 'stock_received']) {
      assert.equal(stockAnswer(next, translate(locale, stockLabels[kind]), locale).kind, kind)
    }
    assert.ok(stockText(stock, locale).includes('8 kg'))
    assert.equal(stockText(stock, locale).includes('Do you mean'), locale === 'en-IN')
    for (const text of ['not more', '9 kg more', '8 jars total', 'total or more', 'yesterday']) {
      assert.equal(stockAnswer(stock, text, locale), null)
    }
  })
}

test('a total is a proposed count, never an eight-unit movement', async t => {
  const { session, last, calls } = connect(t, { id: 'source' }, batch)
  session.submit('I already have 8 kg', 'en-IN')
  await settle()
  assert.equal(calls[1].body.quick_stock, true)
  session.submit('in total', 'en-IN', false, true)
  assert.equal(last().stock.kind, 'count')
  assert.equal(last().stock.quantity, '8')
  assert.equal(calls.length, 2)
  const demo = createDemo()
  const check = createCheck(demo.business, demo.api)
  await check.start()
  check.input({ count: '2' })
  await check.observe(true)
  check.guide('damage', 'I damaged')
  check.answerGuide('quantity', '16')
  await check.answerGuide('occurred_at', activityDates()[1], 'en-IN')
  await check.saveAndReview()
  await check.confirm()
  check.another()
  check.input({ count: last().stock.quantity })
  await check.observe(true)
  assert.equal(check.snapshot().review.discrepancy.value, '6')
  assert.equal(check.snapshot().items.length, 0)
  await check.confirm()
  assert.equal((await demo.business.summary()).recorded_inventory.value, '2')
  check.guide('production', 'I produced')
  check.answerGuide('quantity', '6')
  await check.answerGuide('occurred_at', activityDates()[1], 'en-IN')
  await check.saveAndReview()
  assert.equal((await demo.business.summary()).recorded_inventory.value, '2')
  await check.confirm()
  assert.equal((await demo.business.summary()).recorded_inventory.value, '8')
})

test('additional stock keeps its source and exact choice across retry and double submission', async t => {
  const draft = { id: 'draft', status: 'pending', fields: { event_type: 'production', product_id: 'rice', quantity: '8' },
    missing_fields: ['occurred_at'], corrections: [] }
  const { session, last, calls } = connect(t, { id: 'source' }, batch, Response.json({}, { status: 503 }),
    { ...batch, stock_intent: null, drafts: [draft] })
  session.submit('I already have 8 kg', 'en-IN')
  await settle()
  session.submit('more', 'en-IN')
  assert.equal(last().stock.kind, 'more')
  session.submit('made', 'en-IN', false, true)
  assert.equal(session.submit('made', 'en-IN'), false)
  await settle()
  session.retry()
  session.retry()
  await settle()
  assert.equal(calls.length, 4)
  assert.deepEqual(calls[2], calls[3])
  assert.match(calls[2].path, /utterances\/source\/understand$/)
  assert.deepEqual(calls[2].body.stock_choice, { kind: 'production', quantity: '8', product_id: 'rice' })
  assert.equal(last().question.field, 'occurred_at')
  assert.ok(!calls.some(call => call.path.includes('/confirm')))
})

test('a historical count requires a fresh answer and never supplies its old quantity', async t => {
  const { session, calls, last } = connect(t, { id: 'source' },
    { ...batch, stock_intent: { ...stock, kind: 'historical' } })
  session.submit('Yesterday I had 8 kg', 'en-IN')
  await settle()
  assert.equal(last().stock.kind, 'historical')
  session.submit('three kg', 'en-IN', false, true)
  assert.equal(last().stock.kind, 'count')
  assert.equal(last().stock.quantity, '3')
  assert.equal(calls.length, 2)
})

test('disposing a conversation drops an in-flight stock clarification', async t => {
  let release
  const late = new Promise(resolve => { release = resolve })
  const { session, states } = connect(t, { id: 'source' }, late)
  session.submit('I already have 8 kg', 'en-IN')
  await settle()
  session.dispose()
  const count = states.length
  release(batch)
  await settle()
  assert.equal(states.length, count)
})
