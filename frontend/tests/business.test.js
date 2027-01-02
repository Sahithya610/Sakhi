import test from 'node:test'
import { setImmediate as settle } from 'node:timers/promises'
import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { createBusinessData, readRecords } from '../src/features/business/data.js'
import { describe, formatDecimal, dateLabel } from '../src/features/business/format.js'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'

const identity = { user_id: 'u' }
const business = { id: 'b', owner_id: 'u', name: 'Kitchen', opening_cash: null }
const product = { id: 'p', business_id: 'b', is_active: true, name: 'Pickle', unit: 'Jars' }
const summary = {
  product_id: 'p', available_cash: { state: 'unknown', value: null },
  outstanding_receivables: { state: 'confirmed', value: '0.00' },
  recorded_inventory: { state: 'estimated', value: '2.125' },
}
function mock(t, ...queue) {
  setApiSession('test')
  t.after(() => setApiSession(null))
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url: new URL(url), options })
    const result = await queue.shift()
    return result instanceof Response ? result : Response.json(result)
  })
  return calls
}

test('Indian grouping keeps exact fractional digits, negative totals and unknown values', () => {
  assert.equal(formatDecimal('123456789012345678.01', true), '₹1,23,45,67,89,01,23,45,678.01')
  assert.equal(formatDecimal('-1200.00', true), '−₹1,200.00')
  assert.equal(formatDecimal(null, true), 'Unknown')
  assert.equal(formatDecimal('0'), '0')
  assert.equal(formatDecimal('2.125'), '2.125')
  assert.match(dateLabel('2026-01-01T23:10:00Z', 'Asia/Kolkata'), /2 Jan/)
  assert.match(dateLabel('2026-01-01', 'America/New_York'), /1 Jan/)
})

test('diary effects separate cash, inventory, orders and corrections', () => {
  const effects = {
    cash_sale: ['+₹5.00 cash', '−2 Jars'], credit_sale: ['+₹5.00 Udhaar', '−2 Jars'],
    credit_repayment: ['+₹5.00 cash', '−₹5.00 Udhaar'], expense: ['−₹5.00 cash'],
    advance: ['+₹5.00 cash'], gift: ['−2 Jars'], damage: ['−2 Jars'],
    opening_stock: ['+2 Jars'], production: ['+2 Jars'], reversal: ['Earlier entry reversed'],
    order_acceptance: ['No cash movement'],
  }
  for (const [event_type, lines] of Object.entries(effects)) {
    const row = describe({ event_type, amount: '5.00', product_id: 'p', quantity: '2' },
      [{ product_id: 'p', name: 'Pickle', unit: 'Jars' }])
    assert.deepEqual(row.lines, lines)
    assert.equal(row.product, 'Pickle')
    assert.ok(row.title)
  }
})

test('Home, setup gate and dashboard share private reads, including in-flight reads', async t => {
  const calls = mock(t, business, [product], summary)
  assert.equal(createBusinessData(null), null)
  assert.equal(calls.length, 0)
  const data = createBusinessData(identity)
  const [setup, home, dashboard] = await Promise.all([data.setup(), data.summary(), data.summary()])
  assert.deepEqual(setup, { business, product })
  assert.equal(home, dashboard)
  assert.deepEqual(await data.summary(), summary)
  assert.deepEqual(calls.map(call => call.url.pathname), ['/api/v1/businesses/me', '/api/v1/products', '/api/v1/summary'])
  for (const { options } of calls) {
    assert.equal(options.method, 'GET')
    assert.equal(options.credentials, 'include')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.headers['X-Timezone'], 'Asia/Kolkata')
  }
})

test('late balances cannot replace refreshed data even if fetch ignores cancellation', async t => {
  const delayed = Promise.withResolvers()
  mock(t, business, [product], delayed.promise, summary)
  const data = createBusinessData(identity)
  await data.setup()
  const old = data.summary()
  await settle()
  data.invalidate()
  const fresh = await data.summary()
  delayed.resolve({ ...summary, recorded_inventory: { state: 'confirmed', value: '0' } })
  await assert.rejects(old, { name: 'AbortError' })
  assert.equal(await data.summary(), fresh)
})

