import test from 'node:test'
import assert from 'node:assert/strict'
import { build } from 'vite'
import { guidance } from '../src/features/decide/guidance.js'
import { translate } from '../src/i18n/translate.js'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'
import { createBusinessData } from '../src/features/business/data.js'
import { createAdvisor } from '../src/features/decide/advisor.js'
import { canAccept, orderErrors, profileErrors, receiptErrors, proposedOrder } from '../src/features/decide/rules.js'
import { orderDemo, sampleCost, sampleTerms } from '../src/previews/orderDemo.js'

const terms = sampleTerms()
const invalid = object => Object.keys(object).length > 0

test('Decide quantities, prices and dates preserve backend precision and distinguish zero', () => {
  assert.deepEqual(orderErrors({ ...terms, quantity: '999999999999999.999', unit_selling_price: '9999999999999999.99' }), {})
  for (const quantity of ['', null, '0', '0.000', '1.0001', '-1', '1e2', '1000000000000000']) {
    assert.ok(orderErrors({ ...terms, quantity }).quantity)
  }
  for (const unit_selling_price of ['', null, '1.001', '-0.01', '10000000000000000']) {
    assert.ok(orderErrors({ ...terms, unit_selling_price }).unit_selling_price)
  }
  assert.deepEqual(orderErrors({ ...terms, quantity: '0.001', unit_selling_price: '0.00' }), {})
  for (const deadline of ['2000-01-01', '2100-02-29', '', null]) assert.ok(orderErrors({ ...terms, deadline }).deadline)
})

test('cost profile requires a positive batch and accepts unknown capacity and genuine free materials', () => {
  assert.deepEqual(profileErrors({ ...sampleCost, batch_material_cost: '0' }), {})
  for (const daily_capacity of ['0', '0.000', '1.2222', '', undefined]) assert.ok(invalid(profileErrors({ ...sampleCost, daily_capacity })))
  assert.ok(invalid(profileErrors({ ...sampleCost, batch_quantity: '0' })))
  assert.ok(invalid(profileErrors({ ...sampleCost, batch_material_cost: '' })))
})

test('receipt requires positive money and excludes future times', () => {
  assert.ok(receiptErrors({ amount: '0.00' }).amount)
  assert.ok(receiptErrors({ amount: '1', when: '2999-01-01T12:30' }).when)
  assert.deepEqual(receiptErrors({ amount: '0.01', when: '2025-01-01T10:15' }), {})
})

test('Understand proposals cannot supply trusted IDs, convert a total into a unit price or infer dates', () => {
  const proposal = { intent: 'order_check', product_id: 'foreign', quantity: '3.500', stated_total: '600.00', date_reference: 'soon' }
  assert.deepEqual(proposedOrder(proposal), { quantity: '3.500', unit_selling_price: '', deadline: '' })
  for (const intent of ['order_acceptance', 'order_reassessment', 'advance']) assert.equal(proposedOrder({ intent }), null)
})

async function start(demo = orderDemo()) {
  const advisor = createAdvisor(demo.business, demo.api)
  await advisor.start()
  return advisor
}
async function cost(advisor, values = sampleCost) {
  advisor.input({ page: 'costReview', cost: values, returnTo: 'welcome' })
  await advisor.saveProfile()
}
async function check(advisor, order = terms) {
  advisor.input({ page: 'orderReview', order })
  await advisor.check()
}
async function ready(demo = orderDemo()) {
  const advisor = await start(demo)
  await cost(advisor)
  await check(advisor)
  return advisor
}
function approve(advisor) {
  advisor.input({ page: 'accept', acknowledged: true })
  return advisor.accept()
}
function receipt(advisor, amount = '200.00', when = '') {
  advisor.openAdvance()
  advisor.input({ page: 'advanceReview', advance: { amount, when }, received: true })
}

