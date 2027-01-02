const currency = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', minimumFractionDigits: 0, maximumFractionDigits: 2,
})

export const rupees = value => currency.format(value)

// Accept a complete rupee amount only. Validate grouping before removing commas.
export function parseAmount(input) {
  const text = String(input).trim().replace(/^(?:₹|rs\.?|inr)\s*/i, '').replace(/\s*rupees?$/i, '')
  if (!/^(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?$/.test(text)) return null
  const [whole, fraction = ''] = text.replaceAll(',', '').split('.')
  const paise = Number(whole + fraction.padEnd(2, '0'))
  if (!Number.isSafeInteger(paise) || paise <= 0 || Math.round(paise / 100 * 100) !== paise) return null
  return paise / 100
}

export const purposes = {
  earlier: 'Earlier unpaid sale',
  advance: 'Advance for a future order',
  newSale: 'New sale',
  unclear: 'Other or unclear',
}

export const transactions = {
  sale: {
    title: 'Sale', field: 'product', label: 'Product', total: 'Total sale amount',
    statuses: { full: 'Fully received', later: 'Customer will pay later', partial: 'Partially received' },
  },
  expense: {
    title: 'Business expense', field: 'description', label: 'Expense description', total: 'Total expense amount',
    statuses: { paid: 'Paid', unpaid: 'Unpaid' },
  },
  payment: {
    title: 'Customer payment', field: 'customer', label: 'Customer name', total: 'Amount received',
    statuses: purposes,
  },
}

export function saleAmounts({ amount, paymentStatus, received }) {
  const paid = paymentStatus === 'full' ? amount : paymentStatus === 'later' ? 0 : received
  // Subtract in paise so decimal payments don't leave a floating-point remainder.
  const due = (Math.round(amount * 100) - Math.round(paid * 100)) / 100
  return { paid, due }
}

// A payment for a new sale is one sale with a known receipt, never a second inflow.
export function proposedSale(type, details) {
  if (type === 'sale') return saleAmounts(details)
  if (type !== 'payment' || details.paymentStatus !== 'newSale') return null
  return saleAmounts({ amount: details.saleTotal, received: details.amount })
}

export function validateEdit(type, draft) {
  const { field, label, statuses } = transactions[type]
  const errors = {}
  const details = {
    [field]: draft[field]?.trim() ?? '',
    amount: parseAmount(draft.amount),
    paymentStatus: draft.paymentStatus,
  }
  if (!details[field]) errors[field] = 'Please enter the ' + label.toLowerCase() + '.'
  if (!details.amount) errors.amount = 'Enter a positive amount with up to two decimal places.'
  if (!Object.hasOwn(statuses, draft.paymentStatus)) errors.paymentStatus = 'Please choose an option.'

  if (type === 'payment') {
    details.description = draft.description?.trim() ?? ''
    if (!details.description) errors.description = 'What was this payment for?'
    if (draft.paymentStatus === 'unclear') errors.paymentStatus = 'Please clarify the payment purpose before continuing.'
    if (draft.paymentStatus === 'newSale') {
      details.product = draft.product?.trim() ?? ''
      if (!details.product) errors.product = 'What did you sell?'
      details.saleTotal = parseAmount(draft.saleTotal)
      if (!details.saleTotal || details.saleTotal < details.amount) {
        errors.saleTotal = 'Enter a positive sale total at least as large as the payment.'
      }
    }
  }
  if (type === 'sale' || (type === 'payment' && draft.paymentStatus === 'newSale')) {
    details.quantity = Number(draft.quantity)
    if (!/^\d+$/.test(draft.quantity) || !Number.isSafeInteger(details.quantity) || details.quantity < 1) {
      errors.quantity = 'Enter a whole number greater than zero.'
    }
    if (draft.paymentStatus === 'partial') {
      details.received = parseAmount(draft.received)
      if (!details.received || details.received >= details.amount) {
        errors.received = 'Enter more than zero and less than the total sale amount.'
      }
    }
  }
  return { details, errors }
}
