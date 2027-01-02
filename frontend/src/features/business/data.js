import { readSetup } from '../onboarding/setup.js'
import { getSummary } from '../../services/understand.js'
import { apiRequest } from '../../services/api.js'

// Share both the in-flight promise and its successful result within one session.
function resource(load) {
  let current
  function clear() {
    current?.controller.abort()
    current = undefined
  }
  function read() {
    if (current) return current.promise
    const controller = new AbortController()
    const { signal } = controller
    const promise = load(signal).then(value => {
      signal.throwIfAborted()
      return value
    }).catch(error => {
      if (current?.controller === controller) current = undefined
      throw error
    })
    current = { controller, promise }
    return promise
  }
  return { read, clear }
}

export function createBusinessData(identity) {
  if (!identity) return null
  let revision = 0
  const setup = resource(signal => readSetup(identity.user_id, signal))
  const summary = resource(async signal => {
    const { product } = await setup.read()
    signal.throwIfAborted()
    if (!product) throw new Error('Finish setup first')
    const result = await getSummary({ signal })
    if (result?.product_id !== product.id) throw new Error('Product changed')
    return result
  })
  return {
    setup: setup.read,
    readRecords,
    summary: summary.read,
    revision: () => revision,
    invalidate() { revision++; summary.clear() },
    clear() {
      summary.clear()
      setup.clear()
    },
  }
}

// /records is oldest first. Read backwards in non-overlapping windows.
// A changed count invalidates the cursor because pages are fresh reads.
export async function readRecords(businessId, { start, end, before, total, size = 10 }, signal) {
  async function page(offset, limit) {
    signal.throwIfAborted()
    const query = new URLSearchParams({ offset, limit })
    if (start) query.set('start_date', start)
    if (end) query.set('end_date', end)
    const data = await apiRequest('/records?' + query, { signal, timezone: 'Asia/Kolkata' })
    signal.throwIfAborted()
    if (data?.business_id !== businessId || data.offset !== offset ||
        !Number.isInteger(data.total_events) || data.total_events < 0 ||
        !Array.isArray(data.events) || data.events.some(event => event.business_id !== businessId) ||
        !data.confirmed_activity || !Array.isArray(data.products)) throw new Error('Invalid records')
    return data
  }
  let data = await page(Math.max(0, (before ?? size) - size), Math.min(before ?? size, size))
  if (total !== data.total_events && (data.offset || data.total_events > data.limit)) {
    const count = data.total_events
    data = await page(Math.max(0, count - size), size)
    if (count !== data.total_events) throw new Error('Records changed')
  }
  return { ...data, events: data.events.toReversed() }
}