test('guidance uses the reported gap, capped advance and supported alternatives', async () => {
  const t = translate.bind(null, 'en-IN')
  const advisor = await ready()
  const state = advisor.snapshot()
  const before = guidance(state, t)
  assert.match(before.why.join(' '), /28 .*₹199\.34/)
  assert.match(before.step, /advance of ₹199\.34/)
  assert.ok(before.options.some(option => option.includes('12')))
  const capped = { ...state, result: { ...state.result, suggested_advance: '50.00' } }
  assert.match(guidance(capped, t).step, /₹50\.00/)
  assert.equal(guidance({ ...state, stale: true }, t).action, 'revise')
  assert.equal(guidance({ ...state, refreshFailed: true }, t).action, 'refresh')
  await approve(advisor)
  receipt(advisor)
  await advisor.advance()
  const after = guidance(advisor.snapshot(), t)
  assert.equal(after.title, before.title)
  assert.match(after.why.join(' '), /No extra money.*each day/)
  assert.equal(after.action, 'costs')
  assert.doesNotMatch(after.step, /advance/)
})

test('missing and insufficient inputs never suggest accepting or inventing a deadline', async () => {
  const t = translate.bind(null, 'en-IN')
  const advisor = await start(orderDemo({ unknown: true }))
  await check(advisor)
  const state = advisor.snapshot()
  const missing = guidance(state, t)
  assert.equal(missing.action, 'costs')
  assert.doesNotMatch(missing.why.join(' '), /No extra money/)
  const result = { ...state.result, feasibility_status: 'infeasible', capacity_assessment: 'insufficient',
    minimum_production_days: 20, alternatives: [] }
  assert.deepEqual(guidance({ ...state, result }, t).options, [])
  result.alternatives.push('Allow at least 20 production days including prior commitments.')
  const advice = guidance({ ...state, result }, t)
  assert.match(advice.options[0], /20 days/)
  assert.equal(advice.action, 'revise')
})

test('unknown cash, missing profile and sufficient stock remain distinct', async () => {
  const advisor = await start(orderDemo({ unknown: true }))
  await check(advisor)
  const { result } = advisor.snapshot()
  assert.equal(result.feasibility_status, 'unknown')
  assert.equal(result.available_cash.value, null)
  assert.equal(result.cash_shortfall.value, null)
  assert.equal(result.estimated_material_cost.value, null)
  assert.equal(canAccept(result, true), false)
  await check(advisor, { ...terms, quantity: '12' })
  const enough = advisor.snapshot().result
  assert.equal(enough.feasibility_status, 'feasible')
  assert.equal(enough.estimated_material_cost.value, '0.00')
  assert.equal(enough.cash_shortfall.value, '0.00')
  assert.ok(canAccept(enough, false))
})

test('mismatched order terms never unlock an acceptance screen', async () => {
  const demo = orderDemo()
  const actual = demo.api.check
  demo.api.check = body => actual({ ...body, unit_selling_price: '0.01' })
  const advisor = await start(demo)
  await check(advisor)
  assert.equal(advisor.snapshot().result, undefined)
  assert.ok(advisor.snapshot().checkUnknown)
})

test('one accepted order reserves stock against other checks without double counting itself', async () => {
  const advisor = await ready()
  await approve(advisor)
  await advisor.reassess()
  assert.equal(advisor.snapshot().result.available_stock.value, '12')
  await check(advisor, { ...terms, quantity: '1.25' })
  assert.equal(advisor.snapshot().result.available_stock.value, '0')
  assert.equal(advisor.snapshot().result.additional_production_required.value, '1.25')
  assert.equal(advisor.snapshot().result.reserved_material_funding, '1689.34')
})

test('rounds a fractional material need upward without converting cost into an expense', async () => {
  const advisor = await start()
  await cost(advisor, { ...sampleCost, batch_quantity: '3', batch_material_cost: '1.00', daily_capacity: '1' })
  await check(advisor, { ...terms, quantity: '12.001' })
  assert.equal(advisor.snapshot().result.estimated_material_cost.value, '0.01')
  assert.equal(advisor.snapshot().result.available_cash.value, '1490.00')
})

