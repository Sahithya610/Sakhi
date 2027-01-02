import test from 'node:test'
import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { createAdvisor } from '../src/features/decide/advisor.js'
import { guidance } from '../src/features/decide/guidance.js'
import { profileQuestions } from '../src/features/decide/rules.js'
import { createCheck } from '../src/features/reconcile/flow.js'
import { createBusinessData } from '../src/features/business/data.js'
import { activityDates } from '../src/features/understand/clarifications.js'
import { spokenValue } from '../src/features/understand/spokenAnswer.js'
import { translate } from '../src/i18n/translate.js'
import { setApiSession } from '../src/services/api.js'
import { orderDemo, sampleCost, sampleTerms } from '../src/previews/orderDemo.js'
import { createDemo } from '../src/previews/stockDemo.js'

const english = translate.bind(null, 'en-IN')

async function assess({ business, api }, quantity = '40') {
  const advisor = createAdvisor(business, api)
  await advisor.start()
  advisor.input({ page: 'orderReview', order: { ...sampleTerms(), quantity } })
  await advisor.check()
  assert.ok(advisor.snapshot().result)
  return advisor
}

test('Understand planning opens only missing cost questions and cannot save or accept implicitly', async t => {
  const demo = orderDemo()
  const save = t.mock.method(demo.api, 'profile')
  const check = t.mock.method(demo.api, 'check')
  const accept = t.mock.method(demo.api, 'accept')
  const advisor = createAdvisor(demo.business, demo.api)
  await advisor.start()
  const product_id = advisor.snapshot().product.id
  const plan = { metric: 'guide_plan_query', product_id, profile: { ...sampleCost, product_id } }
  advisor.openCosts(false, plan)
  assert.deepEqual(advisor.snapshot().questions, ['daily_capacity'])
  assert.equal(advisor.snapshot().cost.batch_material_cost, sampleCost.batch_material_cost)
  await advisor.saveProfile()
  assert.equal(save.mock.callCount(), 0)
  advisor.input({ page: 'costReview', cost: { ...advisor.snapshot().cost, daily_capacity: '15' } })
  await advisor.saveProfile()
  assert.equal(save.mock.callCount(), 1)
  assert.equal(check.mock.callCount(), 0)
  assert.equal(accept.mock.callCount(), 0)
})

test('inline count resumes an unexplained difference and reassesses only the original order', async t => {
  const { business, api } = createDemo()
  const orders = orderDemo().api
  const checkOrder = t.mock.method(orders, 'check')
  const accept = t.mock.method(orders, 'accept')
  const observe = t.mock.method(api, 'observe')
  const confirm = t.mock.method(api, 'confirm')
  const check = createCheck(business, api)
  await check.start()
  check.input({ count: '12' })
  await check.observe(true)
  const { review, product } = check.snapshot()
  const decision = orders.decision
  const reads = t.mock.method(orders, 'decision', async id => {
    const result = await decision(id)
    result.inputs.unresolved_stock = (await api.read()).confirmation_status === 'pending'
    result.inputs.inventory = (await business.summary()).recorded_inventory.value
    return result
  })
  const advisor = await assess({ business, api: orders }, '12')
  const original = advisor.snapshot().result
  advisor.openStock()
  const resumed = createCheck(business, api)
  await resumed.resume(review, product)
  await resumed.confirm()
  await advisor.finishStock(false)
  const advice = guidance(advisor.snapshot(), english)
  assert.equal(advice.action, 'stock')
  assert.ok(advice.provisional)
  assert.doesNotMatch(advice.why.join(' '), /No extra money|enough stock/)
  assert.deepEqual(advice.options, [])
  assert.equal((await business.summary()).recorded_inventory.value, '18')
  assert.equal(confirm.mock.callCount(), 0)
  advisor.openStock()
  resumed.guide('damage', 'I damaged')
  resumed.answerGuide('quantity', '6')
  await resumed.answerGuide('occurred_at', activityDates()[1], 'en-IN')
  await resumed.saveAndReview()
  assert.equal((await business.summary()).recorded_inventory.value, '18')
  await resumed.confirm()
  await Promise.all([advisor.finishStock(true), advisor.finishStock(true)])
  const latest = advisor.snapshot().result
  assert.equal(latest.inputs.inventory, '12')
  assert.deepEqual(latest.inputs.terms, original.inputs.terms)
  assert.deepEqual(reads.mock.calls.map(c => c.arguments[0]), [original.order_id, original.order_id])
  assert.equal(checkOrder.mock.callCount(), 1)
  assert.equal(observe.mock.callCount(), 1)
  assert.equal(confirm.mock.callCount(), 1)
  assert.equal(accept.mock.callCount(), 0)
})

