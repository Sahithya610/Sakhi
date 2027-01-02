import { activityDates, validAnswer } from '../features/understand/clarifications.js'
import { settlement } from '../features/understand/payments.js'

export const example = 'I gave 3 jars as gifts, sold 2 on credit for ₹300, and 1 jar was damaged.'
const uuid = n => '00000000-0000-4000-8000-' + String(n).padStart(12, '0')
const business_id = uuid(1)
const product = { id: uuid(2), business_id, is_active: true, name: 'Mango pickle', unit: 'jars' }
const reading = (value, state = 'confirmed') => ({ state, value })
const now = () => new Date().toISOString()
function milli(text) {
  const [whole, fraction = ''] = text.replace(/^-/, '').split('.')
  return (BigInt(whole) * 1000n + BigInt(fraction.padEnd(3, '0'))) * (text.startsWith('-') ? -1n : 1n)
}
function quantity(n) {
  const abs = n < 0 ? -n : n
  return (n < 0 ? '-' : '') + abs / 1000n + ('.' + String(abs % 1000n).padStart(3, '0')).replace(/\.?0+$/, '')
}
function reject(code, status = 422) {
  throw Object.assign(new Error(code), { code, status })
}

// A small set of deterministic examples for visual testing only.
function parse(text) {
  const clauses = text.split(/,|\band\b/i)
  return clauses.flatMap(clause => {
    const sale = /sold/i.test(clause)
    const type = /gift|gave/i.test(clause) ? 'gift' : /damage/i.test(clause) ? 'damage'
      : /produced|made/i.test(clause) ? 'production' : sale && /credit|udhaar/i.test(clause) ? 'credit_sale'
        : sale && /cash|paid in full/i.test(clause) ? 'cash_sale' : null
    if (!sale && !type) return []
    const count = clause.split(/for|₹/i)[0].match(/\d+(?:\.\d+)?/)?.[0]
    const amount = sale && clause.match(/(?:for\s*₹?|₹)\s*(\d+(?:\.\d{1,2})?)/i)?.[1]
    return [{ sale, partial: sale && /partial/i.test(clause), fields: {
      event_type: type, product_id: product.id, occurred_at: activityDates()[1],
      quantity: validAnswer('quantity', count) ? count : null,
      amount: amount ? amount.split('.')[0] + '.' + (amount.split('.')[1] || '').padEnd(2, '0') : null,
      related_event_id: null, reverses_id: null, order_id: null,
    } }]
  })
}

