import { decideApi } from '../../services/decide.js'
import { cashAmount } from '../onboarding/answers.js'
import { canAccept, checkedDecision, fromDecision, orderErrors, profileErrors, profileQuestions, proposedOrder, receiptErrors, sameDecimal } from './rules.js'

const blank = () => ({
  page: 'welcome', busy: '', error: '', notice: '', text: '', previous: [], revision: 0,
})
const messages = {
  stale_order: 'The original check has changed. Review the terms and make a fresh check before accepting.',
  cannot_accept: 'Resolve the conditions before accepting this order.',
  acknowledgement_required: 'Read and acknowledge the conditions before accepting.',
  inactive_product: 'The registered product has changed. Check your business setup.',
  order_closed: 'This order is no longer pending. Check its current status.',
  order_not_accepted: 'An accepted order is required before recording receipts.',
  excess_advance: 'This amount exceeds the unpaid order value. Check the receipts already recorded.',
  unsupported_settlement: 'A linked sale needs a separate settlement review.',
  future_action: 'Enter the actual receipt time, no later than now.',
  key_conflict: 'This request conflicts with an earlier action. Check your business records.',
}
function problem(error) {
  return messages[error.code] ?? (error.status === 422 ? 'Check the amounts, quantities and dates before continuing.'
    : error.status === 429 ? 'Please wait before trying again.'
      : 'I couldn’t verify this request. Check your connection and try again.')
}
const uncertain = error => !error.status || error.status >= 500 || error.status < 400 || error.status === 408
const comparable = result => JSON.stringify({ ...result, checked_at: null })

