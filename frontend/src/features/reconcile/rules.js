import { nextQuestion, partialNotice, isPartial, validAnswer } from '../understand/clarifications.js'
import { formatDecimal } from '../business/format.js'
import { settlement } from '../understand/payments.js'

export const validCount = text => typeof text === 'string' && /^\d{1,15}(\.\d{1,3})?$/.test(text)
export const zero = value => typeof value === 'string' && /^-?0+(\.0+)?$/.test(value)
export const magnitude = value => value?.replace(/^-/, '')
export const direction = value => value == null ? 'unknown' : zero(value) ? 'matching' : value.startsWith('-') ? 'missing' : 'additional'

export const starters = {
  production: 'I produced', stock_received: 'I received stock', sale: 'I sold',
  gift: 'I gave away', damage: 'I had damage to',
}

export function choicesFor(review) {
  return direction(review.discrepancy.value) === 'missing'
    ? ['sale', 'gift', 'damage'] : ['production', 'stock_received']
}

// Only intercept a whole starter. Preserve quantities, dates and other context for extraction.
export function starterKind(text) {
  const value = text.normalize('NFKC').trim().replace(/[.!?।]+$/u, '').trim().replace(/\s+/gu, ' ').toLowerCase()
  const variants = {
    production: ['i made', 'produced', 'मैंने बनाया', 'నేను తయారు చేశాను', 'నేను తయారు చేసినవి', 'ನಾನು ತಯಾರಿಸಿದೆ', 'ನಾನು ತಯಾರಿಸಿದ್ದು'],
    stock_received: ['received stock', 'stock received', 'मुझे माल मिला', 'నాకు సరుకు అందింది', 'ನನಗೆ ಸರಕು ಬಂತು'],
    sale: ['sold', 'मैंने बेचा', 'నేను అమ్మాను', 'నేను అమ్మినవి', 'ನಾನು ಮಾರಿದೆ', 'ನಾನು ಮಾರಿದ್ದು'],
    gift: ['i gifted', 'i gave', 'मैंने उपहार में दिया', 'నేను బహుమతిగా ఇచ్చాను', 'నేను బహుమతిగా ఇచ్చినవి', 'ನಾನು ಕೊಟ್ಟೆ', 'ನಾನು ಕೊಟ್ಟದ್ದು'],
    damage: ['i damaged', 'damaged', 'मेरा माल खराब हुआ', 'దెబ్బతిన్న సరుకు', 'ಹಾಳಾದದ್ದು'],
  }
  return Object.keys(starters).find(kind => starters[kind].toLowerCase() === value ||
    variants[kind].some(phrase => phrase.normalize('NFKC') === value))
}

// Compare exact thousandths without rounding the largest supported counts.
export function exceedsGap(quantity, review) {
  function units(text) {
    const [whole, fraction = ''] = text.split('.')
    return BigInt(whole + fraction.padEnd(3, '0'))
  }
  const gap = magnitude(review.discrepancy.value)
  return validCount(gap) && units(quantity) > units(gap)
}

export const countDay = review => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' })
  .format(new Date(review.observation.observed_at))

export function guideField(guide, review) {
  if (!guide.quantity) return 'quantity'
  if (guide.kind === 'sale') {
    if (guide.amount == null) return 'amount'
    if (!guide.event_type) return 'event_type'
    if (guide.event_type === 'partial' && !guide.received) return 'received'
  }
  if (!guide.occurred_at) return 'occurred_at'
  if (guide.occurred_at === countDay(review)) return 'time'
  return 'ready'
}

export function progress(review) {
  const gap = review.discrepancy.value
  const done = review.explained_discrepancy.value
  const left = review.unresolved_discrepancy.value
  if ([gap, done, left].some(value => !validCount(magnitude(value)))) return 'unknown'
  if ((!zero(left) && direction(left) !== direction(gap)) ||
      (!zero(done) && direction(done) !== direction(gap))) return 'inconsistent'
  if (zero(left)) return gap === done || (zero(gap) && zero(done)) ? 'complete' : 'inconsistent'
  return zero(done) ? 'unexplained' : 'partial'
}

export function question(item) {
  const { draft, batch } = item
  return nextQuestion({ ...batch, drafts: [draft] }, draft.id)
}

export function problem(item, review) {
  const { draft, batch, partial } = item
  const { fields: f, status, business_id } = draft
  const { observation } = review
  if (!batch || status !== 'pending' || business_id !== observation.business_id ||
      draft.utterance_id !== batch.utterance_id) return 'This draft is unavailable for this check.'
  if (partial || isPartial(draft, batch.original_sales[draft.id])) return partialNotice
  if (f.received != null && settlement(f)?.type !== f.event_type) return partialNotice
  if (f.order_id || f.reverses_id || f.related_event_id) return 'Linked activities need a separate review.'
  if (f.product_id && f.product_id !== observation.product_id) return 'This product does not match the count.'
  const type = f.event_type
  const allowed = direction(review.discrepancy.value) === 'missing'
    ? ['cash_sale', 'credit_sale', 'gift', 'damage'] : ['production', 'stock_received']
  if (type && !allowed.includes(type)) return 'This activity cannot explain this stock difference.'
  const ask = question(item)
  if (ask) return ask.text
  if (!type || !f.product_id || !validAnswer('quantity', f.quantity)) return 'Check the product and quantity.'
  if (type.endsWith('_sale') ? !validAnswer('amount', f.amount) : f.amount != null) return 'Check the sale amount or activity type.'
  const date = f.occurred_at
  if (!date) return 'An activity date is required.'
  if (date.includes('T')) {
    if (!(Date.parse(date) <= Date.parse(observation.observed_at))) return 'This activity must be before the count.'
  } else {
    const day = new Intl.DateTimeFormat('sv-SE', {
      timeZone: draft.activity_context?.timezone || 'Asia/Kolkata',
    }).format(new Date(observation.observed_at))
    if (date === day) return 'Enter the exact activity time for the day of the count.'
    if (date > day || !validAnswer('occurred_at', date)) return 'Check the activity date. It must be before the count.'
  }
}

export function canReview(state) {
  const { review, items, dirty, stale, recover, source } = state
  return Boolean(review?.confirmation_status === 'pending' && !state.guide && !dirty && !stale && !recover && !source && !state.editor &&
    progress(review) === 'complete' && items.length === review.draft_ids.length &&
    items.every(item => review.draft_ids.includes(item.draft.id) && !problem(item, review)))
}

// Present each proposed sale separately. No projected balances or price inference.
export function effect(items, type) {
  const amounts = items.flatMap(({ draft: { fields } }) => {
    const payment = settlement(fields)
    if (payment?.partial) return [type === 'cash_sale' ? fields.received : payment.due]
    return fields.event_type === type ? [fields.amount] : []
  })
  if (amounts.some(amount => !validAnswer('amount', amount))) return 'Unavailable'
  return amounts.map(amount => '+' + formatDecimal(amount, true)).join(' · ') || 'Unchanged'
}