test('profile changes refresh the same order but cannot replace the pending acceptance snapshot', async () => {
  const advisor = await ready()
  const id = advisor.snapshot().result.order_id
  await cost(advisor, { ...sampleCost, daily_capacity: '1' })
  assert.equal(advisor.snapshot().result.order_id, id)
  assert.equal(advisor.snapshot().result.feasibility_status, 'infeasible')
  assert.ok(advisor.snapshot().stale)
  await approve(advisor)
  assert.ok(!advisor.snapshot().accepted)
  advisor.openCosts()
  assert.equal(advisor.snapshot().cost.daily_capacity, '1')
})

test('even with sufficient funding unknown capacity keeps a conditional decision', async () => {
  const advisor = await ready()
  await approve(advisor)
  receipt(advisor)
  await advisor.advance()
  const { result } = advisor.snapshot()
  assert.equal(result.cash_shortfall.value, '0.00')
  assert.equal(result.capacity_assessment, 'unknown')
  assert.equal(result.feasibility_status, 'conditional')
  assert.equal(result.inputs.profile.daily_capacity, null)
})

test('each order retains its own identifier when switching between checks', async () => {
  const advisor = await ready()
  const id = advisor.snapshot().result.order_id
  await check(advisor, { ...terms, quantity: '5' })
  assert.notEqual(advisor.snapshot().result.order_id, id)
  await advisor.open(advisor.snapshot().previous[0])
  assert.equal(advisor.snapshot().result.order_id, id)
})

test('late checks are ignored after session cleanup', async () => {
  const demo = orderDemo()
  const late = Promise.withResolvers()
  const advisor = await start({ ...demo, api: { ...demo.api, check: () => late.promise } })
  const pending = check(advisor)
  advisor.clear()
  late.resolve(await demo.api.check({ ...terms, product_id: 'old' }))
  await pending
  assert.equal(advisor.snapshot().result, undefined)
  assert.equal(advisor.snapshot().product, undefined)
})

// Exercise the actual API client with intercepted HTTP calls only.
async function connected(t, flags = {}) {
  const demo = orderDemo()
  const { product } = await demo.business.setup()
  const calls = []
  setApiSession('test-token')
  t.after(() => setApiSession(null))
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const path = new URL(url).pathname.replace('/api/v1', '')
    const [, resource, id, action] = path.split('/')
    const body = options.body && JSON.parse(options.body)
    calls.push({ path, options, body })
    const fail = (status, code) => Response.json({ error: { code } }, { status })
    if (flags.issue) return fail(flags.issue, 'unauthorized')
    if (path === '/businesses/me') return Response.json({ id: product.business_id, owner_id: 'owner', name: 'Kitchen', opening_cash: '0.00' })
    if (path === '/products') return Response.json([product])
    if (path === '/summary') {
      if (flags.summaryDown) throw new Error()
      return Response.json(await demo.business.summary())
    }
    if (path === '/cost-profile') return Response.json(await demo.api.profile(body))
    if (path === '/orders/check') {
      const result = await demo.api.check(body)
      if (flags.lostCheck) throw new Error()
      return Response.json(result)
    }
    if (resource === 'utterances') {
      if (!id) return Response.json(await demo.api.createUtterance(body.original_text, body.language), { status: 201 })
      if (flags.providerDown) return fail(503, 'extraction_unavailable')
      return Response.json(await demo.api.understandUtterance(id))
    }
    if (action === 'decision') {
      if (flags.decisionDown) throw new Error()
      return Response.json(await demo.api.decision(id))
    }
    if (path === '/events') return Response.json(flags.event ? [flags.event] : [])
    if (action === 'accept' || action === 'advance') {
      if (flags.conflict) return fail(409, flags.conflict)
      if (flags.notSent) throw new Error()
      const result = await demo.api[action](id, body)
      if (action === 'accept') flags.event = { order_id: id, event_type: 'order_acceptance' }
      if (flags.lost === action) throw new Error()
      return Response.json(result, { status: action === 'advance' ? 201 : 200 })
    }
    throw new Error('Unexpected route')
  })
  const business = createBusinessData({ user_id: 'owner' })
  const advisor = createAdvisor(business)
  await advisor.start()
  return { advisor, business, calls, product }
}