test('stale review cancellation requires a fresh count and never silently clears uncertainty', async t => {
  const { business, api } = createDemo()
  const advisor = await assess(orderDemo(), '12')
  const order = advisor.snapshot().result.order_id
  const check = createCheck(business, api)
  await check.start()
  check.input({ count: '12' })
  await check.observe(true)
  const old = check.snapshot().review
  const read = t.mock.method(api, 'read')
  read.mock.mockImplementationOnce(async () => ({ ...old, stale: true }))
  const cancel = t.mock.method(api, 'cancel')
  advisor.openStock()
  await check.refresh()
  assert.ok(check.snapshot().stale)
  assert.equal(cancel.mock.callCount(), 0)
  await check.cancel()
  advisor.restartStock()
  await advisor.finishStock(false)
  assert.equal(guidance(advisor.snapshot(), english).action, 'stock')
  advisor.openStock()
  check.input({ count: '18' })
  await check.observe(true)
  assert.notEqual(check.snapshot().review.id, old.id)
  await check.review()
  await check.confirm()
  await advisor.finishStock(true)
  assert.equal(advisor.snapshot().needsRecount, false)
  assert.equal(advisor.snapshot().result.order_id, order)
  assert.equal((await business.summary()).recorded_inventory.value, '18')
})

test('cost questions follow missing inputs, preserve zero and retire the original approval', async t => {
  const demo = orderDemo({ unknown: true })
  const save = t.mock.method(demo.api, 'profile')
  const accept = t.mock.method(demo.api, 'accept')
  const advisor = await assess(demo)
  const original = advisor.snapshot().result
  advisor.input({ acknowledged: true })
  advisor.openCosts(true)
  assert.deepEqual(advisor.snapshot().questions, ['batch_quantity', 'batch_material_cost', 'daily_capacity'])
  assert.equal(advisor.snapshot().acknowledged, false)
  await advisor.saveProfile()
  assert.equal(save.mock.callCount(), 0)
  advisor.input({ page: 'costReview', cost: { ...sampleCost, batch_material_cost: '0' } })
  await advisor.saveProfile()
  const updated = advisor.snapshot()
  assert.equal(updated.result.order_id, original.order_id)
  assert.equal(updated.result.estimated_material_cost.value, '0.00')
  assert.deepEqual(profileQuestions(updated.result), ['daily_capacity'])
  assert.ok(updated.stale)
  advisor.input({ page: 'accept', acknowledged: true })
  await advisor.accept()
  assert.equal(accept.mock.callCount(), 0)
  assert.equal(save.mock.callCount(), 1)
  const sufficient = await assess(orderDemo({ unknown: true }), '12')
  assert.deepEqual(profileQuestions(sufficient.snapshot().result), [])
  assert.equal(guidance(sufficient.snapshot(), english).action, 'accept')
})

test('opening cash is read before writing and a lost response is recovered by reads only', async t => {
  setApiSession('test')
  t.after(() => setApiSession(null))
  const business = createBusinessData({ user_id: 'owner' })
  const demo = orderDemo({ unknown: true })
  const { product } = await demo.business.setup()
  let amount = null
  let writes = 0
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const path = new URL(url).pathname
    if (path.endsWith('/products')) return Response.json([product])
    if (path.endsWith('/opening-cash')) {
      assert.equal(options.method, 'PUT')
      assert.equal(options.headers['X-CSRF-Token'], 'test')
      amount = JSON.parse(options.body).opening_cash
      writes++
      throw new Error('Response lost after save')
    }
    assert.ok(path.endsWith('/businesses/me'))
    return Response.json({ id: product.business_id, owner_id: 'owner', name: 'Shop', opening_cash: amount })
  })
  const decision = demo.api.decision
  demo.api.decision = async id => {
    const result = await decision(id)
    result.inputs.cash = amount
    result.available_cash = { state: 'confirmed', value: amount }
    result.reason_codes = result.reason_codes.filter(code => code !== 'unknown_cash')
    return result
  }
  await demo.api.profile({ ...sampleCost, product_id: product.id, daily_capacity: '100' })
  const advisor = await assess({ business, api: demo.api })
  const original = advisor.snapshot().result
  assert.equal(guidance(advisor.snapshot(), english).action, 'cash')
  advisor.openCash()
  advisor.input({ cash: '0' })
  await advisor.saveCash()
  assert.equal(writes, 0)
  advisor.input({ page: 'cashReview' })
  await advisor.saveCash()
  assert.equal(advisor.snapshot().page, 'cashCheck')
  await advisor.saveCash()
  await advisor.checkCash()
  assert.equal(writes, 1)
  assert.equal(advisor.snapshot().result.available_cash.value, '0.00')
  assert.equal(advisor.snapshot().result.order_id, original.order_id)
  assert.equal((await business.setup()).business.opening_cash, '0.00')
  assert.notEqual(guidance(advisor.snapshot(), english).action, 'cash')
})

