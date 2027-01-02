import { apiRequest } from '../../services/api.js'
import { validCount, zero } from '../reconcile/rules.js'

export const actions = {
  opening_stock: 'Stock I already had', stock_received: 'Stock received', production: 'Made products',
  gift: 'Gift or sample', damage: 'Damaged or spoiled',
}
export const movementNames = {
  ...actions, stock_adjustment: 'Stock correction',
  cash_sale: 'Sold for cash', credit_sale: 'Sold on Udhaar',
}
export const pageSize = 10

export async function readStock(business, offset, signal) {
  const { product } = await business.setup()
  signal.throwIfAborted()
  const report = await apiRequest('/records/stock?offset=' + offset + '&limit=' + pageSize,
    { signal, timezone: 'Asia/Kolkata' })
  if (!product?.is_active || report?.product_id !== product.id || report.offset !== offset ||
      report.recorded?.state !== 'confirmed' || !Array.isArray(report.pending) || !Array.isArray(report.history)) {
    throw new Error('Invalid stock report')
  }
  return report
}

const initial = () => ({ kind: '', quantity: '', error: '', busy: false })
export const validMovement = (kind, quantity) => Object.hasOwn(actions, kind) && validCount(quantity) && !zero(quantity)

// Keep uncertain requests in the authenticated session across page changes.
export function createStockEntry(business, request = apiRequest) {
  let state = initial()
  let active
  const listeners = new Set()
  function publish(next) {
    state = next
    listeners.forEach(listener => listener())
  }
  return {
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) },
    snapshot: () => state,
    clear() {
      active?.abort()
      active = null
      state = initial()
    },
    edit(kind, quantity) {
      if (!active && !state.uncertain) publish({ ...initial(), kind, quantity })
    },
    review(productId) {
      const { kind, quantity } = state
      if (!productId || state.intent || !validMovement(kind, quantity)) return
      publish({ ...state, intent: { product_id: productId, kind, quantity, idempotency_key: crypto.randomUUID() } })
    },
    async confirm(productId) {
      const { intent } = state
      if (!intent || active || intent.product_id !== productId) return
      active = new AbortController()
      const { signal } = active
      publish({ ...state, error: '', busy: true })
      try {
        const event = await request('/stock/confirm', { method: 'POST',
          signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
          body: { ...intent, confirmed: true }, timezone: 'Asia/Kolkata' })
        signal.throwIfAborted()
        if (!event?.id || event.product_id !== productId || event.event_type !== intent.kind) throw new Error()
        business.invalidate()
        publish({ ...initial(), saved: event.id })
        return true
      } catch (error) {
        if (signal.aborted) return
        const uncertain = state.uncertain || !error.status || error.status < 400 || error.status >= 500 || error.status === 408
        if (uncertain) business.invalidate()
        publish({ ...state, busy: false, uncertain, error: uncertain
          ? 'The entry may be saved. Retry this same entry to check.'
          : error.code === 'opening_exists' ? 'Stock is already recorded. Use Correct stock to check the total.'
            : error.code === 'insufficient_stock' ? 'There is not enough recorded stock.'
              : 'Check the quantities, times and activity details before trying again.' })
      } finally {
        if (!signal.aborted) active = null
      }
    },
  }
}