// This store belongs to a single authenticated App session, even while another
// page is open. No recovery context or receipt is persisted in the browser.
export function createAdvisor(business, api = decideApi) {
  let state = blank()
  let active
  const listeners = new Set()
  function update(patch) {
    state = { ...state, ...patch }
    listeners.forEach(fn => fn())
  }
  function input(patch) {
    if (!active && !state.intent) update({ error: '', notice: '', ...patch })
  }
  async function run(label, task) {
    if (active) return
    active = new AbortController()
    const { signal } = active
    update({ busy: label, error: '', notice: '' })
    try {
      await task(signal)
    } catch (error) {
      if (!signal.aborted) update({ error: problem(error) })
    } finally {
      if (!signal.aborted) {
        active = null
        update({ busy: '' })
      }
    }
  }

  let checkedRevision
  function select(result, accepted, original, previous) {
    checkedRevision = business.revision?.()
    update({ result, accepted, original, previous, page: 'result', acknowledged: false, reassessed: result !== original,
      stale: !accepted && comparable(result) !== comparable(original),
      profile: result.inputs.profile, revision: state.revision + 1, refreshFailed: false })
  }

  async function reassess(signal) {
    const id = state.result.order_id
    const revision = business.revision?.()
    const result = await api.decision(id, signal)
    signal.throwIfAborted()
    if (revision !== business.revision?.() || state.result.order_id !== id) throw new Error('Business changed')
    checkedDecision(result, state.product, id, state.original.inputs.terms)
    const page = state.page
    select(result, state.accepted, state.original, state.previous)
    if (['recovery', 'receipt', 'accepted'].includes(page)) update({ page })
    return result
  }

  async function refreshDecision(signal, notice, failedNotice) {
    update({ page: 'result', refreshFailed: true, acknowledged: false, notice })
    try {
      await reassess(signal)
    } catch {
      if (!signal.aborted) update({ refreshFailed: true, notice: failedNotice ?? notice,
        error: 'These readings may be out of date. Reassess before continuing.' })
    }
  }

  function openingCash(readOnly) {
    const amount = cashAmount(state.cash ?? '')
    if (active || state.intent || !amount || !state.result || state.page !== (readOnly ? 'cashCheck' : 'cashReview')) return
    return run(readOnly ? 'Checking saved details...' : 'Saving your opening cash...', async signal => {
      let saved
      try {
        saved = await business.openingCash(state.product, amount, signal, readOnly)
        signal.throwIfAborted()
      } catch {
        if (!signal.aborted) {
          business.invalidate()
          update({ page: 'cashCheck', acknowledged: false, refreshFailed: true,
            error: 'We couldn’t confirm your opening cash. Check what was saved before trying again.' })
        }
        return
      }
      if (saved == null) {
        update({ page: 'cashReview', error: 'Opening cash is not recorded. Review the amount before trying again, or edit it to skip.' })
        return
      }
      business.invalidate()
      await refreshDecision(signal, sameDecimal(amount, saved) ? 'Opening cash confirmed.'
        : 'Opening cash was already recorded. I used the saved amount.')
    })
  }

  async function afterSuccess(kind, signal) {
    business.invalidate()
    update({ accepted: true, intent: null, acknowledged: false, recoveryReady: false,
      page: kind === 'accept' ? 'accepted' : 'receipt', error: '', refreshFailed: false })
    if (kind === 'advance') {
      try {
        await reassess(signal)
      } catch {
        if (!signal.aborted) update({ refreshFailed: true })
      }
    }
  }

  // GET decision has no order status or receipt key. A posted acceptance can
  // be verified in /events. Matching an advance by amount alone is unsafe.
  async function recover(signal) {
    update({ page: 'recovery', recoveryReady: false })
    try {
      const result = await reassess(signal)
      signal.throwIfAborted()
      if (state.intent.kind === 'accept') {
        const found = await api.accepted(result.order_id, signal)
        signal.throwIfAborted()
        if (found) return afterSuccess('accept', signal)
      }
      update({ recoveryReady: true })
    } catch {
      if (!signal.aborted) update({ error: 'The outcome is still unknown. Check the latest decision before retrying.' })
    }
  }

  async function post(intent, signal) {
    const { id, body, kind } = intent
    update({ intent })
    try {
      const saved = await api[kind](id, body, signal)
      signal.throwIfAborted()
      if (kind === 'accept') {
        if (saved?.id !== id || saved.status !== 'accepted' || saved.product_id !== state.product.id ||
            saved.business_id !== state.product.business_id) throw new Error()
      } else {
        if (!saved?.id || saved.order_id !== id || saved.event_type !== 'advance' ||
            saved.business_id !== state.product.business_id || !sameDecimal(saved.amount, body.amount)) throw new Error()
        update({ receipt: saved })
      }
      await afterSuccess(kind, signal)
    } catch (error) {
      if (signal.aborted || [401, 403].includes(error.status)) return
      if (uncertain(error) || error.code === 'order_closed') {
        business.invalidate()
        await recover(signal)
        return
      }
      update({ intent: null, page: 'result', acknowledged: false, error: problem(error) })
      if (error.status === 409) {
        try { await reassess(signal) } catch {
          if (!signal.aborted) update({ refreshFailed: true })
        }
        if (!signal.aborted && error.code === 'stale_order') update({ stale: true })
      }
    }
  }

  return {
    snapshot: () => state,
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) },
    clear() {
      active?.abort()
      active = null
      checkedRevision = undefined
      state = blank()
    },
    input,
    openStock() {
      if (state.result && state.page === 'result') input({ page: 'stock', acknowledged: false })
    },
    restartStock() {
      if (state.page === 'stock') input({ needsRecount: true })
    },
    finishStock(confirmed) {
      if (active || state.intent || state.page !== 'stock') return
      if (confirmed) update({ needsRecount: false })
      return run('Reassessing this order', signal => refreshDecision(signal,
        confirmed ? 'Your business records have been updated.' : ''))
    },
    openCash() {
      if (state.page === 'result' && state.result?.reason_codes?.includes('unknown_cash') &&
          state.result.available_cash?.value == null && business.openingCash && !state.refreshFailed) {
        input({ page: 'cash', cash: '', acknowledged: false })
      }
    },
    saveCash: () => openingCash(false),
    checkCash: () => openingCash(true),
    openCosts(guided = false, plan) {
      if (plan && (!['welcome', 'result'].includes(state.page) || plan.metric !== 'guide_plan_query' ||
          !plan.product_id || (plan.profile && plan.profile.product_id !== plan.product_id))) return
      const p = plan ? plan.profile : state.profile
      const questions = plan
        ? (!p ? ['batch_quantity', 'batch_material_cost', 'daily_capacity'] : p.daily_capacity == null ? ['daily_capacity'] : [])
        : guided === true && state.page === 'result' ? profileQuestions(state.result) : []
      input({ page: 'cost', returnTo: state.page, costProductId: plan?.product_id, questions, questionIndex: 0, acknowledged: false, cost: {
        batch_quantity: p?.batch_quantity ?? '', batch_material_cost: p?.batch_material_cost ?? '',
        daily_capacity: p?.daily_capacity ?? null, cost_estimated: p?.cost_estimated ?? false,
        capacity_estimated: p?.capacity_estimated ?? false,
      } })
    },
    openAdvance() {
      if (state.accepted && !state.refreshFailed) {
        input({ page: 'advance', received: false, advance: { amount: '', when: '' } })
      }
    },
    start() {
      if (state.result && !state.intent && checkedRevision !== business.revision?.() &&
          ['result', 'accept', 'accepted', 'receipt'].includes(state.page)) {
        if (['result', 'accept'].includes(state.page)) {
          return run('Refreshing this order', signal => refreshDecision(signal, ''))
        }
        return run('Refreshing this order', async signal => {
          update({ refreshFailed: true, acknowledged: false })
          await reassess(signal)
        })
      }
      if (state.product) return
      return run('Checking your product', async signal => {
        const { product } = await business.setup()
        signal.throwIfAborted()
        if (!product?.is_active) throw new Error()
        update({ product })
      })
    },
    propose(proposal) {
      const order = proposedOrder(proposal)
      if (order && !active && !state.intent) input({ page: 'order', order, proposal, source: null, choice: null })
    },
    extract(locale) {
      if (state.intent || !state.text.trim()) return
      return run('Reading your order', async signal => {
        try {
          if (!state.source) {
            const source = await api.createUtterance(state.text, locale, { signal })
            signal.throwIfAborted()
            if (!source?.id) throw new Error()
            update({ source })
          }
          const batch = await api.understandUtterance(state.source.id, { signal })
          signal.throwIfAborted()
          if (batch.utterance_id !== state.source.id) throw new Error()
          const choice = batch.proposals.filter(p => p.intent === 'order_check')
          if (choice.length === 1) {
            update({ page: 'order', proposal: choice[0], order: proposedOrder(choice[0]), source: null, choice: null })
          } else update({ choice, source: null,
            notice: choice.length ? 'Which order would you like to check?' : 'No order details found. Enter them manually. No order was checked.' })
        } catch {
          if (!signal.aborted) update({ error: state.source
            ? 'Order extraction is unavailable. Retry the saved message or enter the details manually.'
            : 'I couldn’t verify whether your message was saved. Submitting again may create a second message.' })
        }
      })
    },
    saveProfile() {
      if (state.page !== 'costReview' || Object.keys(profileErrors(state.cost)).length) return
      if (state.costProductId && state.costProductId !== state.product.id) {
        return input({ error: messages.inactive_product })
      }
      return run('Saving production costs', async signal => {
        const body = { ...state.cost, product_id: state.product.id }
        const profile = await api.profile(body, signal)
        signal.throwIfAborted()
        if (!profile?.id || profile.product_id !== body.product_id) throw new Error()
        business.invalidate()
        update({ profile, page: state.returnTo, notice: 'Production costs saved. No expense was recorded.' })
        if (state.result) {
          await refreshDecision(signal, 'Production costs saved. No expense was recorded.', 'Costs saved. Refresh the decision separately.')
          if (!signal.aborted) update({ page: state.returnTo })
        }
      })
    },
    check() {
      if (state.page !== 'orderReview' || state.checkUnknown || Object.keys(orderErrors(state.order)).length) return
      return run('Checking this order', async signal => {
        try {
          const revision = business.revision?.()
          const result = await api.check({ ...state.order, product_id: state.product.id }, signal)
          signal.throwIfAborted()
          checkedDecision(result, state.product, null, state.order)
          const { result: prior, accepted, original, previous } = state
          select(result, false, result, prior ? [...previous, { result: prior, accepted, original }] : previous)
          update({ proposal: null, text: '', source: null, choice: null })
          if (revision !== business.revision?.()) await refreshDecision(signal, '')
        } catch (error) {
          if (signal.aborted) return
          if (uncertain(error)) update({ checkUnknown: true, error: 'An order may already have been created. Without its ID I can’t retrieve it. A new check may duplicate it.' })
          else throw error
        }
      })
    },
    open(entry) {
      if (active || state.intent || !state.previous.includes(entry)) return
      const { result, accepted, original } = state
      select(entry.result, entry.accepted, entry.original, [...state.previous.filter(e => e !== entry), { result, accepted, original }])
      update({ refreshFailed: true })
      return run('Refreshing this order', reassess)
    },
    reassess() {
      if (!state.result || state.intent) return
      return run('Reassessing this order', async signal => {
        update({ refreshFailed: true, acknowledged: false })
        await reassess(signal)
        signal.throwIfAborted()
        update({ notice: 'Updated for the same order.' })
      })
    },
    revise() {
      if (state.result && !state.accepted) input({ page: 'order', order: fromDecision(state.result), proposal: null })
    },
    accept() {
      if (state.page !== 'accept' || state.accepted || state.stale || state.refreshFailed || state.needsRecount ||
          !canAccept(state.result, state.acknowledged) || state.intent) return
      if (checkedRevision !== business.revision?.()) return run('Refreshing this order', signal => refreshDecision(signal, ''))
      const body = { idempotency_key: crypto.randomUUID(), acknowledge_conditions: state.acknowledged === true }
      return run('Accepting order', signal => post({ kind: 'accept', id: state.result.order_id, body }, signal))
    },
    advance() {
      if (state.page !== 'advanceReview' || !state.accepted || !state.received || state.intent ||
          Object.keys(receiptErrors(state.advance)).length) return
      const { amount, when } = state.advance
      const body = { idempotency_key: crypto.randomUUID(), amount }
      if (when) body.occurred_at = when + ':00+05:30'
      return run('Recording receipt', signal => post({ kind: 'advance', id: state.result.order_id, body }, signal))
    },
    recover() {
      if (state.intent) return run('Checking the outcome', recover)
    },
    retry() {
      if (state.intent && state.recoveryReady) return run('Verifying the original request', signal => post(state.intent, signal))
    },
  }
}
