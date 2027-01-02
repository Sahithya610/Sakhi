import { settlement } from '../understand/payments.js'

const grouping = new Intl.NumberFormat('en-IN')

export const categories = {
  cash_sales: 'Cash sales', credit_sales: 'Sales on Udhaar', repayments: 'Udhaar repaid',
  expenses: 'Expenses', advances: 'Advances received', net_cash_movement: 'Net cash movement',
}

// Group only the integer part. Decimal strings never pass through Number.
export function formatDecimal(value, currency = false) {
  if (typeof value !== 'string' || !/^-?\d+(\.\d+)?$/.test(value)) return 'Unknown'
  const [whole, fraction] = value.replace(/^-/, '').split('.')
  return (value.startsWith('-') ? '−' : '') + (currency ? '₹' : '') +
    grouping.format(BigInt(whole)) + (fraction ? '.' + fraction : '')
}

export function dateLabel(value, zone, locale = 'en-IN') {
  const timed = value.includes('T')
  return new Intl.DateTimeFormat(locale, {
    timeZone: timed ? zone : 'UTC', dateStyle: 'medium', timeStyle: timed ? 'short' : undefined,
  }).format(new Date(value))
}

export function describe(event, products, t = text => text) {
  const product = products.find(item => item.product_id === event.product_id)
  const stock = formatDecimal(event.quantity) + (product ? ' ' + product.unit : '')
  const money = formatDecimal(event.amount, true)
  const cash = '+' + money + ' ' + t('cash')
  const payment = settlement(event)
  if (payment?.partial) return {
    title: 'Partially paid', product: product?.name,
    lines: [t('Total amount (₹)') + ' ' + formatDecimal(event.amount), t('Cash received') + ' ' + formatDecimal(event.received, true),
      t('Still owed (₹)') + ' ' + formatDecimal(payment.due), '−' + stock],
  }
  const effects = {
    stock_adjustment: ['Inventory adjustment', '+' + stock],
    stock_received: ['Stock received', '+' + stock],
    opening_stock: ['Opening stock', '+' + stock],
    production: ['Made more stock', '+' + stock],
    cash_sale: ['Sold for cash', cash, '−' + stock],
    credit_sale: ['Sold on Udhaar', '+' + money + ' ' + t('Udhaar'), '−' + stock],
    expense: ['Business expense', '−' + money + ' ' + t('cash')],
    credit_repayment: ['Udhaar repaid', cash, '−' + money + ' ' + t('Udhaar')],
    gift: ['Given as a gift', '−' + stock],
    damage: ['Damaged stock', '−' + stock],
    advance: ['Advance received', cash],
    order_acceptance: ['Order accepted', 'No cash movement'],
    reversal: ['Correction', 'Earlier entry reversed'],
  }
  const [title, ...lines] = effects[event.event_type]
  return { title, lines, product: product?.name }
}
