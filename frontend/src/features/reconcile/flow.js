import { reconcileApi } from '../../services/reconcile.js'
import { sameFields } from '../understand/review.js'
import { validAnswer } from '../understand/clarifications.js'
import { canReview, choicesFor, countDay, exceedsGap, guideField, problem, starterKind, validCount } from './rules.js'
import { settlement } from '../understand/payments.js'

const errors = {
  pending_check: 'Resume the existing stock check.',
  invalid_receipt: 'The payment amounts don’t match. Check the total and how much you received.',
  ambiguous_activity_time: 'A date alone cannot show whether an activity came before this count. Use its exact time or count on another day.',
  stale_reconciliation: 'Stock has changed. Cancel this check and take a new count.',
  reserved_draft: 'Another check has reserved a draft. Remove it from this selection or release it there.',
  overshoot: 'These explanations exceed the difference. Check the quantities or remove an activity.',
  wrong_direction: 'The activity goes in the opposite direction to this difference.',
  wrong_product: 'Choose the product you counted.',
  changed_proposal: 'An explanation changed. Check the details and save the full selection again.',
  late_event: 'Use an activity that happened before the count.',
  inactive_product: 'The product has changed. Check the registered product before counting again.',
  key_conflict: 'This request conflicts with an earlier check. Refresh and review before continuing.',
}
const initial = () => ({ step: 1, items: [], removed: [], count: '', text: '', busy: '', error: '', editor: null,
  replacement: null, guide: null, answerText: '' })
const idsOf = items => items.map(item => item.draft.id)
const sameIds = (a, b) => a.length === b.length && a.every(id => b.includes(id))
const changed = () => Object.assign(new Error(), { code: 'changed_proposal' })

function updated(item, draft) {
  // An answered question can be retired. Keep original evidence and sale details.
  const batch = item.batch
  if (!batch || draft.missing_fields.length || draft.contradictions.length) return { ...item, draft }
  return { ...item, draft, batch: { ...batch, clarifications: batch.clarifications.filter(help =>
    help.draft_id !== draft.id || help.action === 'cancel_and_replace') } }
}

