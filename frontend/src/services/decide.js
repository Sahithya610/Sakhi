import { apiRequest } from './api.js'
import { createUtterance, understandUtterance } from './understand.js'

async function request(path, method, body, signal) {
  signal.throwIfAborted()
  const timeout = AbortSignal.timeout(25000)
  const result = await apiRequest(path, {
    method, body, signal: AbortSignal.any([signal, timeout]), timezone: 'Asia/Kolkata',
  })
  signal.throwIfAborted()
  return result
}

const order = id => '/orders/' + encodeURIComponent(id)

export const decideApi = {
  createUtterance, understandUtterance,
  profile: (body, signal) => request('/cost-profile', 'PUT', body, signal),
  check: (body, signal) => request('/orders/check', 'POST', body, signal),
  decision: (id, signal) => request(order(id) + '/decision', 'GET', undefined, signal),
  accept: (id, body, signal) => request(order(id) + '/accept', 'POST', body, signal),
  advance: (id, body, signal) => request(order(id) + '/advance', 'POST', body, signal),
  async accepted(id, signal) {
    const events = await request('/events', 'GET', undefined, signal)
    return events.some(event => event.order_id === id && event.event_type === 'order_acceptance')
  },
}