test('an advance suggestion cannot post money and an approved receipt refreshes the accepted order once', async t => {
  const demo = orderDemo()
  const { product } = await demo.business.setup()
  await demo.api.profile({ ...sampleCost, product_id: product.id, batch_material_cost: '1810.00' })
  const advance = t.mock.method(demo.api, 'advance')
  const advisor = await assess(demo)
  const order = advisor.snapshot().result
  assert.ok(Number(order.suggested_advance) > 0)
  advisor.openAdvance()
  assert.equal(advisor.snapshot().page, 'result')
  assert.equal(advance.mock.callCount(), 0)
  advisor.input({ page: 'accept', acknowledged: true })
  await advisor.accept()
  assert.equal(advisor.snapshot().accepted, true)
  const read = t.mock.method(demo.api, 'decision')
  advisor.openAdvance()
  advisor.input({ page: 'advanceReview', advance: { amount: '200.00', when: '' }, received: false })
  await advisor.advance()
  assert.equal(advance.mock.callCount(), 0)
  advisor.input({ received: true })
  await Promise.all([advisor.advance(), advisor.advance()])
  assert.equal(advance.mock.callCount(), 1)
  assert.deepEqual(read.mock.calls.map(call => call.arguments[0]), [order.order_id])
  assert.equal(advisor.snapshot().result.inputs.advances_received, '200.00')
  assert.equal(advisor.snapshot().result.available_cash.value, '1690.00')
})

test('failed reassessment after a saved profile retries only the read', async t => {
  const demo = orderDemo()
  const profile = t.mock.method(demo.api, 'profile')
  const decision = t.mock.method(demo.api, 'decision')
  decision.mock.mockImplementationOnce(async () => { throw new Error('offline') })
  const advisor = await assess(demo)
  advisor.openCosts(true)
  advisor.input({ page: 'costReview', cost: sampleCost })
  await advisor.saveProfile()
  assert.equal(guidance(advisor.snapshot(), english).action, 'refresh')
  await advisor.reassess()
  assert.equal(profile.mock.callCount(), 1)
  assert.equal(decision.mock.callCount(), 2)
  assert.equal(advisor.snapshot().refreshFailed, false)
})

test('a ledger change during creation refreshes the returned ID without a second order', async t => {
  const demo = orderDemo()
  let revision = 0
  demo.business.revision = () => revision
  const create = demo.api.check
  const check = t.mock.method(demo.api, 'check', async terms => {
    const result = await create(terms)
    revision++
    return result
  })
  const read = t.mock.method(demo.api, 'decision')
  const advisor = await assess(demo)
  assert.equal(check.mock.callCount(), 1)
  assert.deepEqual(read.mock.calls.map(call => call.arguments[0]), [advisor.snapshot().original.order_id])
  assert.equal(advisor.snapshot().acknowledged, false)
  assert.equal(advisor.snapshot().refreshFailed, false)
})

test('a newer ledger revision or logout prevents a delayed reassessment from replacing the decision', async t => {
  const demo = orderDemo()
  let revision = 0
  demo.business.revision = () => revision
  const advisor = await assess(demo)
  const original = advisor.snapshot().result
  const decision = t.mock.method(demo.api, 'decision')
  for (const logout of [false, true]) {
    const pending = Promise.withResolvers()
    decision.mock.mockImplementationOnce(() => pending.promise)
    const run = advisor.reassess()
    if (logout) advisor.clear()
    else revision++
    pending.resolve({ ...original, feasibility_status: 'feasible' })
    await run
    assert.equal(advisor.snapshot().result, logout ? undefined : original)
    if (!logout) assert.ok(advisor.snapshot().refreshFailed)
  }
})

test('localized provisional guidance, single-field rendering and speech never approve an order', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
  const { default: Forms } = await server.ssrLoadModule('/src/features/decide/Forms.jsx')
  const advisor = await assess(orderDemo())
  advisor.openCosts(true)
  const state = advisor.snapshot()
  const result = { ...state.result, inputs: { ...state.result.inputs, unresolved_stock: true } }
  for (const [locale, answer] of [['en-IN', '5 jars'], ['te-IN', '5 జార్లు'], ['hi-IN', '5 जार'], ['kn-IN', '5 ಜಾರ್']]) {
    const advice = guidance({ ...state, result }, translate.bind(null, locale))
    assert.equal(advice.action, 'stock')
    if (locale !== 'en-IN') assert.notEqual(advice.title, 'Check the stock count first.')
    const html = renderToStaticMarkup(createElement(Language.Provider, { value: locale },
      createElement(Forms, { state, advisor, demo: true })))
    assert.ok(html.includes(translate(locale, 'How many {unit} in one batch?', { unit: 'jars' })))
    assert.equal(html.match(/<input/g)?.length, 1)
    const question = { field: 'quantity', draft: { fields: { product_id: state.product.id } } }
    assert.equal(spokenValue(question, answer, [state.product]), '5')
    assert.equal(spokenValue({ field: 'amount' }, 'confirm'), null)
  }
  assert.equal(advisor.snapshot().accepted, false)
})