test('canonical HTTP contract, explicit actions, exact projections, duplicate prevention and balance refresh', async t => {
  const { advisor, business, calls, product } = await connected(t)
  const before = await business.summary()
  await cost(advisor)
  await check(advisor)
  const { result } = advisor.snapshot()
  assert.equal(result.additional_production_required.value, '28')
  assert.equal(result.estimated_material_cost.value, '1689.34')
  assert.equal(result.cash_shortfall.value, '199.34')
  assert.equal(result.projected_revenue, '5200.00')
  assert.equal(result.production_days, 15)
  assert.equal(result.feasibility_status, 'conditional')
  assert.equal(result.available_cash.value, '1490.00')
  assert.equal(calls.length, 5)
  assert.deepEqual(calls[3].body, { ...sampleCost, product_id: product.id })
  assert.equal(calls[3].options.method, 'PUT')
  assert.deepEqual(calls[4].body, { ...terms, product_id: product.id })
  const base = '/orders/' + result.order_id
  advisor.input({ page: 'accept', acknowledged: false })
  await advisor.accept()
  assert.equal(calls.length, 5)
  await Promise.all([approve(advisor), advisor.accept()])
  assert.equal(calls[5].path, base + '/accept')
  assert.ok(calls[5].body.acknowledge_conditions)
  assert.equal(calls.length, 6)
  assert.deepEqual(await business.summary(), before)
  advisor.openAdvance()
  advisor.input({ page: 'advanceReview', advance: { amount: '200' }, received: false })
  await advisor.advance()
  assert.equal(calls.length, 7)
  receipt(advisor, '200', '2025-01-01T12:30')
  await Promise.all([advisor.advance(), advisor.advance()])
  const after = await business.summary()
  assert.equal(after.available_cash.value, '1690.00')
  assert.equal(after.outstanding_receivables.value, '300.00')
  assert.equal(after.recorded_inventory.value, '12')
  assert.equal(calls[7].body.occurred_at, '2025-01-01T12:30:00+05:30')
  assert.equal(calls[7].body.amount, '200')
  assert.notEqual(calls[7].body.idempotency_key, calls[5].body.idempotency_key)
  assert.deepEqual(calls.slice(7).map(c => c.path), [base + '/advance', base + '/decision', '/summary'])
  assert.equal(calls.filter(c => c.path === '/orders/check').length, 1)
  for (const { options } of calls) {
    assert.equal(options.credentials, 'include')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.headers['X-Timezone'], 'Asia/Kolkata')
    if (options.method !== 'GET') assert.equal(options.headers['X-CSRF-Token'], 'test-token')
    assert.ok(!options.headers.Origin)
  }
})

test('extraction retries preserve the acknowledged ID without checking or accepting', async t => {
  const flags = { providerDown: true }
  const { advisor, calls } = await connected(t, flags)
  advisor.input({ text: '40 jars for ₹130 each' })
  await advisor.extract('en-IN')
  const id = advisor.snapshot().source.id
  flags.providerDown = false
  await advisor.extract('en-IN')
  assert.deepEqual(calls.slice(2).map(c => c.path), ['/utterances', ...Array(2).fill('/utterances/' + id + '/understand')])
  assert.deepEqual(calls[3].body, {})
  assert.equal(advisor.snapshot().order.deadline, '')
  assert.equal(advisor.snapshot().order.unit_selling_price, '130')
})

test('an uncertain initial check cannot be submitted twice', async t => {
  const { advisor, calls } = await connected(t, { lostCheck: true })
  await check(advisor)
  await advisor.check()
  assert.ok(advisor.snapshot().checkUnknown)
  assert.equal(calls.filter(c => c.path === '/orders/check').length, 1)
})

test('lost acceptance response is resolved by matching posted event without any replay', async t => {
  const { advisor, calls } = await connected(t, { lost: 'accept' })
  await check(advisor, { ...terms, quantity: '2' })
  await approve(advisor)
  assert.ok(advisor.snapshot().accepted)
  assert.equal(calls.at(-1).path, '/events')
  assert.equal(calls.filter(c => c.path.endsWith('/accept')).length, 1)
})

