import { activities, isPartial, separateWorkflow, validAnswer } from './clarifications.js'
import { settlement } from './payments.js'

const stock = ['stock_received', 'opening_stock', 'production', 'cash_sale', 'credit_sale', 'gift', 'damage']
const money = ['cash_sale', 'credit_sale', 'expense', 'credit_repayment']
const sales = { cash_sale: 'Cash sale · paid in full', credit_sale: 'Credit sale · Udhaar' }

export function selectedDraft(message) {
  const drafts = message?.batch?.drafts
  return drafts?.length === 1 ? drafts[0] : drafts?.find(item => item.id === message.selectedId)
}

export function reviewFields(fields, products = []) {
  const type = fields.event_type
  const product = products.find(item => item.id === fields.product_id)
  const rows = [{ name: 'occurred_at', label: 'Activity date' }]
  if (Object.hasOwn(sales, type) && fields.received == null) rows.push({ name: 'event_type', label: 'Payment', options: sales })
  if (stock.includes(type)) {
    rows.push({
      name: 'product_id', label: 'Product',
      options: Object.fromEntries(products.filter(item => item.is_active).map(item => [item.id, item.name + ' · ' + item.unit])),
    }, { name: 'quantity', label: product ? 'Quantity (' + product.unit + ')' : 'Quantity', mode: 'decimal' })
  }
  if (money.includes(type)) rows.push({ name: 'amount', label: 'Total amount (₹)', mode: 'decimal' })
  if (fields.received != null) rows.push({ name: 'received', label: 'Actual amount received (₹)', mode: 'decimal' })
  return rows
}

export function reviewRows(fields, products) {
  const rows = reviewFields(fields, products).map(({ name, label, options }) => {
    const value = fields[name]
    return [label, value == null ? 'Unknown' : options ? options[value] ?? 'Unavailable' : value]
  })
  const payment = settlement(fields)
  if (payment) rows.push(['Payment', payment.partial ? 'Partially paid' : sales[payment.type]], ['Still owed (₹)', payment.due])
  return rows
}

export function validateChanges(fields, values, products) {
  const changes = {}
  const errors = {}
  const editingReceipt = values.received != null && Object.hasOwn(sales, fields.event_type)
  const form = editingReceipt ? { ...fields, received: values.received } : fields
  for (const { name, options } of reviewFields(form, products)) {
    if (!Object.hasOwn(values, name) || values[name] === fields[name]) continue
    const value = values[name]
    if (!validAnswer(name, value) || (options && !Object.hasOwn(options, value))) {
      errors[name] = {
        occurred_at: 'Choose a valid date up to today.',
        quantity: 'Use a positive quantity with up to three decimal places.',
        amount: 'Use a nonnegative amount with up to two decimal places.',
        received: 'Use a nonnegative amount with up to two decimal places.',
      }[name] ?? 'Select an available option.'
    } else changes[name] = value
  }
  if ((editingReceipt || fields.received != null) && !settlement({ ...fields, ...changes })) {
    errors.received = 'The payment amounts don’t match. Check the total and how much you received.'
  }
  return { changes, errors }
}

export function reviewPolicy(batch, draft, issue, products = []) {
  if (!draft?.id || draft.status !== 'pending' || !draft.fields) return {}
  const fields = draft.fields
  const type = fields.event_type
  const help = batch.clarifications.find(item => item.draft_id === draft.id)
  if (issue?.reserved || separateWorkflow(draft) || fields.related_event_id ||
      batch.proposals.some(item => item.intent === 'stock_observation')) {
    return { separate: true }
  }
  if (issue?.partial || isPartial(draft, batch.original_sales[draft.id]) || help?.action === 'cancel_and_replace') {
    return { reject: true, replace: true }
  }
  if (issue?.refresh) return {}
  if (!Object.hasOwn(activities, type) || draft.missing_fields?.length) return { reject: true }

  const product = products.find(item => item.id === fields.product_id && item.is_active)
  const date = fields.occurred_at
  const validDate = validAnswer('occurred_at', date) ||
    (typeof date === 'string' && date.includes('T') && Date.parse(date) <= Date.now())
  const validReceipt = fields.received == null || (settlement(fields)?.type === type && Array.isArray(draft.corrections))
  const complete = validReceipt && validDate && (!stock.includes(type) || (product && validAnswer('quantity', fields.quantity))) &&
    (!money.includes(type) || validAnswer('amount', fields.amount))
  const inventory = batch.inventory?.[draft.id]
  const needsCount = inventory && !(inventory.review_id && inventory.counted && inventory.increase &&
    inventory.remaining != null && ['opening_stock', 'stock_adjustment'].includes(inventory.kind))
  const conflicts = Boolean(draft.contradictions?.length || help)
  return {
    reject: true, edit: true, confirm: Boolean(complete && !conflicts && !needsCount && !(inventory && issue?.error)),
    inventory, needsCount,
    needsProduct: stock.includes(type) && !product, conflicts,
  }
}

export function sameFields(a, b) {
  return Boolean(a && b && Object.keys(a).length === Object.keys(b).length &&
    Object.keys(a).every(key => a[key] === b[key]))
}
