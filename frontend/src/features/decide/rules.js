import { validAnswer, activityDates } from '../understand/clarifications.js'

export const validMoney = value => validAnswer('amount', value)
export const validQuantity = value => validAnswer('quantity', value)
export const positive = value => validMoney(value) && /[1-9]/.test(value)

export function validDay(value) {
  const day = new Date(value + 'T00:00:00Z')
  return /^\d{4}-\d\d-\d\d$/.test(value) && value >= '0001-01-01' &&
    Number.isFinite(day.getTime()) && day.toISOString().slice(0, 10) === value
}

export function orderErrors(order) {
  const errors = {}
  if (!validQuantity(order.quantity)) errors.quantity = 'How many units? Enter a positive quantity with up to three decimal places.'
  if (!validMoney(order.unit_selling_price)) errors.unit_selling_price = 'What will you charge for one unit? Use up to two decimal places.'
  if (!validDay(order.deadline) || order.deadline < activityDates()[0]) errors.deadline = 'When is delivery due? Choose today or a later date.'
  return errors
}

export function profileErrors(profile) {
  const errors = {}
  if (!validQuantity(profile.batch_quantity)) errors.batch_quantity = 'How much do you make in one batch? Use a positive quantity.'
  if (!validMoney(profile.batch_material_cost)) errors.batch_material_cost = 'Enter the full material cost. Use zero only if materials are free.'
  if (profile.daily_capacity !== null && !validQuantity(profile.daily_capacity)) {
    errors.daily_capacity = 'Enter a positive daily quantity or choose unknown capacity.'
  }
  return errors
}

// The feasibility engine already accounts for earlier commitments, including
// production required for them when this order can use existing stock.
export function profileQuestions(result) {
  const codes = result?.reason_codes ?? []
  const profile = result?.inputs.profile
  const fields = []
  if (codes.includes('unknown_cost') || codes.includes('estimated_cost')) {
    if (!profile?.batch_quantity || profile.cost_estimated) fields.push('batch_quantity')
    if (profile?.batch_material_cost == null || profile.cost_estimated) fields.push('batch_material_cost')
  }
  if (result?.capacity_assessment === 'unknown' || codes.includes('estimated_capacity')) fields.push('daily_capacity')
  return fields
}

export function receiptErrors(receipt) {
  const errors = {}
  if (!positive(receipt.amount)) errors.amount = 'Enter a positive amount actually received, with up to two decimal places.'
  if (receipt.when) {
    const instant = receipt.when + ':00+05:30'
    if (!validDay(receipt.when.slice(0, 10)) || !(Date.parse(instant) <= Date.now())) {
      errors.when = 'Choose the actual receipt time in India, no later than now.'
    }
  }
  return errors
}

// A proposal is untrusted descriptive input. It never supplies a resource ID.
export function proposedOrder(proposal) {
  if (proposal?.intent !== 'order_check') return null
  return {
    quantity: validQuantity(proposal.quantity) ? proposal.quantity : '',
    unit_selling_price: validMoney(proposal.unit_price) ? proposal.unit_price : '',
    deadline: validDay(proposal.date_reference) ? proposal.date_reference : '',
  }
}

export function canAccept(result, acknowledged) {
  return result?.feasibility_status === 'feasible' ||
    (result?.feasibility_status === 'conditional' && acknowledged === true && result.conditions.length > 0)
}

export function sameDecimal(a, b) {
  function normalized(text) {
    const [whole, fraction = ''] = text.split('.')
    return whole.replace(/^0+(?=\d)/, '') + '.' + fraction.replace(/0+$/, '')
  }
  return [a, b].every(text => typeof text === 'string' && /^\d+(\.\d+)?$/.test(text)) &&
    normalized(a) === normalized(b)
}

export function checkedDecision(result, product, id, requested) {
  const terms = result?.inputs?.terms
  const profile = result?.inputs?.profile
  if (!result?.order_id || (id && result.order_id !== id) ||
    terms?.product_id !== product.id || (profile && profile.product_id !== product.id) ||
    !sameDecimal(terms.quantity, result.requested_quantity) || !validMoney(terms.unit_selling_price) ||
    !Number.isFinite(Date.parse(terms.deadline)) || !Array.isArray(result.conditions) ||
    !Array.isArray(result.alternatives) ||
    !['conditional', 'feasible', 'infeasible', 'unknown'].includes(result.feasibility_status)) {
    throw new Error('Unverified decision')
  }
  if (requested && (!sameDecimal(requested.quantity, terms.quantity) ||
    !sameDecimal(requested.unit_selling_price, terms.unit_selling_price) ||
    (validDay(requested.deadline) ? result.inputs.deadline_context?.original !== requested.deadline
      : Date.parse(terms.deadline) !== Date.parse(requested.deadline)))) throw new Error('Order terms changed')
  return result
}

export function fromDecision(result) {
  const { quantity, unit_selling_price } = result.inputs.terms
  const deadline = result.inputs.deadline_context?.original
  return { quantity, unit_selling_price, deadline: validDay(deadline) ? deadline : '' }
}
