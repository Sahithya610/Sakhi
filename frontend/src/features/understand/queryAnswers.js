import { translate } from '../../i18n/translate.js'
import { guidanceText, validGuidance } from './guidance.js'

const templates = {
  cash_query: 'You have ₹{value} available.',
  receivables_query: 'Customers still owe you ₹{value}.',
  inventory_query: 'Recorded stock for {product_name} is {value} {unit}.',
  production_query: 'You made {value} {unit} of {product_name}.',
  sales_query: 'Total sales were ₹{value}.',
  cash_sales_query: 'Fully paid sales were ₹{value}.',
  credit_sales_query: 'Credit sales, including partial payments, were ₹{value}.',
  partial_sales_query: 'Sales with partial payment totaled ₹{value}.',
  expenses_query: 'Your recorded expenses were ₹{value}.',
  advances_query: 'You received ₹{value} in customer advances.',
  received_at_sale_query: 'You received ₹{value} at the time of sale.',
  partial_receipts_query: 'You received ₹{value} upfront on partially paid sales.',
  repayments_query: 'You collected ₹{value} against earlier Udhaar.',
  collections_query: 'Sales and repayments brought in ₹{value}.',
  net_cash_query: 'The net change in cash was ₹{value}.',
  pending_checks: 'Pending order checks: {value}.',
  accepted_orders: 'Accepted orders: {value}.',
  fulfilled_orders: 'Fulfilled orders: {value}.',
  cancelled_orders: 'Cancelled orders: {value}.',
  orders_accepted: 'Orders accepted in this period: {value}.',
  unknown: 'Available cash is unknown because opening cash hasn’t been confirmed.',
  stockUnknown: 'Recorded stock for {product_name} is unknown.',
  clarify_period: 'Which date or date range should I check? You can also say “all time”.',
  clarify_metric: 'What would you like me to check, and for which dates?',
  clarify_product: 'Please ask for a business total or use a registered product and unit for stock or production.',
  current_only: 'I can only show current balances. Ask for activity to check past dates.',
  no_products: 'There are no registered products to report.',
  current: 'Current figures',
  all: 'All recorded activity',
  range: 'From {start_date} to {end_date}',
  mixed: 'These figures exclude pending changes.',
}

export function queryOnly(batch) {
  return Boolean(batch?.answers?.length && !batch.drafts.length && !batch.proposals.length)
}

export function queryText(batch, locale) {
  if (!batch?.answers?.length) return
  const lines = []
  if (batch.drafts.length) lines.push(translate(locale, templates.mixed))
  let heading
  for (const answer of batch.answers) {
    if (answer.state === 'guidance') {
      lines.push(guidanceText(answer, locale))
      continue
    }
    const { period, metric, state, start_date, end_date } = answer
    const title = period === 'range' && start_date === end_date
      ? start_date : translate(locale, templates[period], answer)
    if (title && title !== heading) lines.push(title)
    heading = title
    const key = state === 'confirmed' ? metric
      : state === 'unknown' && metric === 'inventory_query' ? 'stockUnknown' : state
    lines.push(translate(locale, templates[key], answer))
  }
  return lines.join('\n')
}

export function prepareQueries(batch) {
  if (batch.answers == null) return batch
  if (!Array.isArray(batch.answers)) throw new Error('Invalid answers')
  if (!batch.answers.length) return batch
  for (const answer of batch.answers) {
    if (answer.state === 'guidance') {
      if (!validGuidance(answer)) throw new Error('Invalid business answer')
      continue
    }
    const { state, metric, value, period, start_date, end_date } = answer
    if (!['current', 'all', 'range', 'unspecified'].includes(period) ||
        (period === 'range' && (!start_date || !end_date)) ||
        (state === 'confirmed' && (!Object.hasOwn(templates, metric) ||
          typeof value !== 'string' || !/^-?\d+(\.\d+)?$/.test(value))) ||
        (state !== 'confirmed' && !['unknown', 'clarify_period', 'clarify_metric',
          'clarify_product', 'current_only', 'no_products'].includes(state))) {
      throw new Error('Invalid business answer')
    }
  }
  return { ...batch, proposals: batch.proposals.filter(p =>
    p.intent !== 'records' && !p.intent.endsWith('_query')) }
}
