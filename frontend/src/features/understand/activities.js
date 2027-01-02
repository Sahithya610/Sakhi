import { activities, isPartial, separateWorkflow } from './clarifications.js'
import { settlement } from './payments.js'

const otherTypes = {
  order_acceptance: 'Order acceptance', advance: 'Customer advance',
  reversal: 'Reversal', customer_return: 'Customer return',
}

export const proposalLabels = {
  stock_observation: 'Stock check · Reconcile',
  order_check: 'Order check · Decide',
  order_reassessment: 'Order reassessment · Decide',
  order_acceptance: 'Order acceptance', advance: 'Customer advance',
  cash_query: 'Cash summary', balance_query: 'Balance summary',
  inventory_query: 'Inventory summary', records: 'Business records',
  correction: 'Correction', draft_cancellation: 'Draft cancellation',
  reversal: 'Reversal', customer_return: 'Customer return',
}

export function activityStatus(batch, draft, correction) {
  if (draft.status === 'confirmed') return 'Already confirmed'
  if (draft.status === 'rejected') return 'Rejected'
  const help = batch.clarifications.find(item => item.draft_id === draft.id)
  if (correction?.partial || correction?.reserved || separateWorkflow(draft) || isPartial(draft, batch.original_sales[draft.id]) ||
      help?.action === 'cancel_and_replace') return 'Requires a separate workflow'
  if (batch.inventory?.[draft.id] && !batch.inventory[draft.id].review_id) return 'Needs information'
  if (draft.status !== 'pending' || !draft.fields || correction || help ||
      draft.missing_fields?.length || draft.contradictions?.length) return 'Needs information'
  return 'Ready for review'
}

export function activityDetails(batch, draft, products = [], t = text => text) {
  const { event_type: type, product_id: productId, quantity, amount } = draft.fields ?? {}
  const product = products.find(item => item.id === productId)
  const sale = batch.original_sales[draft.id]
  const label = settlement(draft.fields)?.partial ? 'Partially paid' : activities[type] ?? otherTypes[type] ?? (sale ? 'Sale' : 'Activity')
  const details = []
  if (product) details.push(product.name)
  else if (draft.extracted_product_name) details.push(t('Mentioned: ') + draft.extracted_product_name)
  if (quantity != null) details.push(product?.unit ? quantity + ' ' + product.unit : t('Quantity ') + quantity)
  if (amount != null) details.push('₹' + amount)
  return { label, details: details.join(' · ') }
}
