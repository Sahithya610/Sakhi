import test from 'node:test'
import assert from 'node:assert/strict'
import { build } from 'vite'
import { createCheck } from '../src/features/reconcile/flow.js'
import { countDay, guideField, starterKind } from '../src/features/reconcile/rules.js'
import { activityDates } from '../src/features/understand/clarifications.js'
import { validCount, direction, progress, canReview, effect, question, problem } from '../src/features/reconcile/rules.js'
import { createBusinessData } from '../src/features/business/data.js'
import { setApiSession, watchSessionIssues } from '../src/services/api.js'
import { createDemo, example } from '../src/previews/stockDemo.js'

async function begin(count = '12', demo = createDemo()) {
  const check = createCheck(demo.business, demo.api)
  await check.start()
  check.input({ count })
  await check.observe()
  return check
}

async function add(check, text = example) {
  check.input({ text })
  await check.extract('en-IN')
  await check.save()
}

function fail(code, status) {
  return Object.assign(new Error(), { code, status })
}

test('whole starters ask for quantity without submitting incomplete text in any supported language', async t => {
  const demo = createDemo()
  const create = t.mock.method(demo.api, 'createUtterance')
  const extract = t.mock.method(demo.api, 'understandUtterance')
  for (const [text, kind, count] of [
    ['  I   produced… ', 'production', '19'], ['मैंने बनाया।', 'production', '19'],
    ['నేను తయారు చేసినవి', 'production', '19'], ['ನಾನು ತಯಾರಿಸಿದ್ದು', 'production', '19'],
    ['I received stock', 'stock_received', '19'], ['मैंने बेचा', 'sale', '17'],
    ['I gave away', 'gift', '17'], ['I had damage to', 'damage', '17'],
  ]) {
    const check = await begin(count, demo)
    check.input({ text })
    await check.extract('en-IN')
    const { guide, review } = check.snapshot()
    assert.equal(guide.kind, kind)
    assert.equal(guideField(guide, review), 'quantity')
    check.answerGuide('quantity', '0')
    await check.extract('en-IN')
    assert.equal(guideField(check.snapshot().guide, review), 'quantity')
  }
  assert.equal(create.mock.callCount(), 0)
  assert.equal(extract.mock.callCount(), 0)
  assert.equal(starterKind('I produced 1 yesterday'), undefined)
})

test('guided movements retain the counted product and wait for explicit confirmation', async t => {
  for (const kind of ['production', 'stock_received', 'gift', 'damage', 'sale']) {
    const demo = createDemo()
    const confirm = t.mock.method(demo.api, 'confirm')
    const check = await begin(['production', 'stock_received'].includes(kind) ? '20' : '16', demo)
    check.guide(kind, kind)
    const answer = (key, value) => {
      const { guide, review } = check.snapshot()
      assert.equal(guideField(guide, review), key)
      return check.answerGuide(key, value, 'en-IN')
    }
    answer('quantity', '2')
    if (kind === 'sale') {
      answer('amount', '100')
      answer('event_type', 'partial')
      answer('received', '105')
      assert.ok(check.snapshot().error)
      answer('received', '40')
    }
    await answer('occurred_at', activityDates()[1])
    const { items, product } = check.snapshot()
    assert.equal(items.length, 1)
    assert.equal(items[0].draft.fields.product_id, product.id)
    assert.equal(items[0].draft.fields.event_type, kind === 'sale' ? 'credit_sale' : kind)
    await check.saveAndReview()
    assert.equal(check.snapshot().step, 3)
    assert.equal(confirm.mock.callCount(), 0)
    await Promise.all([check.confirm(), check.confirm()])
    assert.equal(confirm.mock.callCount(), 1)
  }
})

test('same-day answers require a supplied time and retry a lost draft response under one ID', async t => {
  const demo = createDemo()
  const submit = t.mock.method(demo.api, 'createUtterance')
  const persist = demo.api.guidedDraft
  const put = t.mock.method(demo.api, 'guidedDraft')
  put.mock.mockImplementationOnce(async (...args) => {
    await persist(...args)
    throw fail('network', 0)
  })
  const check = await begin('19', demo)
  const { review } = check.snapshot()
  const day = countDay(review)
  check.input({ review: { ...review, observation: { ...review.observation, observed_at: day + 'T12:00:00+05:30' } } })
  check.guide('production', 'I produced')
  check.answerGuide('quantity', '1')
  check.answerGuide('occurred_at', day)
  check.answerGuide('time', '13:00')
  assert.equal(submit.mock.callCount(), 0)
  assert.ok(check.snapshot().error)
  await check.answerGuide('time', '09:30', 'en-IN')
  assert.match(check.snapshot().error, /connection/)
  await Promise.all([check.extract('hi-IN'), check.extract('hi-IN')])
  assert.equal(submit.mock.callCount(), 1)
  assert.equal(put.mock.calls[0].arguments[1], put.mock.calls[1].arguments[1])
  assert.equal(check.snapshot().items.length, 1)
  assert.equal(check.snapshot().items[0].draft.fields.occurred_at, day + 'T09:30:00+05:30')
})

