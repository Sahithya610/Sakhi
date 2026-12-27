import { parseAmount as amount, purposes } from '../utils/transactionReview.js'

// These are local demo fields, not an API contract. Only accept small English patterns.
export const initialState = { type: null, details: {}, step: 'start', ready: false }

const choices = {
  sale: ['I received the full amount', "They'll pay me later", 'I received part of it'],
  expense: ["I've paid it", 'I haven’t paid it yet'],
  payment: Object.values(purposes),
  newSale: ['Paid in full', 'Partially paid'],
}

const fallback = 'This English demo only covers a sale, a business expense or a customer payment. Try “I sold something today”, “I spent money on my business” or “Someone paid me today”.'
const review = "Here's what I understood. Let's review the details together before saving."

function label(value) {
  if (!/^[a-z][a-z' -]*$/i.test(value)) return null
  if (/\b(payment|partial|unpaid|unsure|uncertain)\b/i.test(value) || status('sale', value) || status('expense', value)) return null
  if (/^(tell me|can you|please|help|change|correct|edit|why|when|who|where|i think|let me check)\b/i.test(value)) return null
  if (/\b(or|and|maybe|about|something|someone|some|money|unsure|unknown|yes|no|nothing|paid|received|sold|cost|each|for|later|how|what|hello|hi|not|don't|know|rupees?|today)\b/i.test(value)) return null
  return value
}

function saleDetails(text) {
  const fields = {}
  const price = text.replace(/\btoday\b/gi, '').trim()
  if (/^(₹|rs|inr)|rupees?$/i.test(price) && amount(price)) return { amount: amount(price) }
  // A bare number could be the quantity or the price. Require a price marker.
  const parts = text.split(/\s+for\s+|\s+(?=₹)/i)
  const item = parts[0].replace(/\btoday\b/gi, '').trim()
  const count = item.match(/^([1-9]\d*)\s+(.+)$/)
  if (parts.length === 2 && /^[1-9]\d*$/.test(item) && Number.isSafeInteger(Number(item))) {
    fields.quantity = Number(item)
  } else if (count && !/^(or|to|and)\b/i.test(count[2])) {
    if (Number.isSafeInteger(Number(count[1]))) fields.quantity = Number(count[1])
    fields.product = label(count[2])
  } else if (!count) {
    fields.product = label(item)
  }
  if (parts.length === 2) fields.amount = amount(parts[1])
  return fields
}

// Split only at word boundaries. Each candidate amount must match in full.
function namedAmount(text) {
  if (amount(text)) return { amount: amount(text) }
  const words = text.split(' ')
  // A supported amount has at most three tokens (prefix, number, suffix).
  for (let i = 1; i < words.length; i++) {
    if (i > 3 && words.length - i > 3) continue
    const left = words.slice(0, i).join(' ')
    const right = words.slice(i).join(' ')
    if (amount(left) && label(right)) return { amount: amount(left), name: right }
    if (amount(right) && label(left)) return { amount: amount(right), name: left }
  }
  return { name: label(text) }
}

function expenseDetails(text) {
  const value = text.replace(/\btoday\b/gi, '').trim()
  const [left, right] = value.split(/\s+(?:on|for|cost|was)\s+/i)
  if (right && (amount(left) || /\d/.test(left))) return { amount: amount(left), description: label(right) }
  if (right) return { description: label(left), amount: amount(right) }
  const parsed = namedAmount(value)
  return { description: parsed.name, amount: parsed.amount }
}

const unknownName = 'Name unknown'
const genericNames = ['a customer', 'customer', 'someone', 'a person', 'the customer']
const unknownAnswers = ['unknown', 'name unknown', "i don't know", "i don't know the name", "i don't know their name", "i don't know her name", "i don't know his name"]

function customerName(value) {
  const answer = value.toLowerCase().replaceAll('’', "'")
  if (genericNames.includes(answer)) return null
  if (unknownAnswers.includes(answer)) return unknownName
  return label(value)
}

function paymentPurpose(value) {
  const phrase = value.toLowerCase()
  if (/\b(or|maybe|not|unsure|unclear|other)\b/.test(phrase)) return 'unclear'
  if (/\b(advance|prepayment)\b/.test(phrase)) return 'advance'
  if (/\b(udhaar|earlier unpaid sale|previous unpaid sale|repayment|old debt|still owed)\b/.test(phrase)) return 'earlier'
  if (/\bnew sale\b/.test(phrase)) return 'newSale'
}

function paymentDetails(text, state) {
  const { step, details } = state
  const answer = text.toLowerCase()
  if (step === 'owed') {
    if (answer === 'yes') return { paymentStatus: 'earlier' }
    if (answer === 'no') return { paymentStatus: 'unclear' }
  }
  const fields = {}
  const payer = text.match(/^([a-z' -]+?) paid(?: me)?(?:\s+|$)/i)
  if (payer) {
    fields.customer = customerName(payer[1])
    text = text.slice(payer[0].length)
  }
  const [firstPart, purposePart] = text.split(/\s+(?:for|as)\s+(.+)/i)
  const first = firstPart.replace(/\btoday\b/gi, '').trim()
  let purpose = purposePart
  if (payer && /^for /i.test(text)) {
    purpose = text.slice(4)
  } else if (payer || amount(first)) {
    fields.amount = amount(first)
  } else if (/^for /i.test(text)) {
    purpose = text.slice(4)
  } else if (!details.customer || !details.amount || step === 'details') {
    const parsed = namedAmount(first)
    if (parsed.amount) fields.amount = parsed.amount
    if (parsed.name && (!details.customer || parsed.amount) && !paymentPurpose(first)) {
      fields.customer = customerName(parsed.name)
    }
    if (unknownAnswers.includes(first.toLowerCase().replaceAll('’', "'"))) fields.customer = unknownName
    if (!parsed.amount && paymentPurpose(first)) purpose = text
  } else {
    purpose = text
  }

  if (purpose) {
    const classification = paymentPurpose(purpose)
    if (classification) fields.paymentStatus = classification
    if (!details.description && classification !== 'unclear' && /[a-z]/i.test(purpose) && !/^(yes|no|unknown|i don't know)$/i.test(purpose)) {
      fields.description = purpose
    }
    if (classification === 'unclear' && !details.description && !/^(other|unclear|other or unclear|unsure)$/i.test(purpose)) {
      fields.description = purpose
    }
  }
  return fields
}

function newSaleDetails(text, state) {
  // The receipt is already known. A sale total is a different amount.
  if (state.step === 'saleTotal') {
    const total = amount(text.replace(/^(?:for|the total was|the total is|total)\s+/i, ''))
    if (total) return { saleTotal: total }
  }
  const fields = saleDetails(text.replace(/^i sold\s+/i, ''))
  if (state.step !== 'product' && !fields.quantity && !fields.amount) delete fields.product
  const result = { product: fields.product, quantity: fields.quantity, saleTotal: fields.amount }
  if (state.step === 'quantity' && /^[1-9]\d*$/.test(text) && Number.isSafeInteger(Number(text))) {
    result.quantity = Number(text)
  }
  return result
}

function status(type, text = '') {
  const answer = text.toLowerCase().replaceAll('’', "'")
  if (type === 'sale') {
    if (/^(i received (the full amount|it all)|paid in full|fully paid|full|paid|full amount|full payment)$/.test(answer)) return 'full'
    if (/^(they'll pay me later|they will pay later|later|unpaid|not paid( yet)?|on credit|pay later)$/.test(answer)) return 'later'
    if (/^(i received part of it|partial( payment)?|partially paid|part paid|some payment is still pending)$/.test(answer)) return 'partial'
  }
  if (type === 'expense') {
    if (/^(yes|paid|paid in full|fully paid|full payment|already paid|i paid|i('ve)? paid it|i already paid|yes i paid it)$/.test(answer)) return 'paid'
    if (/^(no|unpaid|not yet|not paid( yet)?|i haven't paid it( yet)?|i'll pay later)$/.test(answer)) return 'unpaid'
  }
}

function next(type, details) {
  function ask(step, text, options = []) {
    return { state: { type, details, step, ready: step === 'review' }, text, options }
  }
  const { product, quantity, amount: total, description, customer, paymentStatus, received } = details
  if (type === 'sale') {
    if (!product && !quantity && !total) return ask('details', "That's lovely to hear! What did you sell today, and how much did you sell it for?")
    if (!product) return ask('product', 'What product did you sell?')
    if (!quantity) return ask('quantity', 'How many did you sell? Please give one whole number.')
    if (!total) return ask('amount', 'What was the total sale amount for all of them?')
    if (!paymentStatus) return ask('status', 'Did you receive the ₹' + total + ', or will your customer pay you later?', choices.sale)
    if (paymentStatus === 'partial' && !received) return ask('received', 'How much of the ₹' + total + ' did you receive?')
  }
  if (type === 'expense') {
    if (!description && !total) return ask('details', 'What did you spend money on, and how much did it cost?')
    if (!description) return ask('description', 'What was the expense for?')
    if (!total) return ask('amount', 'How much did it cost?')
    if (!paymentStatus) return ask('status', 'Have you already paid for this expense?', choices.expense)
  }
  if (type === 'payment') {
    if (!customer && !total) return ask('details', 'Who paid you, and how much did you receive?')
    if (!customer) return ask('customer', 'Could you tell me who paid you?', [unknownName])
    if (!total) return ask('amount', 'Could you tell me how much you received?')
    if (paymentStatus === 'unclear') {
      return ask('purpose', 'The purpose is still unclear. Was this for an earlier unpaid sale, an advance or a new sale?', choices.payment.slice(0, 3))
    }
    if (!description) {
      const question = customer === unknownName ? 'What was this payment for?' : "What was " + customer + "'s payment for?"
      return ask('status', question, choices.payment)
    }
    if (!paymentStatus && /\b(last|earlier|previous|bought|yesterday)\b/i.test(description)) {
      const who = description.match(/\b(she|he|they)\b/i)?.[0].toLowerCase() ?? 'the customer'
      return ask('owed', 'Was this payment towards money ' + who + ' still owed you?', ['Yes', 'No'])
    }
    if (!paymentStatus) return ask('purpose', 'Which of these best describes the payment?', choices.payment)
    if (paymentStatus === 'newSale') {
      if (!details.saleTotal && details.partialReceipt) {
        return ask('saleTotal', 'What was the total sale amount, including the ₹' + total + ' already received?')
      }
      if (!details.saleTotal) {
        const payer = customer === unknownName ? 'the customer' : customer
        return ask('saleTotal', 'Did ' + payer + ' pay the full amount, or is some payment still pending?', choices.newSale)
      }
      if (!product) return ask('product', 'What did you sell, and how many?')
      if (!quantity) return ask('quantity', 'How many did you sell?')
    }
  }
  return ask('review', review)
}

// Normalize supported introductions on every turn, including clarification turns.
function introduction(text) {
  if (/^i sold\b/i.test(text)) return { type: 'sale', text: text.replace(/^i sold\s*/i, '') }
  if (/^i spent\b/i.test(text)) {
    return { type: 'expense', text: text.replace(/^i spent\s*/i, '').replace(/^money on (my business)?/i, '').trim() }
  }
  if (/^[a-z' -]+? paid\b/i.test(text) && !status('expense', text) && !status('sale', text)) {
    return { type: 'payment', text }
  }
  return { text }
}

function extractFields(type, text, step) {
  // Keep options containing commas intact. Split only a recognized answer suffix.
  const chunks = status(type, text) ? [text] : text.split(/\s*(?:,(?!\d)|(?<!\brs)\. | and )\s*/i)
  const last = chunks.at(-1)
  const paymentStatus = status(type, last)
  const hasReceipt = type === 'sale' && /^i received (?:\d|₹|rs|inr)/i.test(last)
  if (paymentStatus || hasReceipt) text = chunks.slice(0, -1).join(' and ')

  const fields = type === 'sale' ? saleDetails(text) : expenseDetails(text)
  if (paymentStatus) fields.paymentStatus = paymentStatus
  if (hasReceipt) fields.received = amount(last.replace(/^i received /i, ''))

  // Only the current question can disambiguate a bare sale number.
  if (step === 'quantity' && /^[1-9]\d*$/.test(text) && Number.isSafeInteger(Number(text))) {
    fields.quantity = Number(text)
  }
  if (step === 'amount') {
    const total = amount(text.replace(/^(?:for|it cost|the total was|i received)\s+/i, ''))
    if (total) fields.amount = total
  }
  if (step === 'received' && amount(text)) {
    delete fields.amount
    fields.received = amount(text)
  }
  // Bare labels belong only in a name/description question. Still accept complete sentences.
  if (['amount', 'quantity', 'received', 'status'].includes(step) && !fields.quantity && !fields.amount) {
    delete fields.product
    delete fields.description
  }
  return fields
}

const fieldNames = {
  amount: 'total amount', quantity: 'quantity', product: 'product',
  description: 'expense description', customer: 'customer name',
  saleTotal: 'sale total', paymentStatus: 'payment status', received: 'amount received',
}

function displayValue(key, value) {
  return ['amount', 'saleTotal', 'received'].includes(key) ? '₹' + value : String(value)
}

function clarify(type, details, conflicts) {
  const { key, proposed } = conflicts[0]
  const options = [details[key], proposed].map(value => displayValue(key, value))
  return {
    state: { type, details, conflicts, step: 'conflict', ready: false },
    text: 'I heard two different values for the ' + fieldNames[key] + '. Which should I use: ' + options.join(' or ') + '?',
    options,
  }
}

function advance(type, details, conflicts) {
  if (conflicts.length) return clarify(type, details, conflicts)
  if (type === 'payment' && details.paymentStatus === 'newSale' && details.saleTotal) {
    if (details.saleTotal < details.amount || (details.partialReceipt && details.saleTotal === details.amount)) {
      delete details.saleTotal
      const question = next(type, details)
      const hint = details.partialReceipt ? 'For a partial payment, the total must be higher than the amount received.' : 'The sale total needs to cover the amount received.'
      return { ...question, text: hint + ' ' + question.text }
    }
    delete details.partialReceipt
  }
  if (type === 'sale' && details.received && details.amount) {
    const { received, amount: total, paymentStatus } = details
    if (received > total || (paymentStatus === 'partial' && received === total)) {
      delete details.received
      const question = next(type, details)
      const hint = paymentStatus === 'partial'
        ? 'For a partial payment, please enter an amount above zero and below ₹' + total + '.'
        : 'The amount received cannot exceed ₹' + total + '.'
      return { ...question, text: hint + ' ' + question.text }
    }
    const implied = received === total ? 'full' : 'partial'
    if (paymentStatus && paymentStatus !== implied) {
      return clarify(type, details, [{ key: 'paymentStatus', proposed: implied }])
    }
    details.paymentStatus = implied
  }
  return next(type, details)
}

export function respond(state, input) {
  const message = input.trim().replace(/[.!]+$/, '').replace(/\s+/g, ' ')
  if (state.ready) {
    return { state, text: 'Use “Edit details” on the review card above to make changes. Your details are unchanged.' }
  }
  const details = { ...state.details }
  if (state.step === 'conflict') {
    const [conflict, ...remaining] = state.conflicts
    const { key, proposed } = conflict
    const answer = ['amount', 'saleTotal', 'received'].includes(key) ? amount(message) : message.toLowerCase()
    const selected = [details[key], proposed].find(value => String(value).toLowerCase() === String(answer))
    if (selected === undefined) return clarify(state.type, details, state.conflicts)
    details[key] = selected
    if (key === 'paymentStatus' && selected !== 'partial') delete details.received
    return advance(state.type, details, remaining)
  }

  const intro = introduction(message)
  const type = state.type ?? intro.type
  if (!type) return { state, text: fallback }
  const newSale = type === 'payment' && details.paymentStatus === 'newSale' &&
    ['product', 'quantity', 'saleTotal'].includes(state.step)
  if (intro.type && intro.type !== type && !(newSale && intro.type === 'sale')) {
    const current = next(type, details)
    return { ...current, text: 'That sounds like a different transaction. Please start a new conversation for it. ' + current.text }
  }

  let fields
  const paymentAnswer = status('sale', message)
  if (newSale && paymentAnswer) {
    if (!details.saleTotal) {
      if (paymentAnswer === 'partial') details.partialReceipt = true
      if (paymentAnswer === 'full' && !details.partialReceipt) details.saleTotal = details.amount
    }
    return advance(type, details, [])
  }
  // A payment status alone does not tell us what a customer's payment was for.
  const expenseAnswer = state.step !== 'owed' && status('expense', message)
  if (type === 'payment' && (paymentAnswer || expenseAnswer)) {
    return next(type, details)
  }
  if (type === 'expense' && paymentAnswer === 'partial') {
    const question = next(type, details)
    return { ...question, text: 'This demo only supports fully paid or unpaid expenses. ' + question.text }
  }
  if (newSale && intro.type !== 'payment') {
    fields = newSaleDetails(intro.text, state)
  } else if (type === 'payment') {
    fields = paymentDetails(intro.text, state)
    if (fields.paymentStatus === 'newSale') {
      const description = details.description ?? fields.description ?? ''
      const item = saleDetails(description.replace(/^(?:a )?new sale (?:of|for) /i, ''))
      if (item.quantity && item.product) {
        fields.product = item.product
        fields.quantity = item.quantity
        fields.saleTotal = item.amount
      }
    }
  } else {
    fields = extractFields(type, intro.text, state.step)
  }
  const conflicts = []
  for (const [key, value] of Object.entries(fields)) {
    if (!value) continue
    if (details[key] === undefined || (key === 'paymentStatus' && details[key] === 'unclear')) details[key] = value
    else if (String(details[key]).toLowerCase() !== String(value).toLowerCase()) {
      conflicts.push({ key, proposed: value })
    }
  }
  return advance(type, details, conflicts)
}