test('an uncertain acceptance requires status checks and deliberate retry with identical key', async t => {
  const flags = { notSent: true }
  const { advisor, calls } = await connected(t, flags)
  await cost(advisor)
  await check(advisor)
  await approve(advisor)
  assert.equal(advisor.snapshot().page, 'recovery')
  assert.ok(advisor.snapshot().recoveryReady)
  flags.notSent = false
  await advisor.retry()
  const requests = calls.filter(c => c.path.endsWith('/accept'))
  assert.deepEqual(requests[0].body, requests[1].body)
  assert.equal(advisor.snapshot().page, 'accepted')
})

test('advance totals alone cannot prove receipt, failed recovery blocks retries and a key retry posts once', async t => {
  const flags = {}
  const { advisor, calls, business } = await connected(t, flags)
  await cost(advisor)
  await check(advisor)
  await approve(advisor)
  receipt(advisor)
  flags.lost = 'advance'
  flags.decisionDown = true
  await advisor.advance()
  await advisor.retry()
  assert.equal(advisor.snapshot().page, 'recovery')
  assert.equal(calls.filter(c => c.path.endsWith('/advance')).length, 1)
  flags.decisionDown = false
  await advisor.recover()
  assert.equal(advisor.snapshot().page, 'recovery')
  flags.lost = null
  await advisor.retry()
  const advances = calls.filter(c => c.path.endsWith('/advance'))
  assert.deepEqual(advances[0].body, advances[1].body)
  assert.equal((await business.summary()).available_cash.value, '1690.00')
  assert.equal(advisor.snapshot().page, 'receipt')
})

test('confirmed receipt survives failed decision and summary reads without automatic reposting', async t => {
  const flags = {}
  const { advisor, calls, business } = await connected(t, flags)
  await cost(advisor)
  await check(advisor)
  await approve(advisor)
  receipt(advisor)
  flags.summaryDown = flags.decisionDown = true
  await advisor.advance()
  await assert.rejects(business.summary())
  assert.equal(advisor.snapshot().page, 'receipt')
  assert.ok(advisor.snapshot().refreshFailed)
  flags.summaryDown = flags.decisionDown = false
  await advisor.reassess()
  assert.equal((await business.summary()).available_cash.value, '1690.00')
  assert.equal(calls.filter(c => c.path.endsWith('/advance')).length, 1)
})

test('stale decision prevents further acceptance', async t => {
  const { advisor } = await connected(t, { conflict: 'stale_order' })
  await cost(advisor)
  await check(advisor)
  await approve(advisor)
  assert.ok(advisor.snapshot().stale)
  assert.ok(!advisor.snapshot().accepted)
})

test('an excess advance conflict cannot display a receipt or change cash', async t => {
  const flags = {}
  const { advisor } = await connected(t, flags)
  await cost(advisor)
  await check(advisor)
  await approve(advisor)
  flags.conflict = 'excess_advance'
  receipt(advisor, '6000')
  await advisor.advance()
  assert.equal(advisor.snapshot().page, 'result')
  assert.match(advisor.snapshot().error, /exceeds/)
  assert.equal(advisor.snapshot().result.available_cash.value, '1490.00')
  assert.equal(advisor.snapshot().receipt, undefined)
})

for (const issue of [401, 403]) test('session issue clears Decide context on ' + issue, async t => {
  const flags = {}
  const { advisor } = await connected(t, flags)
  t.after(watchSessionIssues(() => advisor.clear()))
  flags.issue = issue
  await check(advisor)
  assert.equal(advisor.snapshot().product, undefined)
  assert.equal(advisor.snapshot().page, 'welcome')
})

test('Decide preview is isolated from fetch and is absent from production', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error() })
  const advisor = await ready()
  await approve(advisor)
  receipt(advisor)
  await advisor.advance()
  assert.equal(fetch.mock.callCount(), 0)
  const result = await build({ logLevel: 'silent', build: { write: false } })
  const chunks = [result].flat().flatMap(item => item.output).filter(file => file.type === 'chunk')
  assert.ok(chunks.length)
  for (const chunk of chunks) assert.doesNotMatch(chunk.code, /DecidePreview|Try 40-jar example|Lakshmi Pickles|Try unknown cash/)
})