test('stale resume stops before draft hydration or explanation, then releases only on cancellation', async t => {
  const demo = createDemo()
  const previous = await begin('17', demo)
  await add(previous, 'I gifted 1 jar')
  const { review, product } = previous.snapshot()
  const get = t.mock.method(demo.api, 'getDraft')
  const read = t.mock.method(demo.api, 'read')
  read.mock.mockImplementationOnce(async () => ({ ...review, stale: true }))
  const check = createCheck(demo.business, demo.api)
  await check.resume(review, product)
  assert.ok(check.snapshot().stale)
  assert.equal(get.mock.callCount(), 0)
  check.guide('gift', 'I gave away')
  assert.equal(check.snapshot().guide, null)
  assert.equal((await demo.api.read()).confirmation_status, 'pending')
  await check.cancel()
  assert.equal(check.snapshot().step, 1)
  assert.equal((await demo.api.getDraft(review.draft_ids[0])).status, 'pending')
})

test('physical stock accepts exact zero and up to 15+3 decimal digits', () => {
  for (const value of ['0', '0.000', '0.001', '999999999999999.999']) assert.ok(validCount(value))
  for (const value of ['', null, '-1', '1.0001', '1e3', ' 1', '1000000000000000']) assert.ok(!validCount(value))
  assert.deepEqual(['-1', '0', '1'].map(direction), ['missing', 'matching', 'additional'])
})

test('additional fractional stock only accepts production and retains exact quantities', async () => {
  const check = await begin('18.125')
  await add(check, 'gave away 1 jar')
  const { items, review } = check.snapshot()
  assert.match(problem(items[0], review), /cannot explain/)
  await check.remove(items[0].draft.id)
  await add(check, 'I produced 0.125')
  assert.equal(check.snapshot().review.explained_discrepancy.value, '0.125')
  assert.ok(canReview(check.snapshot()))
})

test('a fractional shortage preserves the sign and the exact three-place remainder', async () => {
  const check = await begin('17.875')
  await add(check, 'I gave away 0.1')
  assert.equal(check.snapshot().review.unresolved_discrepancy.value, '-0.025')
  await add(check, 'I damaged 0.025')
  assert.ok(canReview(check.snapshot()))
})

test('same-day date-only activity needs an explicit instant before the count', async () => {
  const check = await begin('15')
  await add(check, 'I gifted 3 jars')
  const { review, items: [item] } = check.snapshot()
  const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' }).format(new Date(review.observation.observed_at))
  await check.edit(item.draft.id, { occurred_at: day })
  assert.match(problem(check.snapshot().items[0], review), /exact activity time/)
  assert.ok(!canReview(check.snapshot()))
  await check.edit(item.draft.id, { occurred_at: new Date(Date.parse(review.observation.observed_at) - 1000).toISOString() })
  assert.ok(canReview(check.snapshot()))
})

test('external edits before linking require fresh review and never replace unseen values', async t => {
  const demo = createDemo()
  const put = t.mock.method(demo.api, 'replace')
  const check = await begin('15', demo)
  check.input({ text: 'I gifted 3 jars' })
  await check.extract('en-IN')
  await demo.api.patchDraft(check.snapshot().items[0].draft.id, { quantity: '2' })
  await check.save()
  assert.equal(put.mock.callCount(), 0)
  assert.equal(check.snapshot().items[0].draft.fields.quantity, '2')
  assert.ok(check.snapshot().dirty)
})

test('last removal sends an empty replacement and leaves the draft pending', async t => {
  const demo = createDemo()
  const put = t.mock.method(demo.api, 'replace')
  const check = await begin('15', demo)
  await add(check, 'I gifted 3 jars')
  const id = check.snapshot().review.draft_ids[0]
  await check.remove(id)
  assert.deepEqual(put.mock.calls.at(-1).arguments[1], [])
  assert.equal((await demo.api.getDraft(id)).status, 'pending')
  assert.equal(progress(check.snapshot().review), 'unexplained')
})