test('session expiry triggers private cleanup and a new account cannot reuse the old business', async t => {
  const calls = mock(t, business, [product], Response.json({}, { status: 401 }), business)
  const data = createBusinessData(identity)
  let expired
  t.after(watchSessionIssues(status => { expired = status; data.clear() }))
  // The listener receives the 401 and immediately cancels all outstanding reads.
  await assert.rejects(data.summary(), { name: 'AbortError' })
  assert.equal(expired, 401)
  await assert.rejects(data.setup(), { status: 401 })
  setApiSession('next')
  await assert.rejects(createBusinessData({ user_id: 'another' }).setup(), /Unexpected business/)
  assert.equal(calls.length, 4)
})

test('logout rejects pending reads and clears resolved setup', async t => {
  const delayed = Promise.withResolvers()
  mock(t, business, [product], delayed.promise)
  const data = createBusinessData(identity)
  await data.setup()
  const pending = data.summary()
  await settle()
  setApiSession(null)
  data.clear()
  delayed.resolve(summary)
  await assert.rejects(pending)
  await assert.rejects(data.setup(), { status: 401 })
})

test('inclusive filters and non-overlapping newest-first windows preserve full period totals', async t => {
  const page = (offset, limit) => ({
    offset, limit, total_events: 3, business_id: 'b', products: [],
    confirmed_activity: { expenses: '-5.00' },
    events: Array.from({ length: limit }, (_, i) => ({ id: i + offset, business_id: 'b' })),
  })
  const calls = mock(t, page(0, 2), page(1, 2), page(0, 1))
  const signal = new AbortController().signal
  const filter = { start: '2026-01-01', end: '2026-01-31', size: 2 }
  const first = await readRecords('b', filter, signal)
  const next = await readRecords('b', { ...filter, before: first.offset, total: first.total_events }, signal)
  assert.deepEqual([...first.events, ...next.events].map(e => e.id), [2, 1, 0])
  assert.equal(next.confirmed_activity.expenses, '-5.00')
  for (const { url } of calls) {
    assert.equal(url.pathname, '/api/v1/records')
    assert.equal(url.searchParams.get('view'), 'diary')
    assert.equal(url.searchParams.get('start_date'), filter.start)
    assert.equal(url.searchParams.get('end_date'), filter.end)
  }
  assert.equal(calls[2].url.searchParams.get('limit'), '1')
})

test('public invitation, loading, retry, estimated stock, unknown cash and empty diary render distinctly', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { HomeOverview, Snapshot, Feedback } = await server.ssrLoadModule('/src/features/business/Snapshot.jsx')
  const { Entries } = await server.ssrLoadModule('/src/features/business/Diary.jsx')
  const render = (component, props) => renderToStaticMarkup(createElement(component, props))
  assert.match(render(HomeOverview, {}), /get started/)
  assert.match(render(Feedback, { request: { loading: true } }), /Loading/)
  assert.match(render(Feedback, { request: { failed: true } }), /Try again/)
  const cards = render(Snapshot, { product, request: { data: summary } })
  const deficit = render(Snapshot, { product, request: { data: {
    ...summary, available_cash: { state: 'confirmed', value: '-50000.00' },
  } } })
  assert.match(deficit, /−₹50,000.00/)
  assert.match(deficit, /Check your opening cash/)
  assert.doesNotMatch(deficit, /Money available for your business/)
  assert.doesNotMatch(cards, /Recorded spending exceeds/)
  for (const label of ['Unknown', 'Estimated', '₹0.00', '2.125', 'Jars', 'Pickle']) assert.ok(cards.includes(label))
  const report = { events: [], total_events: 0, offset: 0, generated_at: '2026-12-01T00:00:00Z', timezone: 'Asia/Kolkata' }
  const empty = render(Entries, { report })
  assert.match(empty, /Your diary is ready/)
  assert.match(empty, /confirm your opening quantity/)
  const filtered = render(Entries, { report: { ...report, end_date: '2026-12-01' } })
  assert.match(filtered, /No entries in this period/)
  assert.doesNotMatch(filtered, /confirm your opening quantity/)
})