export function createDemo(delay = 0) {
  let stock = '18'
  let cash = 149000n
  let credit = 0n
  let review
  let serial = 10
  const messages = new Map()
  const drafts = new Map()
  const keys = new Map()
  const next = () => uuid(++serial)
  const money = cents => String(cents / 100n) + '.' + String(cents % 100n).padStart(2, '0')
  const business = {
    invalidate() {},
    setup: async () => ({ business: { id: business_id, name: 'Lakshmi Pickles' }, product }),
    summary: async () => ({
      product_id: product.id, recorded_inventory: reading(stock),
      available_cash: reading(money(cash)), outstanding_receivables: reading(money(credit)),
    }),
  }
  function missing(fields, sale) {
    return ['event_type', 'quantity', ...(sale ? ['amount'] : []),
      ...(Object.hasOwn(fields, 'received') ? ['received'] : [])].filter(k => fields[k] == null)
  }
  function select(ids) {
    if (review.confirmation_status !== 'pending') reject('review_closed', 409)
    const gap = milli(review.discrepancy.value)
    const rows = ids.map(id => drafts.get(id).fields)
    let done = 0n
    for (const row of rows) {
      if (['production', 'stock_received'].includes(row.event_type) !== (gap > 0n)) reject('wrong_direction')
      done += milli(row.quantity) * (gap > 0n ? 1n : -1n)
    }
    if (gap > 0n ? done > gap : done < gap) reject('overshoot')
    const state = ids.length ? 'estimated' : 'confirmed'
    review = { ...review, draft_ids: [...ids], proposed_explanations: rows.map(f => f.event_type),
      explained_discrepancy: reading(quantity(done), state), unresolved_discrepancy: reading(quantity(gap - done), state) }
    return review
  }
  const api = {
    observe({ observation, idempotency_key }) {
      if (keys.has(idempotency_key)) return review
      review = { id: next(), created_at: now(), observation: { ...observation, business_id, id: next(), created_at: now() },
        expected_stock: reading(stock), discrepancy: reading(quantity(milli(observation.quantity) - milli(stock))),
        confirmation_status: 'pending', confirmed_at: null, event_ids: [] }
      select([])
      keys.set(idempotency_key, review)
      return review
    },
    read: () => review,
    replace: (_, ids) => select(ids),
    cancel() {
      review = { ...review, confirmation_status: 'cancelled' }
      return review
    },
    createUtterance(original_text, language) {
      const source = { id: next(), created_at: now(), business_id, original_text, language, draft_ids: [] }
      messages.set(source.id, source)
      return source
    },
    guidedDraft(_, utterance_id, fields) {
      const source = messages.get(utterance_id)
      if (source.guided) return drafts.get(source.guided)
      const id = next()
      source.guided = id
      const draft = { id, business_id, utterance_id, created_at: now(), status: 'pending',
        fields: JSON.parse(JSON.stringify(fields)), provenance: {}, missing_fields: [],
        ambiguities: [], contradictions: [], potential_duplicates: [], corrections: [] }
      drafts.set(id, draft)
      return draft
    },
    understandUtterance(utterance_id) {
      const source = messages.get(utterance_id)
      if (source.guided) return { utterance_id, drafts: [drafts.get(source.guided)],
        original_sales: {}, clarifications: [], proposals: [] }
      const original_sales = {}
      const clarifications = []
      const rows = parse(source.original_text).map(({ sale, partial, fields }) => {
        if (partial) Object.assign(fields, { event_type: 'credit_sale', received: null })
        const id = next()
        const draft = { id, business_id, utterance_id, created_at: now(), status: 'pending', fields,
          provenance: Object.fromEntries(Object.keys(fields).filter(k => fields[k] != null)
            .map(k => [k, { state: 'estimated', evidence: source.original_text }])),
          missing_fields: missing(fields, sale), ambiguities: [], contradictions: [], potential_duplicates: [], corrections: [] }
        if (sale) {
          const payment = partial ? 'partial' : fields.event_type === 'credit_sale' ? 'credit' : fields.event_type ? 'cash' : 'unknown'
          original_sales[id] = {
            status: draft.missing_fields.length ? 'missing_information' : 'ready_for_review',
            supplied: { quantity: fields.quantity, stated_total: fields.amount, payment },
            supplied_fields: ['quantity', 'stated_total', 'payment'], proposed_total: fields.amount,
            total_source: fields.amount ? 'stated' : null, unsupported_partial: false,
          }
        }
        if (draft.missing_fields.length || partial) clarifications.push({ draft_id: id, questions: [],
          action: !fields.event_type ? 'review_payment' : 'edit' })
        drafts.set(id, draft)
        return draft
      })
      return { drafts: rows, utterance_id, original_sales, clarifications, proposals: [], language: source.language,
        status: clarifications.length ? 'clarification_required' : rows.length ? 'review_required' : 'closed' }
    },
    getDraft: id => drafts.get(id),
    patchDraft(id, changes) {
      const draft = drafts.get(id)
      const fields = { ...draft.fields, ...changes }
      if (Object.hasOwn(fields, 'received')) {
        const payment = settlement(fields)
        if (fields.received != null && fields.amount != null && !payment) reject('invalid_receipt')
        fields.event_type = payment?.type ?? 'credit_sale'
      }
      const sale = !fields.event_type || fields.event_type.endsWith('_sale')
      const provenance = { ...draft.provenance }
      for (const key of Object.keys(changes)) provenance[key] = { state: 'confirmed' }
      drafts.set(id, { ...draft, fields, provenance, corrections: [...draft.corrections, changes], missing_fields: missing(fields, sale) })
      return drafts.get(id)
    },
    confirm(_, { draft_ids, idempotency_key }) {
      if (keys.has(idempotency_key)) return keys.get(idempotency_key)
      if (review.confirmation_status !== 'pending' || review.unresolved_discrepancy.value !== '0') reject('unresolved', 409)
      stock = review.observation.quantity
      for (const id of draft_ids) {
        const draft = drafts.get(id)
        const { amount, event_type } = draft.fields
        if (event_type === 'cash_sale') cash += milli(amount) / 10n
        if (event_type === 'credit_sale') {
          const paid = milli(draft.fields.received ?? '0')
          cash += paid / 10n
          credit += (milli(amount) - paid) / 10n
        }
        drafts.set(id, { ...draft, status: 'confirmed' })
      }
      review = { ...review, confirmation_status: 'confirmed', confirmed_at: now(), event_ids: draft_ids.map(next),
        unresolved_discrepancy: reading('0'), explained_discrepancy: reading(review.discrepancy.value) }
      keys.set(idempotency_key, review)
      return review
    },
  }
  return { business, api: Object.fromEntries(Object.entries(api).map(([key, fn]) => [key, async (...args) => {
    if (delay && key !== 'getDraft') await new Promise(resolve => setTimeout(resolve, delay))
    return structuredClone(fn(...args))
  }])) }
}