test('zero stock and excessive or inconsistent explanations never appear complete', async () => {
  const check = await begin('0')
  assert.equal(progress(check.snapshot().review), 'unexplained')
  await add(check, 'I gave 19 jars')
  const { review, error } = check.snapshot()
  assert.match(error, /exceed/)
  assert.equal(progress({ ...review, unresolved_discrepancy: { value: '1' } }), 'inconsistent')
  assert.equal(progress({ ...review, discrepancy: { value: null } }), 'unknown')
  assert.ok(!canReview(check.snapshot()))
})

test('a matching count requires deliberate confirmation with no events', async () => {
  const check = await begin('18')
  await check.confirm()
  assert.equal(check.snapshot().step, 2)
  await check.review()
  await check.confirm()
  assert.equal(check.snapshot().step, 4)
  assert.deepEqual(check.snapshot().review.event_ids, [])
})

test('a payment clarification and an amount answer preserve the original utterance and provenance', async () => {
  const check = await begin('16')
  await add(check, 'I sold 2 jars')
  const original = check.snapshot().items[0]
  assert.equal(question(original).field, 'amount')
  await check.edit(original.draft.id, { amount: '300.01' })
  assert.equal(question(check.snapshot().items[0]).field, 'event_type')
  await check.edit(original.draft.id, { event_type: 'credit_sale' })
  await check.save()
  const item = check.snapshot().items[0]
  assert.equal(item.source.id, original.draft.utterance_id)
  assert.deepEqual(item.original.provenance, original.draft.provenance)
  assert.equal(effect([item], 'credit_sale'), '+₹300.01')
  assert.ok(canReview(check.snapshot()))
})

test('partial, conflicting and wrong-product explanations cannot be approved', async () => {
  const check = await begin('16')
  await add(check, 'I sold 2 jars for 300 partially paid')
  assert.ok(!canReview(check.snapshot()))
  const { items: [item], review } = check.snapshot()
  assert.match(problem(item, review), /actually receive/)
  await check.edit(item.draft.id, { received: '125.50' })
  await check.save()
  assert.ok(canReview(check.snapshot()))
  assert.equal(effect(check.snapshot().items, 'cash_sale'), '+₹125.50')
  assert.equal(effect(check.snapshot().items, 'credit_sale'), '+₹174.50')
  const changed = { ...item, partial: false, batch: { ...item.batch, original_sales: {}, clarifications: [] } }
  changed.draft = { ...item.draft, contradictions: ['Mismatch'], fields: { ...item.draft.fields, product_id: 'wrong' } }
  assert.match(problem(changed, review), /does not match/)
  changed.draft.fields.product_id = review.observation.product_id
  assert.ok(problem(changed, review))
})

test('editing a failed explanation keeps other drafts and reuses an unchanged receipt', async t => {
  const demo = createDemo()
  const check = await begin('12', demo)
  await add(check, 'I gifted 1 jar')
  const previous = check.snapshot().items.map(item => item.draft.id)
  assert.ok(previous.length)
  const submit = t.mock.method(demo.api, 'createUtterance')
  const extract = t.mock.method(demo.api, 'understandUtterance')
  extract.mock.mockImplementationOnce(async () => { throw fail('unavailable', 503) })
  check.input({ text: 'I gifted 2 jars' })
  await check.extract('en-IN')
  check.editFailedMessage()
  assert.equal(check.snapshot().text, 'I gifted 2 jars')
  assert.equal(check.snapshot().source, null)
  await check.extract('hi-IN')
  assert.equal(submit.mock.callCount(), 1)
  assert.equal(extract.mock.calls[0].arguments[0], extract.mock.calls[1].arguments[0])
  assert.deepEqual(check.snapshot().items.slice(0, previous.length).map(item => item.draft.id), previous)
  assert.equal(check.snapshot().review.confirmation_status, 'pending')
})

test('503 retries the acknowledged extraction and never repeats utterance creation', async t => {
  const demo = createDemo()
  const submit = t.mock.method(demo.api, 'createUtterance')
  const extract = t.mock.method(demo.api, 'understandUtterance')
  extract.mock.mockImplementationOnce(async () => { throw fail('unavailable', 503) })
  const check = await begin('12', demo)
  await add(check)
  const id = check.snapshot().source.id
  assert.match(check.snapshot().error, /service is unavailable/)
  assert.equal(check.snapshot().guide, null)
  await check.extract('en-IN')
  assert.equal(submit.mock.callCount(), 1)
  assert.deepEqual(extract.mock.calls.map(c => c.arguments[0]), [id, id])
  assert.equal(check.snapshot().items.length, 3)
})

