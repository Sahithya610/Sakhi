import test from 'node:test'
import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { setApiSession } from '../src/services/api.js'
import { createBusinessData } from '../src/features/business/data.js'
import { createStockEntry, readStock, validMovement } from '../src/features/stock/entry.js'
import { spokenCount } from '../src/features/understand/spokenAnswer.js'
import { jointSummary } from '../src/features/understand/readBack.js'
import { reviewPolicy } from '../src/features/understand/review.js'
import { describe } from '../src/features/business/format.js'
import { createCheck } from '../src/features/reconcile/flow.js'
import { createAdvisor } from '../src/features/decide/advisor.js'
import { orderDemo, sampleTerms } from '../src/previews/orderDemo.js'
import { createDemo } from '../src/previews/stockDemo.js'
import { translate } from '../src/i18n/translate.js'
import { navigation } from '../src/constants/navigation.js'

test('Stock is protected alongside the three other modules and preserves exact quantities', () => {
  assert.deepEqual(navigation.slice(1).map(item => item.name), ['Understand', 'Stock', 'Decide', 'My Business'])
  for (const kind of ['stock_received', 'production', 'gift', 'damage']) {
    for (const invalid of ['0', '0.000', '-1', '1.2345', '1e2', '']) assert.equal(validMovement(kind, invalid), false)
    assert.ok(validMovement(kind, '999999999999999.999'))
  }
  assert.equal(validMovement('stock_adjustment', '1'), false)
  assert.equal(describe({ event_type: 'stock_received', quantity: '1' }, []).title, 'Stock received')
})

test('review does not post, uncertain retries keep one key and successful entry invalidates balances', async () => {
  let invalidations = 0
  const calls = []
  const stock = createStockEntry({ invalidate: () => invalidations++ }, async (url, options) => {
    calls.push([url, options.body])
    if (calls.length === 1) throw new Error('lost response')
    return { id: 'receipt', product_id: 'p', event_type: 'stock_received' }
  })
  stock.edit('stock_received', '2.125')
  stock.review('p')
  await stock.confirm('other')
  assert.equal(calls.length, 0)
  await stock.confirm('p')
  assert.ok(stock.snapshot().uncertain)
  stock.edit('damage', '1')
  await Promise.all([stock.confirm('p'), stock.confirm('p')])
  assert.equal(calls.length, 2)
  assert.deepEqual(calls[1], calls[0])
  assert.equal(calls[0][0], '/stock/confirm')
  assert.equal(calls[0][1].quantity, '2.125')
  assert.equal(calls[0][1].confirmed, true)
  assert.equal(stock.snapshot().saved, 'receipt')
  assert.equal(invalidations, 2)
})

test('physical count reopens saved evidence and only explicit reconciliation changes the balance', async () => {
  const { business, api } = createDemo()
  const check = createCheck(business, { ...api, observe(body) {
    assert.equal(body.require_new_check, true)
    return api.observe(body)
  } })
  await check.start()
  check.input({ count: '15' })
  await check.observe(true)
  check.input({ text: 'I gifted 3 jars' })
  await check.extract('en-IN')
  await check.save()
  const { review, product, items } = check.snapshot()
  assert.equal(review.draft_ids.length, 1)
  const resumed = createCheck(business, { ...api, understandUtterance: () => items[0].batch })
  await resumed.resume(review, product)
  assert.equal(resumed.snapshot().items[0].draft.id, review.draft_ids[0])
  await resumed.save()
  await resumed.review()
  assert.equal(resumed.snapshot().step, 3)
  assert.equal((await business.summary()).recorded_inventory.value, '18')
  await resumed.confirm()
  assert.equal((await business.summary()).recorded_inventory.value, '15')
})

