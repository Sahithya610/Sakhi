import { cancelDraft, confirmDraft, getDraft, getRecordedEvent, patchDraft, understandUtterance } from '../../services/understand.js'
import { sameFields } from './review.js'

function replaceDraft(batch, draft) {
  const readBacks = { ...batch.read_backs }
  delete readBacks[draft.id]
  return {
    ...batch,
    read_backs: readBacks,
    drafts: batch.drafts.map(item => item.id === draft.id ? draft : item),
    clarifications: batch.clarifications.filter(item => item.draft_id !== draft.id),
  }
}

function recorded(batch, draft, event) {
  if (!event?.id || event.draft_id !== draft.id || event.business_id !== draft.business_id ||
      event.reconciliation_id != null || event.event_type !== draft.fields.event_type ||
      !event.occurred_at || ['amount', 'product_id', 'quantity', 'received'].some(key => event[key] !== draft.fields[key])) {
    throw new Error('Unverified event')
  }
  return { batch: replaceDraft(batch, { ...draft, status: 'confirmed' }), event }
}

// A status check never repeats a write. A stored batch returns the latest
// clarification actions and the original extraction evidence.
export async function performReview(action, batch, draft, options) {
  const { id } = draft
  if (action.kind === 'confirm') {
    const event = await confirmDraft(id, action.intent.fields, action.intent.key, {
      ...options, stockReviewId: action.intent.stockReviewId, revision: action.intent.revision,
    })
    return recorded(batch, draft, event)
  }
  if (action.kind === 'reject') {
    const rejected = await cancelDraft(id, options)
    if (rejected?.id !== id || rejected.status !== 'rejected' ||
        (rejected.business_id && rejected.business_id !== draft.business_id) ||
        (rejected.utterance_id && rejected.utterance_id !== batch.utterance_id)) throw new Error('Unverified rejection')
    return { batch: replaceDraft(batch, rejected), rejected: true }
  }
  if (action.kind === 'edit') {
    const updated = await patchDraft(id, action.changes, options)
    if (updated?.id !== id || updated.status !== 'pending' || !updated.fields) throw new Error('Unverified edit')
  } else {
    const latest = await getDraft(id, options)
    if (latest?.id !== id || latest.business_id !== draft.business_id) throw new Error('Unknown draft')
    if (latest.status === 'confirmed') return recorded(batch, latest, await getRecordedEvent(id, options))
    if (latest.status === 'rejected') return { batch: replaceDraft(batch, latest), rejected: true }
    if (latest.status !== 'pending') throw new Error('Unknown status')
  }
  const fresh = await understandUtterance(batch.utterance_id, options)
  const current = fresh.drafts.find(item => item.id === id)
  if (fresh.utterance_id !== batch.utterance_id || !current?.fields ||
      batch.drafts.some(old => !fresh.drafts.some(item => item.id === old.id))) {
    throw new Error('Incomplete review')
  }
  if (current.status === 'confirmed') return recorded(fresh, current, await getRecordedEvent(id, options))
  if (current.status === 'rejected') return { batch: fresh, rejected: true }
  const retry = action.intent && action.intent.stockReviewId === fresh.inventory?.[id]?.review_id &&
    (action.intent.revision == null || action.intent.revision === current.corrections?.length) &&
    sameFields(current.fields, action.intent.fields)
  return { batch: fresh, retry: retry ? action.intent : undefined }
}

export function reviewFailure(error, action) {
  if (error.code === 'invalid_receipt') {
    return { error: 'The payment amounts don’t match. Check the total and how much you received.' }
  }
  if (error.code === 'opening_exists') {
    return { error: 'Stock is already recorded. Use Reconcile to check the total, or record new production.' }
  }
  if (action.kind === 'confirm' && error.status === 409 && error.code === 'insufficient_stock') {
    // The ledger rejected this write. Keep the review editable and require
    // a fresh, explicit confirmation after correcting the quantity or stock.
    return {
      insufficientStock: true, check: true,
      error: 'Not recorded. Check the current stock before reviewing this sale again.',
    }
  }
  if (error.code === 'historical_stock') {
    return { error: 'Stock changed after this sale. Check the date and reconcile those movements first.' }
  }
  if (error.code === 'reserved_draft') {
    return { reserved: true, error: 'This activity belongs to a reconciliation. Review it there as part of the full set.' }
  }
  if (action.kind === 'confirm' && error.status === 422) {
    return { error: 'Please check the date and amounts.' }
  }
  const stale = error.status === 409
  return {
    check: true,
    intent: stale ? undefined : action.intent,
    error: stale ? 'The details have changed. Please check again.'
      : error.status === 429 ? 'Please wait a moment and check again.'
        : 'I’m not sure this was saved. Please check before trying again.',
  }
}