test('editing a reserved draft refreshes the full set and removal releases only that reservation', async t => {
  const demo = createDemo()
  const put = t.mock.method(demo.api, 'replace')
  const check = await begin('12', demo)
  await add(check, 'I gifted 3')
  assert.equal(progress(check.snapshot().review), 'partial')
  await add(check, 'I sold 2 on credit for 300 and damaged 1')
  const ids = check.snapshot().review.draft_ids
  assert.equal(ids.length, 3)
  await check.edit(ids[0], { quantity: '2' })
  assert.deepEqual(put.mock.calls.at(-1).arguments[1], ids)
  assert.equal(check.snapshot().review.unresolved_discrepancy.value, '-1')
  await check.remove(ids[0])
  assert.deepEqual(check.snapshot().review.draft_ids, ids.slice(1))
  assert.equal((await demo.api.getDraft(ids[0])).status, 'pending')
  await check.cancel()
  assert.equal(check.snapshot().review, null)
  assert.equal((await demo.api.read()).confirmation_status, 'cancelled')
})

test('409 reservation failure refreshes the selection and keeps pending work', async t => {
  const demo = createDemo()
  t.mock.method(demo.api, 'replace', async () => { throw fail('reserved_draft', 409) })
  const check = await begin('12', demo)
  await add(check)
  assert.match(check.snapshot().error, /reserved/)
  assert.deepEqual(check.snapshot().review.draft_ids, [])
  assert.equal(check.snapshot().items.length, 3)
})

test('changed draft during review blocks confirmation and requires explicit snapshot refresh', async t => {
  const demo = createDemo()
  const confirm = t.mock.method(demo.api, 'confirm')
  const check = await begin('12', demo)
  await add(check)
  await check.review()
  await demo.api.patchDraft(check.snapshot().items[1].draft.id, { amount: '450.00' })
  await check.confirm()
  assert.equal(confirm.mock.callCount(), 0)
  assert.equal(check.snapshot().step, 2)
  assert.ok(check.snapshot().dirty)
})

test('stale stock forces a new count', async t => {
  const demo = createDemo()
  t.mock.method(demo.api, 'confirm', async () => { throw fail('stale_reconciliation', 409) })
  const check = await begin('18', demo)
  await check.review()
  await check.confirm()
  assert.ok(check.snapshot().stale)
  assert.ok(!canReview(check.snapshot()))
})

test('uncertain count and pending confirmation keep their distinct keys only on deliberate retry', async t => {
  const demo = createDemo()
  const observe = t.mock.method(demo.api, 'observe')
  const confirm = t.mock.method(demo.api, 'confirm')
  for (const fn of [observe, confirm]) fn.mock.mockImplementationOnce(async () => { throw new Error() })
  const check = await begin('18', demo)
  assert.equal(observe.mock.callCount(), 1)
  await check.observe()
  assert.deepEqual(observe.mock.calls[0].arguments[0], observe.mock.calls[1].arguments[0])
  await check.review()
  await check.confirm()
  assert.equal(confirm.mock.callCount(), 1)
  await check.review()
  await check.confirm()
  assert.deepEqual(confirm.mock.calls[0].arguments[1], confirm.mock.calls[1].arguments[1])
  assert.notEqual(confirm.mock.calls[0].arguments[1].idempotency_key, observe.mock.calls[0].arguments[0].idempotency_key)
})

test('late count response after session cleanup cannot repopulate a new session', async () => {
  const demo = createDemo()
  const pending = Promise.withResolvers()
  const check = createCheck(demo.business, { ...demo.api, observe: () => pending.promise })
  await check.start()
  check.input({ count: '12' })
  const work = check.observe()
  check.clear()
  pending.resolve({ id: 'old' })
  await work
  assert.equal(check.snapshot().review, undefined)
  assert.equal(check.snapshot().count, '')
})