test('diary rejects linked receipts outside the authenticated page', async t => {
  const page = { offset: 0, limit: 5, total_events: 1, business_id: 'b', products: [], confirmed_activity: {},
    events: [{ id: 'sale', event_type: 'credit_sale', business_id: 'b' }] }
  const receipt = { business_id: 'b', event_type: 'credit_repayment', related_event_id: 'sale' }
  mock(t, ...[{ business_id: 'other' }, { related_event_id: 'another-sale' }].map(change =>
    ({ ...page, immediate_receipts: [{ ...receipt, ...change }] })))
  for (let i = 0; i < 2; i++) {
    await assert.rejects(readRecords('b', { size: 5 }, new AbortController().signal), /Invalid records/)
  }
})

test('diary, export and conversational answers distinguish upfront receipts from later Udhaar', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { Entries } = await server.ssrLoadModule('/src/features/business/Diary.jsx')
  const { BusinessRecord } = await server.ssrLoadModule('/src/features/business/BusinessPrint.jsx')
  const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
  const { translate } = await server.ssrLoadModule('/src/i18n/translate.js')
  const { queryText } = await server.ssrLoadModule('/src/features/understand/queryAnswers.js')
  const report = {
    business_name: 'Kitchen', designation: 'Self-reported business records', offset: 0, total_events: 2,
    generated_at: '2026-12-23T12:00:00Z', timezone: 'Asia/Kolkata',
    products: [{ product_id: 'p', unit: 'kg', name: 'Mango Pickle', period_production: '0' }],
    events: [
      { id: 'later', event_type: 'credit_repayment', related_event_id: 'sale-id', amount: '400.00', occurred_at: '2026-12-23' },
      { id: 'sale-id', event_type: 'credit_sale', product_id: 'p', quantity: '5', amount: '2500.00',
        received: '1500.00', occurred_at: '2026-12-22' },
    ],
    immediate_receipts: [{ id: 'receipt-id', related_event_id: 'sale-id', amount: '1500.00', event_type: 'credit_repayment' }],
    confirmed_activity: { cash_sales: '0.00', credit_sales: '2500.00', repayments: '1900.00', orders_accepted: 0 },
    sale_receipts: { total_sales: '2500.00', received_at_sale: '1500.00', immediate_partial_payments: '1500.00',
      later_repayments: '400.00' },
    current: { outstanding_receivables: { state: 'confirmed', value: '600.00' } },
  }
  for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
    const render = component => renderToStaticMarkup(createElement(Language.Provider, { value: locale },
      createElement(component, { report, all: true })))
    const diary = render(Entries)
    const pdf = render(BusinessRecord)
    assert.equal(diary.match(/<li /g)?.length, 2)
    for (const value of ['Mango Pickle', '5 kg', '₹1,000.00', 'sale-id', 'receipt-id', '2026-12-22', '2026-12-23',
      translate(locale, 'Due at sale'), translate(locale, 'Udhaar repaid')]) assert.ok(diary.includes(value), value)
    for (const html of [diary, pdf]) {
      for (const key of ['Received at sale', 'Of which received on partial sales', 'Udhaar collected later']) {
        const label = translate(locale, key)
        if (locale !== 'en-IN') assert.notEqual(label, key)
        assert.ok(html.includes(label), label)
      }
      for (const amount of ['₹1,500.00', '₹400.00', '₹600.00', '₹2,500.00']) assert.ok(html.includes(amount))
      assert.doesNotMatch(html, /₹1,900\.00/)
    }
    assert.doesNotMatch(pdf, /sale-id|receipt-id/)
    const answers = ['received_at_sale_query', 'partial_receipts_query', 'repayments_query'].map((metric, index) =>
      ({ metric, period: 'all', state: 'confirmed', value: index === 2 ? '400.00' : '1500.00' }))
    const text = queryText({ answers, drafts: [] }, locale)
    assert.equal(text.match(/₹1500\.00/g)?.length, 2)
    assert.equal(text.match(/₹400\.00/g)?.length, 1)
    assert.equal(text.includes('earlier Udhaar'), locale === 'en-IN')
  }
})

