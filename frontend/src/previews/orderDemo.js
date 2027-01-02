import { activityDates } from '../features/understand/clarifications.js'

// Development-only, single-product scenario. Integer paise and thousandths
// keep rounding deterministic without using the browser for live decisions.
const uuid = n => '10000000-0000-4000-8000-' + String(n).padStart(12, '0')
const business_id = uuid(1)
const product = { id: uuid(2), business_id, name: 'Mango pickle', unit: 'jars', is_active: true }
const stamp = () => new Date().toISOString()
const reading = (value, estimated) => ({ value, state: value == null ? 'unknown' : estimated ? 'estimated' : 'confirmed' })
function scaled(text, places = 3) {
  const [whole, fraction = ''] = text.split('.')
  return BigInt(whole + fraction.padEnd(places, '0'))
}
const money = n => n == null ? null : n / 100n + '.' + String(n % 100n).padStart(2, '0')
const qty = n => n / 1000n + ('.' + String(n % 1000n).padStart(3, '0')).replace(/\.?0+$/, '')
const positive = n => n > 0n ? n : 0n
const min = (a, b) => a < b ? a : b
const ceil = (a, b) => (a + b - 1n) / b
const day = () => activityDates()[0]
const daysTo = date => Math.max(0, (Date.parse(date) - Date.parse(day())) / 86400000)
function reject(code, status = 409) {
  throw Object.assign(new Error(code), { code, status })
}

export function sampleTerms() {
  return { quantity: '40', unit_selling_price: '130.00', deadline: new Date(Date.parse(day()) + 15 * 86400000).toISOString().slice(0, 10) }
}
export const sampleCost = { batch_quantity: '30', batch_material_cost: '1810.00', daily_capacity: null,
  capacity_estimated: false, cost_estimated: false }

