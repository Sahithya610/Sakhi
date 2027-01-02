const calendar = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' })

export function activityDates(now = Date.now()) {
  return [calendar.format(now), calendar.format(now - 86400000)]
}

export function validAnswer(field, value) {
  if (typeof value !== 'string' || !value.trim()) return false
  switch (field) {
    case 'occurred_at': {
      const date = new Date(value + 'T00:00:00Z')
      return /^\d{4}-\d\d-\d\d$/.test(value) && value >= '0001-01-01' &&
        value <= activityDates()[0] && Number.isFinite(date.getTime()) &&
        date.toISOString().slice(0, 10) === value
    }
    case 'quantity':
      return /^\d{1,15}(\.\d{1,3})?$/.test(value) && /[1-9]/.test(value)
    case 'received':
    case 'amount':
      return /^\d{1,16}(\.\d{1,2})?$/.test(value)
    case 'event_type':
      return ['cash_sale', 'credit_sale'].includes(value)
    case 'product_id':
      return true
    default:
      return false
  }
}

export const partialNotice = 'Check the payment details before recording this sale.'

const prompts = {
  event_type: 'Did the customer pay in full, pay part, or buy on credit?',
  occurred_at: 'When did this happen?',
  product_id: 'Which product was it?',
  quantity: 'What quantity should I use?',
  amount: 'What was the total amount in rupees?',
  received: 'How much money did you actually receive?',
}

export const activities = {
  cash_sale: 'Sale', credit_sale: 'Udhaar sale', expense: 'Expense',
  production: 'Production', stock_received: 'Stock received', opening_stock: 'Stock I already had', damage: 'Damage',
  gift: 'Gift', credit_repayment: 'Udhaar repayment',
}

export function isPartial(draft, sale) {
  return draft.fields?.received == null && !draft.missing_fields?.includes('received') &&
    (sale?.unsupported_partial || sale?.supplied?.payment === 'partial' ||
      draft.ambiguities?.some(note => /partial settlement is unsupported/i.test(note)))
}

export function separateWorkflow(draft) {
  const fields = draft.fields ?? {}
  return fields.order_id || fields.reverses_id ||
    (fields.event_type && !Object.hasOwn(activities, fields.event_type))
}

// Original ambiguities remain after edits. Only the current missing fields and
// review actions determine which answers can be applied.
export function nextQuestion(batch, draftId) {
  for (const draft of batch.drafts) {
    if (draftId && draft.id !== draftId) continue
    if (draft.status !== 'pending') continue
    const help = batch.clarifications.find(item => item.draft_id === draft.id)
    const sale = batch.original_sales[draft.id]
    const missing = draft.missing_fields ?? []
    const conflicts = draft.contradictions ?? []
    const inventory = batch.inventory?.[draft.id]
    if (inventory && !inventory.review_id && !help && !missing.length && !conflicts.length) {
      return { draft, inventory, field: 'stock_count',
        text: 'I have {recorded} {unit} of {product} recorded. Did you have more before this sale? How many in total?' }
    }
    if (!help && !missing.length && !conflicts.length && !isPartial(draft, sale) && !separateWorkflow(draft)) continue

    const type = draft.fields.event_type
    const payment = help?.action === 'review_payment'
    const questions = help?.questions ?? []
    const question = (text, field) => ({
      text, field, draft, help,
      notes: [...conflicts, ...(payment ? [] : questions)],
      originalNotes: [...(draft.ambiguities ?? []), ...(payment ? questions : [])],
    })
    if (isPartial(draft, sale)) {
      return question(partialNotice)
    }
    if (help?.action === 'cancel_and_replace' || separateWorkflow(draft)) {
      return question('This needs a separate review. I can’t change it here.')
    }
    if (conflicts.length && !missing.length) {
      if (draft.fields.received != null) return question('The payment amounts don’t match. Check the total and how much you received.', 'received')
      return question('Some details conflict. This activity still needs review.')
    }
    if (missing.includes('event_type') && (!payment || conflicts.length || type)) {
      return question('I can’t safely determine the activity type. It’s still unresolved.')
    }
    const movement = type === 'stock_received' || type === 'opening_stock' || type === 'production'
    const order = sale || movement
      ? ['product_id', 'quantity', 'amount', 'event_type', 'received', 'occurred_at'] : Object.keys(prompts)
    const field = order.find(key => missing.includes(key))
    if (!field) return question('This activity still needs clarification before review.')
    if (field === 'product_id' && help?.suggested_unit && missing.includes('quantity') &&
        draft.extracted_product_name && help.suggested_product_name) {
      return question('I track {product} in {unit}. I can’t convert the quantity. How much was it in {unit}?', field)
    }
    if (sale && field === 'amount' && help?.resolved_product_name && draft.fields.quantity) {
      return question('Got it, {quantity} {product}. What was the total selling price?', field)
    }
    return question(prompts[field], field)
  }
  if (draftId || batch.status !== 'clarification_required') return null
  const unresolved = batch.proposals.flatMap(item => item.unresolved ?? [])
  return unresolved.length ? { text: 'Please tell me a little more about this.', notes: unresolved.slice(1) } : null
}