test('PDF uses one A4 page and accurate byte offsets for binary image data', async () => {
  const { a4Pdf } = await import('../src/features/business/recordPdf.js')
  const image = new Blob([Uint8Array.of(255, 216, 0, 255, 217)])
  const pdf = a4Pdf(image, 2100, 3200)
  assert.equal(pdf.type, 'application/pdf')
  const data = new TextDecoder('latin1').decode(await pdf.arrayBuffer())
  assert.equal(data.match(/\/Type \/Page\b/g).length, 1)
  assert.ok(data.includes('/MediaBox [0 0 595.28 841.89]'))
  const start = Number(data.split('startxref\n')[1].split('\n')[0])
  const lines = data.slice(start).split('\n')
  assert.equal(lines[0], 'xref')
  for (let id = 1; id <= 5; id++) {
    const offset = Number(lines[id + 2].slice(0, 10))
    assert.ok(data.startsWith(`${id} 0 obj`, offset))
  }
})

test('PDF uses period totals and current readings, excluding private records in every language', async t => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true } })
  t.after(() => server.close())
  const { BusinessRecord, default: BusinessPrint } = await server.ssrLoadModule('/src/features/business/BusinessPrint.jsx')
  const { Language } = await server.ssrLoadModule('/src/i18n/language.js')
  const { translate } = await server.ssrLoadModule('/src/i18n/translate.js')
  const report = {
    business_id: 'PRIVATE', business_name: 'Lakshmi Pickles', designation: 'Self-reported business records',
    start_date: '2026-12-01', end_date: '2026-12-21', generated_at: '2026-12-22T00:00:00Z', timezone: 'Asia/Kolkata',
    confirmed_activity: { expenses: '9007199254740993.010', net_cash_movement: '-50000.00', orders_accepted: 2 },
    current: { available_cash: { value: '0.00' }, outstanding_receivables: { state: 'unknown', value: null } },
    products: [{ product_id: 'PRIVATE', name: 'Mango', unit: 'Jars', period_production: '3.125',
      current_recorded_inventory: { state: 'estimated', value: '1.500' } }],
    events: [{ id: 'PRIVATE' }], drafts: [{ id: 'PRIVATE' }],
  }
  for (const locale of ['en-IN', 'te-IN', 'hi-IN', 'kn-IN']) {
    const html = renderToStaticMarkup(createElement(Language.Provider, { value: locale }, createElement(BusinessRecord, { report })))
    for (const value of ['Lakshmi Pickles', 'Asia/Kolkata', '−₹50,000.00', '₹0.00', '₹9,00,71,99,25,47,40,993.010',
      '3.125 Jars', '1.500 Jars', '>2<']) assert.ok(html.includes(value), value)
    for (const key of ['Current balances', 'Unknown', 'Estimated', 'Confirmed activity', 'Net cash movement']) {
      const label = translate(locale, key)
      if (locale !== 'en-IN') assert.notEqual(label, key)
      assert.ok(html.includes(label), label)
    }
    assert.doesNotMatch(html, /PRIVATE|profit/i)
  }
  for (const props of [{ dirty: true }, { disabled: true }]) {
    assert.match(renderToStaticMarkup(createElement(BusinessPrint, { report, ...props })), /disabled/)
  }
})