export function orderDemo({ delay = 0, unknown = false } = {}) {
  let counter = 3
  const next = () => uuid(counter++)
  let profile = null
  let cash = unknown ? null : 149000n
  const orders = new Map()
  const receipts = new Map()
  const sources = new Map()
  const business = {
    setup: async () => ({ product, business: { id: business_id, name: 'Lakshmi Pickles' } }),
    invalidate() {},
    summary: async () => ({ product_id: product.id, available_cash: reading(money(cash)),
      recorded_inventory: reading('12'), outstanding_receivables: reading('300.00') }),
  }
  function assess(order) {
    const { id, terms, date, received } = order
    const earlier = [...orders.values()].filter(other => other.accepted && other !== order)
    const committed = earlier.reduce((total, other) => total + scaled(other.terms.quantity), 0n)
    const stock = positive(12000n - committed)
    const backlog = positive(committed - 12000n)
    const requested = scaled(terms.quantity)
    const need = positive(requested - stock)
    const costFor = n => !n ? 0n : profile ? ceil(n * scaled(profile.batch_material_cost, 2), scaled(profile.batch_quantity)) : null
    const cost = costFor(need)
    const reserve = costFor(backlog)
    const gap = cost === 0n && reserve === 0n ? 0n : [cash, cost, reserve].includes(null) ? null : positive(cost + reserve - cash)
    const revenue = (requested * scaled(terms.unit_selling_price, 2) + 500n) / 1000n
    const days = daysTo(date)
    const capacity = profile?.daily_capacity ? scaled(profile.daily_capacity) : null
    const conditions = [], reason_codes = [], alternatives = []
    function warn(code, text) { reason_codes.push(code); conditions.push(text) }
    const expired = date < day()
    if (expired) warn('expired', 'Delivery deadline has passed.')
    if (committed) reason_codes.push('existing_commitments')
    let room = capacity == null ? null : capacity * BigInt(days)
    let demand = 0n
    let blocked = false
    for (const item of earlier.sort((a,b) => a.date.localeCompare(b.date))) {
      demand += scaled(item.terms.quantity)
      if (item.date < day()) warn('overdue_commitment', 'Resolve overdue accepted orders.')
      if (capacity) {
        const limit = capacity * BigInt(daysTo(item.date))
        if (demand > 12000n + limit) blocked = true
        room = min(room, item.date >= date ? positive(12000n + limit - demand - stock)
          : positive(capacity * BigInt(days) - positive(demand - 12000n)))
      }
    }
    const minimum = capacity ? Number(ceil(need + backlog, capacity)) : null
    let assessment = 'sufficient'
    if (blocked || (room != null && need > room) || (need && !days)) {
      assessment = 'insufficient'
      warn('insufficient_capacity', 'Production cannot fit the recorded schedule.')
      if (!blocked && minimum) alternatives.push('Allow at least ' + minimum + ' production days including prior commitments.')
    } else if (!capacity && (need || backlog)) {
      assessment = 'unknown'
      warn('unknown_capacity', 'Confirm daily production capacity and the delivery schedule.')
    }
    if (capacity && profile.capacity_estimated && (need || backlog)) warn('estimated_capacity', 'Verify the estimated daily capacity.')
    if (cost == null || reserve == null) warn('unknown_cost', 'Supply the missing batch cost profile.')
    else if (profile?.cost_estimated && (need || backlog)) warn('estimated_cost', 'Verify the estimated batch cost.')
    if (cash == null && gap == null) warn('unknown_cash', 'Confirm opening cash to determine available funding.')
    const suggested = gap && revenue > received ? min(gap, revenue - received) : null
    if (gap) {
      warn('funding_gap', 'Additional material funding required: ' + money(gap) + '.')
      alternatives.push('Secure at least ' + money(gap) + ' in additional funds.')
      if (suggested) alternatives.push('Consider asking for an advance of ' + money(suggested) + '.')
      alternatives.push('Collection of outstanding credit might help. Receipt is uncertain.')
    }
    let extra = profile && days && room != null ? min(need, room) : 0n
    if (extra && scaled(profile.batch_material_cost, 2)) {
      const budget = cash == null ? 0n : positive(cash - reserve)
      extra = min(extra, budget * scaled(profile.batch_quantity) / scaled(profile.batch_material_cost, 2))
    }
    const affordable = expired || blocked ? null : min(requested, stock + extra)
    if (affordable && affordable < requested) alternatives.push('Consider reducing the order to ' + qty(affordable) + ' units under these assumptions.')
    const status = expired || assessment === 'insufficient' ? 'infeasible' : need && !profile ? 'unknown'
      : conditions.length ? 'conditional' : 'feasible'
    return {
      order_id: id, requested_quantity: terms.quantity, checked_at: stamp(),
      available_stock: reading(qty(stock)), additional_production_required: reading(qty(need)),
      available_cash: reading(money(cash)), cash_shortfall: reading(money(gap), need || backlog),
      estimated_material_cost: reading(money(cost), need), projected_revenue: money(revenue),
      outstanding_receivables: '300.00', production_days: days, capacity_assessment: assessment,
      feasibility_status: status, reason_codes, conditions, alternatives, committed_quantity: qty(committed),
      minimum_production_days: minimum, reserved_material_funding: money(reserve), suggested_advance: money(suggested),
      maximum_affordable_quantity: affordable == null ? null : qty(affordable),
      inputs: { terms, inventory: '12', cash: money(cash), receivables: '300.00', profile,
        deadline_context: { original: date, timezone: 'Asia/Kolkata', precision: 'date' },
        commitments: earlier.map(item => ({ order_id: item.id, quantity: item.terms.quantity,
          deadline: item.terms.deadline, deadline_timezone: 'Asia/Kolkata' })),
        unresolved_stock: false, other_product_commitments: false, advances_received: money(received) },
    }
  }

  function once(id, body, fn) {
    const signature = JSON.stringify([id, body])
    const previous = receipts.get(body.idempotency_key)
    if (previous && previous.signature !== signature) reject('key_conflict')
    if (previous) return previous.result
    const result = fn()
    receipts.set(body.idempotency_key, { result, signature })
    return result
  }

  const operations = {
    createUtterance(original_text, language) {
      const source = { original_text, language, business_id, draft_ids: [], id: next(), created_at: stamp() }
      sources.set(source.id, source)
      return source
    },
    understandUtterance(id) {
      const { original_text: text, language } = sources.get(id)
      const quantity = text.match(/(\d+(?:\.\d+)?)\s*jars?\b/i)?.[1]
      const unit_price = text.match(/(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)(?=\s*(?:each|per|a jar))/i)?.[1]
      const date_reference = text.match(/\d{4}-\d\d-\d\d/)?.[0]
      return { utterance_id: id, language, status: 'operations_proposed', drafts: [], original_sales: {}, clarifications: [],
        proposals: [{ intent: 'order_check', quantity, unit_price, date_reference, evidence: text, unresolved: [] }] }
    },
    profile(body) {
      if (!profile || Object.keys(body).some(key => body[key] !== profile[key])) {
        profile = { ...body, business_id, id: next(), created_at: stamp() }
      }
      return profile
    },
    check(body) {
      const order = { id: next(), terms: { ...body, deadline: body.deadline + 'T18:29:59.999999Z' },
        date: body.deadline, received: 0n, accepted: false, created_at: stamp() }
      orders.set(order.id, order)
      order.snapshot = assess(order)
      return order.snapshot
    },
    decision: id => assess(orders.get(id)),
    accepted: id => orders.get(id).accepted,
    accept: (id, body) => once(id, body, () => {
      const order = orders.get(id)
      if (order.accepted) reject('order_closed')
      const current = assess(order)
      if (JSON.stringify({ ...current, checked_at: null }) !== JSON.stringify({ ...order.snapshot, checked_at: null })) reject('stale_order')
      if (current.feasibility_status === 'conditional' && !body.acknowledge_conditions) reject('acknowledgement_required')
      if (!['feasible', 'conditional'].includes(current.feasibility_status)) reject('cannot_accept')
      order.accepted = true
      return { id, ...order.terms, created_at: order.created_at, business_id, status: 'accepted', feasibility_snapshot: order.snapshot }
    }),
    advance: (id, body) => once(id, body, () => {
      const order = orders.get(id)
      if (!order.accepted) reject('order_not_accepted')
      const amount = scaled(body.amount, 2)
      if (!amount) reject('invalid_amount', 422)
      if (amount + order.received > scaled(order.snapshot.projected_revenue, 2)) reject('excess_advance')
      order.received += amount
      if (cash != null) cash += amount
      return { id: next(), business_id, draft_id: next(), created_at: stamp(), occurred_at: body.occurred_at ?? stamp(),
        order_id: id, event_type: 'advance', amount: money(amount), product_id: null, quantity: null,
        reverses_id: null, related_event_id: null, reconciliation_id: null }
    }),
  }
  const api = Object.fromEntries(Object.entries(operations).map(([key, fn]) => [key, async (...args) => {
    if (delay) await new Promise(resolve => setTimeout(resolve, delay))
    return structuredClone(fn(...args))
  }]))
  return { api, business }
}