// Owned by one authenticated App session. Navigating away does not release drafts.
export function createCheck(business, api = reconcileApi) {
  let state = initial()
  let active
  let confirmation
  const listeners = new Set()
  function update(changes) {
    state = { ...state, ...changes }
    listeners.forEach(listener => listener())
  }

  async function sync(signal) {
    const previous = state.review
    const review = await api.read(previous.id, signal)
    signal.throwIfAborted()
    if (review.id !== previous.id || review.observation.product_id !== state.product.id) throw changed()
    if (review.confirmation_status === 'confirmed') {
      business.invalidate()
      update({ review, step: 4, recover: false, error: '', source: null })
      return
    }
    if (review.confirmation_status === 'cancelled') {
      business.invalidate()
      update({ ...initial(), review: null, intent: null, source: null, stale: false, recover: false,
        dirty: false, notice: 'Check cancelled. Reservations released.' })
      return
    }
    if (review.stale || state.stale) {
      update({ review, step: 2, stale: true, recover: false, editor: null, notice: '' })
      return true
    }
    const existing = [...state.items, ...state.removed]
    const ids = [...new Set([...review.draft_ids, ...idsOf(state.items)])]
    const items = await Promise.all(ids.map(async id => {
      const draft = await api.getDraft(id, { signal })
      if (draft.id !== id || draft.business_id !== review.observation.business_id) throw changed()
      const item = existing.find(entry => entry.draft.id === id)
      if (item?.batch) return updated(item, draft)
      // A linked draft already exists, so Understand returns the persisted
      // extraction with its original sale evidence, without a new message.
      if (!draft.utterance_id || !review.draft_ids.includes(id)) return { draft }
      const batch = await api.understandUtterance(draft.utterance_id, { signal })
      const saved = batch.drafts.find(row => row.id === id)
      if (batch.utterance_id !== draft.utterance_id || !saved ||
          saved.business_id !== draft.business_id || !sameFields(saved.fields, draft.fields)) throw changed()
      return { draft, batch }
    }))
    signal.throwIfAborted()
    const different = !sameIds(previous.draft_ids, review.draft_ids) ||
      items.some(item => !sameFields(item.draft.fields, state.items.find(i => i.draft.id === item.draft.id)?.draft.fields))
    update({ review, items, removed: state.removed.filter(i => !ids.includes(i.draft.id)),
      ...(different ? { notice: errors.changed_proposal, editor: null } : {}),
      recover: false, dirty: state.dirty || different, step: different ? 2 : state.step })
    return different
  }

  async function run(label, work) {
    if (active) return
    active = new AbortController()
    const { signal } = active
    update({ busy: label, error: '', notice: '' })
    try {
      await work(signal)
    } catch (error) {
      if (signal.aborted || [401, 403].includes(error.status) || error.code === 'stale_session') return
      const extract = label === 'Reading your explanation'
      if (error.code === 'stale_reconciliation' && state.review) {
        update({ step: 2, stale: true, recover: false, error: '' })
        return
      }
      const uncertain = !error.status || error.status >= 500
      if (state.intent && !uncertain) update({ intent: null })
      const message = errors[error.code] || (extract
        ? state.source ? 'I couldn’t read the result for your message. Please try again.'
          : uncertain ? 'I couldn’t verify whether the message was saved. Sending it again may duplicate it.'
            : 'I couldn’t save your message. Check the text and try again.'
        : state.intent ? 'The count may have been saved. Retry this same count to check.'
          : error.status === 422 ? 'Check the quantities, times and activity details before trying again.'
            : 'I couldn’t verify this request. Check your connection and review the latest details.')
      const retry = error.status === 429 ? 'Please wait before trying again.'
        : !error.status ? 'Check your connection and retry this message.'
          : error.status >= 500 ? 'The service is unavailable. Retry this message in a moment.' : message
      update({ error: extract && state.source ? retry : message })
      if (state.review?.confirmation_status === 'pending' && !extract) {
        update({ step: 2, recover: true,
          dirty: state.dirty || error.code === 'changed_proposal' })
        try {
          await sync(signal)
          if (!signal.aborted && state.review?.confirmation_status === 'pending' && label === 'Confirming corrections') {
            update({ error: errors[error.code] || 'This check is still pending. Review the details before trying again.' })
          }
        } catch {
          if (!signal.aborted) update({ error: 'The latest status is unavailable. Refresh the check before continuing.' })
        }
      }
    } finally {
      if (!signal.aborted) {
        active = null
        update({ busy: '' })
      }
    }
  }

  async function replace(items, signal, removeId) {
    const { review } = state
    const ids = idsOf(items)
    // Check both the reservation set and the actual fields before replacing
    // a selection. The API has no revision token for concurrent editors.
    const different = await sync(signal)
    signal.throwIfAborted()
    if (different || state.review?.confirmation_status !== 'pending') return
    const saved = await api.replace(review.id, ids, signal)
    signal.throwIfAborted()
    if (saved.id !== review.id || !sameIds(saved.draft_ids, ids)) throw changed()
    update({ review: saved, dirty: false })
    if (removeId) detach(removeId)
    await sync(signal)
  }

  function detach(id) {
    const item = state.items.find(i => i.draft.id === id)
    update({ items: state.items.filter(i => i !== item), removed: [...state.removed, item] })
  }

  function editable() {
    return !active && !state.recover && !state.stale && state.step === 2 && state.review?.confirmation_status === 'pending'
  }

  const check = {
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener) },
    snapshot: () => state,
    clear() {
      active?.abort()
      active = confirmation = undefined
      state = initial()
    },
    input(changes) {
      if (!active) update(changes)
    },
    editFailedMessage() {
      if (!editable() || !state.source) return
      update({ replacement: { text: state.text, source: state.source }, source: null, error: '' })
    },
    start() {
      if (state.review || active) return
      return run('Checking registered product', async signal => {
        const { product } = await business.setup()
        signal.throwIfAborted()
        if (!product?.is_active) throw new Error()
        update({ product })
      })
    },
    resume(review, product) {
      if (active || state.intent || state.review?.confirmation_status === 'pending' ||
          review.confirmation_status !== 'pending' || review.observation.product_id !== product.id) return
      confirmation = undefined
      state = initial()
      update({ review, product, step: 2, recover: true })
      return run('Refreshing check', sync)
    },
    observe(requireNew = false, countedAfterVersion) {
      if (active || state.review || !validCount(state.count) || !state.product) return
      const intent = state.intent ?? {
        ...(countedAfterVersion != null && { counted_after_version: countedAfterVersion }),
        ...(requireNew === true && { require_new_check: true }),
        idempotency_key: crypto.randomUUID(),
        observation: { product_id: state.product.id, quantity: state.count, observed_at: new Date().toISOString() },
      }
      update({ intent })
      return run('Checking stock', async signal => {
        const review = await api.observe(intent, signal)
        signal.throwIfAborted()
        if (!review.id || review.observation.product_id !== state.product.id) throw changed()
        update({ review, step: 2, intent: null, stale: Boolean(review.stale) })
        if (review.draft_ids.length || review.confirmation_status !== 'pending') await sync(signal)
      })
    },
    guide(kind, text) {
      if (!editable() || state.source || state.guide) return
      if (!choicesFor(state.review).includes(kind)) return update({ error: errors.wrong_direction })
      update({ guide: { kind, text }, answerText: '', error: '', notice: '' })
    },
    answerGuide(field, value, locale) {
      const { guide, review } = state
      if (!editable() || !guide || state.source || field !== guideField(guide, review) || field === 'ready') return
      const next = { ...guide, [field]: value }
      if (field === 'time') {
        if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) return
        next.occurred_at = guide.occurred_at + 'T' + value + ':00+05:30'
        if (Date.parse(next.occurred_at) > Date.parse(review.observation.observed_at)) {
          return update({ error: errors.late_event })
        }
      } else if (!(field === 'event_type' && value === 'partial') && !validAnswer(field, value)) return
      if (field === 'quantity' && exceedsGap(value, review)) return update({ error: errors.overshoot })
      if (field === 'occurred_at' && value > countDay(review)) return update({ error: errors.late_event })
      if (field === 'received' && !settlement(next)?.partial) return update({ error: errors.invalid_receipt })
      update({ guide: next, answerText: '', error: '' })
      if (guideField(next, review) === 'ready') return check.extract(locale)
    },
    extract(locale) {
      const { guide, product, review } = state
      if (!editable() || (!guide && !state.source && !state.text.trim())) return
      if (guide && guideField(guide, review) !== 'ready') return
      const kind = !guide && !state.source && starterKind(state.text)
      if (kind) return check.guide(kind, state.text)
      return run('Reading your explanation', async signal => {
        // An unchanged edit is a retry, including after switching languages.
        if (!guide && !state.source && state.replacement?.text.trim() === state.text.trim()) {
          update({ source: state.replacement.source })
        }
        if (!state.source) {
          const source = await api.createUtterance(guide?.text ?? state.text, locale, { signal })
          signal.throwIfAborted()
          if (!source.id) throw new Error()
          update({ source })
        }
        let batch
        if (guide) {
          const { quantity, amount, received, occurred_at, event_type, kind } = guide
          const fields = { product_id: product.id, quantity, occurred_at, amount, received,
            event_type: event_type === 'partial' ? 'credit_sale' : event_type ?? kind }
          const draft = await api.guidedDraft(review.id, state.source.id, fields, signal)
          signal.throwIfAborted()
          batch = { utterance_id: state.source.id, drafts: [draft], original_sales: {}, clarifications: [], proposals: [] }
        } else {
          batch = await api.understandUtterance(state.source.id, { signal })
        }
        signal.throwIfAborted()
        if (batch.utterance_id !== state.source.id || !Array.isArray(batch.drafts)) throw new Error()
        const known = new Set(idsOf([...state.items, ...state.removed]))
        const added = []
        for (const draft of batch.drafts) {
          if (!draft.id || draft.status !== 'pending' || draft.utterance_id !== batch.utterance_id || known.has(draft.id)) continue
          known.add(draft.id)
          added.push({ draft, original: draft, batch, source: state.source })
        }
        update({ items: [...state.items, ...added], text: '', source: null, replacement: null, guide: null,
          notice: !added.length ? 'No new pending stock activities found. Try describing one activity at a time.'
            : batch.proposals.length ? 'Other suggested operations are separate and won’t be linked.' : 'Check the details before saving these explanations.' })
      })
    },
    edit(id, changes) {
      if (!editable()) return
      const item = state.items.find(i => i.draft.id === id)
      if (!item?.batch || item.draft.status !== 'pending') return
      const partial = changes.event_type === 'partial'
      if (partial) changes = { received: null }
      if (item.partial || !Object.keys(changes).length || Object.entries(changes).some(([key, value]) =>
        !partial && !validAnswer(key, value) && !(key === 'occurred_at' && value.includes('T') &&
          Date.parse(value) <= Date.parse(state.review.observation.observed_at)))) {
        update({ error: 'Check the date, time and quantities. Activities must precede the count.' })
        return
      }
      return run('Updating explanation', async signal => {
        const linked = state.review.draft_ids.includes(id)
        if (linked) update({ dirty: true })
        const draft = await api.patchDraft(id, changes, { signal })
        signal.throwIfAborted()
        if (draft.id !== id) throw changed()
        update({ items: state.items.map(i => i === item ? updated(item, draft) : i) })
        if (linked) {
          const selected = state.items.filter(i => state.review.draft_ids.includes(i.draft.id))
          if (selected.every(i => !problem(i, state.review))) await replace(selected, signal)
        }
      })
    },
    async saveAndReview() {
      if (!editable()) return
      await check.save()
      if (!state.error && canReview(state)) await check.review()
    },
    save() {
      if (!editable() || state.editor || state.source || state.guide || !state.items.length || state.items.some(i => problem(i, state.review))) return
      return run('Saving explanations', signal => replace(state.items, signal))
    },
    remove(id) {
      if (!editable() || !idsOf(state.items).includes(id)) return
      if (!state.review.draft_ids.includes(id)) return detach(id)
      const others = state.items.filter(i => i.draft.id !== id && state.review.draft_ids.includes(i.draft.id))
      return run('Releasing explanation', signal => replace(others, signal, id))
    },
    restore(item) {
      if (editable() && state.removed.includes(item)) update({
        removed: state.removed.filter(i => i !== item), items: [...state.items, item],
      })
    },
    refresh: () => run('Refreshing check', sync),
    review() {
      if (!editable() || !canReview(state)) return
      return run('Checking explanations', async signal => {
        await sync(signal)
        signal.throwIfAborted()
        if (canReview(state)) update({ step: 3 })
      })
    },
    confirm() {
      if (active || state.step !== 3 || !canReview(state)) return
      return run('Confirming corrections', async signal => {
        const different = await sync(signal)
        signal.throwIfAborted()
        if (different || !canReview(state)) return
        const { review } = state
        const signature = JSON.stringify([review.id, state.items.map(i => [i.draft.id, i.draft.fields])])
        if (confirmation?.signature !== signature) confirmation = {
          signature, body: { draft_ids: [...review.draft_ids], idempotency_key: crypto.randomUUID() },
        }
        business.invalidate()
        const result = await api.confirm(review.id, confirmation.body, signal)
        signal.throwIfAborted()
        if (result.id !== review.id || result.confirmation_status !== 'confirmed' ||
            !sameIds(review.draft_ids, result.draft_ids)) throw changed()
        business.invalidate()
        update({ review: result, step: 4 })
      })
    },
    cancel() {
      if (active || state.review?.confirmation_status !== 'pending') return
      return run('Cancelling check', async signal => {
        await api.cancel(state.review.id, signal)
        signal.throwIfAborted()
        await sync(signal)
      })
    },
    another() {
      if (active || state.step !== 4) return
      const product = state.product
      state = initial()
      update({ product })
    },
  }
  return check
}
