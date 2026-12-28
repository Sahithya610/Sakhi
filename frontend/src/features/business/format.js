const grouping = new Intl.NumberFormat('en-IN')

// Group only the integer part. Decimal strings never pass through Number.
export function formatDecimal(value, currency = false) {
  if (typeof value !== 'string' || !/^-?\d+(\.\d+)?$/.test(value)) return 'Unknown'
  const [whole, fraction] = value.replace(/^-/, '').split('.')
  return (value.startsWith('-') ? '−' : '') + (currency ? '₹' : '') +
    grouping.format(BigInt(whole)) + (fraction ? '.' + fraction : '')
}

export function dateLabel(value, zone) {
  const timed = value.includes('T')
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: timed ? zone : 'UTC', dateStyle: 'medium', timeStyle: timed ? 'short' : undefined,
  }).format(new Date(value))
}

export function describe(event, products) {
  const product = products.find(item => item.product_id === event.product_id)
  const stock = formatDecimal(event.quantity) + (product ? ' ' + product.unit : '')
  const money = formatDecimal(event.amount, true)
  const cash = '+' + money + ' cash'
  const effects = {
    opening_stock: ['Opening stock', '+' + stock],
    production: ['Made more stock', '+' + stock],
    cash_sale: ['Sold for cash', cash, '−' + stock],
    credit_sale: ['Sold on Udhaar', '+' + money + ' Udhaar', '−' + stock],
    expense: ['Business expense', '−' + money + ' cash'],
    credit_repayment: ['Udhaar repaid', cash, '−' + money + ' Udhaar'],
    gift: ['Given as a gift', '−' + stock],
    damage: ['Damaged stock', '−' + stock],
    advance: ['Advance received', cash],
    order_acceptance: ['Order accepted', 'No cash movement'],
    reversal: ['Correction', 'Earlier entry reversed'],
  }
  const [title, ...lines] = effects[event.event_type]
  return { title, lines, product: product?.name }
}