test('Decide rechecks the same order after stock changes and retires previous approval', async () => {
  const { business, api } = orderDemo()
  let revision = 0
  business.revision = () => revision
  const advisor = createAdvisor(business, api)
  await advisor.start()
  advisor.input({ page: 'orderReview', order: sampleTerms() })
  await advisor.check()
  const { result, revision: original } = advisor.snapshot()
  advisor.input({ page: 'accept', acknowledged: true })
  revision++
  await advisor.start()
  assert.equal(advisor.snapshot().result.order_id, result.order_id)
  assert.equal(advisor.snapshot().revision, original + 1)
  assert.equal(advisor.snapshot().acknowledged, false)
})

test('localized Stock cards, review, pending count and signed reversal render together', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { default: ReadyStock } = await server.ssrLoadModule('/src/features/onboarding/ReadyStock.jsx')
  const { default: Entry } = await server.ssrLoadModule('/src/features/stock/MovementForm.jsx')
  const { StockActions, StockOverview, Checks, History } = await server.ssrLoadModule('/src/pages/Stock.jsx')
  const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
  const { business, api } = createDemo()
  const check = createCheck(business, api)
  await check.start()
  check.input({ count: '15' })
  await check.observe(true)
  const { product, review } = check.snapshot()
  const stock = createStockEntry(business)
  stock.edit('damage', '1.125')
  stock.review(product.id)
  const report = { name: product.name, unit: product.unit, product_id: product.id, timezone: 'Asia/Kolkata',
    recorded: { value: '18' }, latest_count: review.observation, produced: '7', sold: '2',
    pending: [review], offset: 0, total: 1, history: [{ id: 'r', kind: 'stock_received', reverses_id: 'e',
      change: '-2', occurred_at: '2026-12-01' }] }
  const fresh = createCheck(business, api)
  const proposal = { productId: product.id, quantity: '23' }
  const renderCount = request => renderToStaticMarkup(createElement(Checks, { report: {
    ...report, pending: [], product_id: product.id, needs_order_check: true,
  }, check: fresh, locale: 'en-IN', countRequest: request }))
  assert.match(renderCount(proposal), /value="23"/)
  assert.doesNotMatch(renderCount({ ...proposal, productId: 'other' }), /value="23"/)
  assert.match(renderCount(proposal), /I counted after all/)
  assert.equal(fresh.snapshot().review, undefined)
  for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
    const optional = renderToStaticMarkup(createElement(Language.Provider, { value: locale },
      createElement(ReadyStock, { business, product })))
    for (const source of ['How many products do you currently have ready to sell?', 'Skip for now', 'Speak instead of typing']) {
      assert.ok(optional.includes(translate(locale, source)), source)
    }
    const html = renderToStaticMarkup(createElement(Language.Provider, { value: locale },
      ...[StockActions, Entry, StockOverview, Checks, History].map(component => createElement(component, { report, check, stock, locale }))))
    for (const label of ['Add stock', 'Made products', 'Record sale', 'Correct stock', 'Stock received', 'Damaged or spoiled', 'Produced today', 'Sold today', 'Latest physical count',
      'Pending stock check', 'Unresolved', 'Review corrections', 'Earlier entry reversed']) {
      assert.ok(html.includes(translate(locale, label)), label)
      if (locale !== 'en-IN') assert.notEqual(translate(locale, label), label)
    }
    assert.ok(html.includes('−2 jars') && html.includes('−1.125 jars'))
  }
})