// Drive the production Fetch client with the same deterministic scenario.
async function http(t, options = {}) {
  const { api, business } = createDemo()
  const { product } = await business.setup()
  const calls = []
  setApiSession('test')
  t.after(() => setApiSession(null))
  t.mock.method(globalThis, 'fetch', async (url, request) => {
    const path = new URL(url).pathname.replace('/api/v1', '')
    const [, resource, id, operation] = path.split('/')
    const body = request.body && JSON.parse(request.body)
    calls.push({ method: request.method, path, body, request })
    if (options.expired) return Response.json({}, { status: 401 })
    if (resource === 'businesses') return Response.json({ id: product.business_id, owner_id: 'owner', name: 'Demo', opening_cash: '0.00' })
    if (resource === 'products') return Response.json([product])
    if (resource === 'summary') {
      if (options.offline) throw new Error()
      return Response.json(await business.summary())
    }
    if (resource === 'utterances') return id ? Response.json(await api.understandUtterance(id))
      : Response.json(await api.createUtterance(body.original_text, body.language), { status: 201 })
    if (resource === 'drafts' && !operation) return Response.json(body ? await api.patchDraft(id, body) : await api.getDraft(id))
    if (resource !== 'reconciliations') throw new Error('Unexpected route')
    if (!id) return Response.json(await api.observe(body), { status: 201 })
    if (operation === 'explanations') return Response.json(await api.replace(id, body.draft_ids))
    if (operation === 'confirm') {
      const result = await api.confirm(id, body)
      if (options.lost) throw new Error()
      return Response.json(result)
    }
    if (operation === 'cancel') return Response.json(await api.cancel(id))
    return Response.json(await api.read(id))
  })
  const shared = createBusinessData({ user_id: 'owner' })
  const check = createCheck(shared)
  await check.start()
  return { check, shared, calls }
}

test('canonical HTTP workflow confirms exactly once and recovers lost success separately from summary failure', async t => {
  const options = { lost: true }
  const { check, shared, calls } = await http(t, options)
  const before = await shared.summary()
  check.input({ count: '12' })
  await Promise.all([check.observe(), check.observe()])
  await add(check)
  const { review, items } = check.snapshot()
  assert.equal(review.discrepancy.value, '-6')
  assert.equal(progress(review), 'complete')
  assert.equal(effect(items, 'cash_sale'), 'Unchanged')
  assert.equal(effect(items, 'credit_sale'), '+₹300.00')
  assert.equal(calls.filter(c => c.path === '/reconciliations').length, 1)
  const base = '/reconciliations/' + review.id
  const put = calls.find(c => c.method === 'PUT')
  assert.equal(put.path, base + '/explanations')
  assert.deepEqual(put.body, { draft_ids: review.draft_ids })
  assert.deepEqual(calls.find(c => c.path.endsWith('/understand')).body, {})
  await check.review()
  assert.equal(calls.filter(c => c.path.endsWith('/confirm')).length, 0)
  await Promise.all([check.confirm(), check.confirm()])
  assert.equal(check.snapshot().step, 4)
  assert.equal(check.snapshot().review.event_ids.length, 3)
  options.offline = true
  await assert.rejects(shared.summary())
  assert.equal(check.snapshot().step, 4)
  options.offline = false
  const after = await shared.summary()
  assert.equal(after.recorded_inventory.value, '12')
  assert.equal(after.outstanding_receivables.value, '300.00')
  assert.deepEqual(before.available_cash, after.available_cash)
  assert.deepEqual(calls.filter(c => c.path.endsWith('/confirm')).map(c => c.path), [base + '/confirm'])
  for (const { request } of calls) {
    assert.equal(request.credentials, 'include')
    assert.equal(request.headers['X-Timezone'], 'Asia/Kolkata')
    if (request.method !== 'GET') assert.equal(request.headers['X-CSRF-Token'], 'test')
  }
})

test('cancellation uses an empty POST body and session expiry uses central authentication', async t => {
  const options = {}
  const { check, calls } = await http(t, options)
  check.input({ count: '0' })
  await check.observe()
  await check.cancel()
  const cancel = calls.find(c => c.path.endsWith('/cancel'))
  assert.equal(cancel.method, 'POST')
  assert.equal(cancel.body, undefined)
  t.after(watchSessionIssues(() => check.clear()))
  options.expired = true
  check.input({ count: '12' })
  await check.observe()
  assert.equal(check.snapshot().product, undefined)
})

test('isolated demo never uses fetch and production excludes preview code', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error() })
  const check = await begin()
  await add(check)
  await check.review()
  await check.confirm()
  assert.equal(fetch.mock.callCount(), 0)
  const result = await build({ logLevel: 'silent', build: { write: false } })
  const chunks = [result].flat().flatMap(bundle => bundle.output).filter(file => file.type === 'chunk')
  assert.ok(chunks.length)
  for (const chunk of chunks) assert.doesNotMatch(chunk.code, /Reset preview|Lakshmi Pickles|ReconcilePreview|Demo activities are from yesterday/)
})