test('authenticated dashboard and shared summary read fresh values after recording stock', async t => {
  setApiSession('synthetic')
  t.after(() => setApiSession(null))
  const { product } = await createDemo().business.setup()
  const business = createBusinessData({ user_id: 'owner' })
  let recorded = '0'
  let reads = 0
  let write
  t.mock.method(globalThis, 'fetch', async (url, request) => {
    const { pathname, search } = new URL(url)
    const summary = { product_id: product.id, recorded_inventory: { state: 'confirmed', value: recorded } }
    if (pathname.endsWith('/businesses/me')) return Response.json({ id: product.business_id, owner_id: 'owner', name: 'Demo', opening_cash: '0.00' })
    if (pathname.endsWith('/products')) return Response.json([product])
    if (pathname.endsWith('/summary')) { reads++; return Response.json(summary) }
    if (pathname.endsWith('/records/stock')) {
      assert.equal(search, '?offset=0&limit=10')
      assert.equal(request.headers['X-Timezone'], 'Asia/Kolkata')
      return Response.json({ product_id: product.id, recorded: summary.recorded_inventory, offset: 0, history: [], pending: [] })
    }
    if (pathname.endsWith('/stock/confirm')) {
      write = request
      recorded = JSON.parse(request.body).quantity
      return Response.json({ id: 'event', product_id: product.id, event_type: 'production' }, { status: 201 })
    }
    throw new Error('Unexpected request')
  })
  const stock = createStockEntry(business)
  const read = () => readStock(business, 0, new AbortController().signal)
  assert.equal((await read()).recorded.value, '0')
  assert.equal((await business.summary()).recorded_inventory.value, '0')
  stock.edit('production', '12.125')
  stock.review(product.id)
  assert.equal((await business.summary()).recorded_inventory.value, '0')
  assert.equal(reads, 1)
  assert.ok(await stock.confirm(product.id))
  assert.equal(write.headers['X-CSRF-Token'], 'synthetic')
  assert.equal(write.credentials, 'include')
  assert.equal((await business.summary()).recorded_inventory.value, '12.125')
  assert.equal((await read()).recorded.value, '12.125')
  assert.equal(reads, 2)
})

test('typed or spoken counts preserve the product and reject ambiguous answers', () => {
  const product = { name: 'Saree', unit: 'pieces' }
  for (const input of ['twenty sarees', 'ఇరవై చీరలు', 'ఇరవై sarees', 'बीस साड़ियाँ', 'बीस sarees',
    'ಇಪ್ಪತ್ತು ಸೀರೆಗಳು', 'ಇಪ್ಪತ್ತು sarees', '२०', '೨೦ pieces', '౨౦ sarees']) {
    assert.equal(spokenCount(input, product), '20')
  }
  for (const input of ['20 or 25', 'yes', '20 kg', '20 jars', '-20', '10 and 10']) {
    assert.equal(spokenCount(input, product), null)
  }
  assert.equal(spokenCount('0', product), '0')
  assert.equal(spokenCount('20 sarees', { name: 'Pattu Saree', unit: 'pieces' }), null)
  assert.equal(spokenCount('20 rice', { name: 'Rice', unit: 'kg' }), null)
})

test('a receipt needs product, quantity and date but never requires a cost', () => {
  const fields = { event_type: 'stock_received', quantity: '15', product_id: 's', occurred_at: '2025-01-01' }
  const draft = { status: 'pending', id: 'd', fields }
  const batch = { drafts: [draft], proposals: [], clarifications: [], original_sales: {} }
  const allow = product => reviewPolicy(batch, draft, null, [product]).confirm
  assert.equal(allow({ id: 's', is_active: true }), true)
  assert.equal(allow({ id: 's', is_active: false }), false)
  fields.quantity = '0'
  assert.equal(allow({ id: 's', is_active: true }), false)
})

test('combined spoken review uses only server quantities and the reviewed sale total', () => {
  for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
    const text = jointSummary(locale, { product: 'Saree', unit: 'pieces', counted: '20', increase: '18', remaining: '15' },
      { quantity: '5', amount: '2500.00' })
    for (const value of ['Saree', '20', '18', '15', '₹2500.00']) assert.ok(text.includes(value))
    assert.ok(!text.includes('{'))
  }
})

test('a versioned physical count and saved reason reach review without recording anything', async () => {
  const { business, api } = createDemo()
  let sent
  const check = createCheck(business, { ...api, observe(body) { sent = body; return api.observe(body) } })
  await check.start()
  check.input({ count: '16' })
  await check.observe(true, 4)
  assert.equal(sent.counted_after_version, 4)
  check.input({ text: 'I damaged 2 jars' })
  await check.extract('en-IN')
  await check.saveAndReview()
  assert.equal(check.snapshot().step, 3)
  assert.equal((await business.summary()).recorded_inventory.value, '18')
  await check.cancel()
  assert.equal((await business.summary()).recorded_inventory.value, '18')
})
