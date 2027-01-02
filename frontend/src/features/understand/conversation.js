import { createUtterance, getDraft, getSummary, patchDraft, understandUtterance } from '../../services/understand.js'
import { reviewPolicy, sameFields, selectedDraft, validateChanges } from './review.js'
import { performReview, reviewFailure } from './reviewActions.js'
import { nextQuestion, validAnswer } from './clarifications.js'
import { activityStatus } from './activities.js'
import { canAnswerQuestion, contextualSpeech, spokenValue } from './spokenAnswer.js'
import { blocksReplacement } from './transcript.js'
import { translate } from '../../i18n/translate.js'
import { prepareQueries } from './queryAnswers.js'
import { stockAnswer, stockText } from './stockIntent.js'

export const stockStarter = 'I want to add stock'
export const stockChoices = ['I already had unrecorded stock', 'I made more stock', 'I received stock']

const replies = {
  clarification_required: 'I need a little more information. This activity hasn’t been recorded.',
  review_required: 'Please check these details before you confirm.',
  operations_proposed: 'There are suggested next steps. No action has been taken.',
  closed: 'There’s nothing left to review for this message.',
}

function responseMessage(batch, id, selectedId) {
  if (batch?.utterance_id !== id || !Object.hasOwn(replies, batch.status) ||
      ![batch.drafts, batch.clarifications, batch.proposals].every(Array.isArray) ||
      !batch.original_sales || typeof batch.original_sales !== 'object' || Array.isArray(batch.original_sales)) {
    throw new Error('Invalid understanding response')
  }
  batch = prepareQueries(batch)
  if (batch.stock_intent) {
    const stock = { ...batch.stock_intent, priorDraft: batch.drafts[0]?.id }
    return { stock, utteranceId: id, text: stockText(stock, 'en-IN') }
  }
  if (batch.drafts.length > 1) {
    const draft = batch.drafts.find(item => item.id === selectedId)
    const question = draft ? nextQuestion(batch, selectedId) : null
    let text = 'Let’s go through these activities together.'
    if (draft) {
      const position = batch.drafts.indexOf(draft) + 1
      text = activityStatus(batch, draft) === 'Ready for review'
        ? 'Activity ' + position + ' is ready for review. It hasn’t been recorded yet.'
        : 'I’ve refreshed the details for activity ' + position + '.'
    }
    return { text, question, batch, selectedId, utteranceId: id }
  }
  const question = nextQuestion(batch)
  return { text: question?.text ?? replies[batch.status], question, batch, utteranceId: id }
}

function retryTime(value) {
  if (!value) return 0
  return /^\d+$/.test(value) ? Date.now() + Number(value) * 1000 : Date.parse(value) || 0
}

function failure(error, saved) {
  const { status, retryAfter } = error
  const uncertain = !saved && (!status || status < 400 || status >= 500 || status === 408)
  const messages = {
    404: 'I couldn’t find the information needed for this message.',
    409: 'Something changed while I was checking. Please refresh before continuing.',
    422: error.code === 'unsupported_utterance'
      ? 'Please describe one activity at a time. For a sale, include the product, quantity, total and how the customer paid.'
      : 'I couldn’t use that input. Please check your message.',
    429: 'There have been too many requests. Please wait before trying again.',
    502: 'I couldn’t read the result for your message. Please try again.',
    503: "I'm having a little trouble understanding your message right now. Your message is safe, and we can try again.",
    504: 'Understanding your message took too long. Please try again.',
    0: 'I lost the connection. Please check your network and try again.',
  }
  return {
    phase: saved ? 'extraction-failed' : uncertain ? 'submission-uncertain' : 'submission-failed',
    text: uncertain
      ? 'I couldn’t verify whether your message was saved. Check your connection. Sending it again could create a duplicate.'
      : messages[status] ?? 'I couldn’t read the response. Please try again.',
    retryable: saved && ![404, 409, 422].includes(status),
    retryAt: retryTime(retryAfter),
  }
}

export const idle = { phase: 'idle', messages: [] }

// Only typed submissions can restore the composer. The submit handler comes
// from the current render so its locale and review guards stay current.
export function createComposerSession(publish, setDraft, business) {
  let sent = null
  const session = createConversation(next => {
    publish(next)
    if (['submitting', 'understanding', 'applying'].includes(next.phase)) return
    const original = sent
    sent = null
    if (original && ['submission-failed', 'submission-uncertain', 'correction-failed'].includes(next.phase)) {
      setDraft(current => current || original)
    }
  }, { business, quickStock: true })

  function submitTyped(text, locale, submit) {
    sent = text
    if (!submit(text, locale)) sent = null
  }
  return { session, submitTyped }
}

// One controller per mounted conversation. Lock immediately, before React renders.
export function createConversation(publish, { reconciliation = false, business, quickStock = false } = {}) {
  let state = idle
  let current
  let retrySequence = 0
  const savedAnswers = new Map()

  // Keep only a pointer in this browser history entry. The server authorizes
  // every read. Never cache messages, financial fields, sessions or audio.
  function remember(id) {
    if (reconciliation || !globalThis.history) return
    try {
      const data = { ...history.state }
      if (id) data.sakhiPending = id
      else delete data.sakhiPending
      history.replaceState(data, '')
    } catch { /* Private browsing may disable history updates. */ }
  }

  function update(next) {
    const last = next.messages.at(-1)
    if (last?.batch) {
      const selected = selectedDraft(last)
      const pending = selected?.status === 'pending' ? selected :
        last.batch.drafts.find(item => item.status === 'pending')
      remember(pending?.id)
    }
    state = next
    publish(next)
  }

  function reset() {
    current?.abort()
    current = undefined
    savedAnswers.clear()
    remember(null)
    update(idle)
  }

  async function resume() {
    if (current || reconciliation || state.messages.length) return
    const id = globalThis.history?.state?.sakhiPending
    if (typeof id !== 'string' || !/^[a-f0-9-]{36}$/i.test(id)) return
    current = new AbortController()
    const { signal } = current
    update({ phase: 'understanding', messages: [] })
    try {
      const draft = await getDraft(id, { signal })
      if (signal.aborted) return
      if (draft?.id !== id || draft.status !== 'pending' || !draft.utterance_id) return reset()
      // An existing draft guarantees the server returns the stored extraction.
      const batch = await understandUtterance(draft.utterance_id, { signal })
      if (signal.aborted) return
      if (!batch.drafts.some(item => item.id === id && item.status === 'pending')) return reset()
      const reply = responseMessage(batch, draft.utterance_id, id)
      update({ phase: 'received', messages: [{ id: 0, role: 'assistant', ...reply }] })
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403, 404].includes(error.status)) return reset()
      const { phase, ...feedback } = failure(error, true)
      update({ phase, messages: [{ ...feedback, id: 0, role: 'assistant', failed: true, resume: true }] })
    } finally {
      if (!signal.aborted) current = undefined
    }
  }

  // Selection is local. Keep the order supplied by the server, even when
  // another activity needs more information or a failed write needs checking.
  function selectActivity(id = null) {
    const last = state.messages.at(-1)
    if (current || state.review?.check || !last?.batch || last.batch.drafts.length < 2) return
    if (id !== null && !last.batch.drafts.some(item => item.id === id)) return
    const question = id ? nextQuestion(last.batch, id) : null
    const saved = savedAnswers.get(id)
    if (question?.field && saved?.field === question.field) question.previousValue = saved.value
    const message = { ...last, selectedId: id, question }
    update({ ...state, messages: [...state.messages.slice(0, -1), message],
      review: state.reviews?.[id], correction: state.issues?.[id], phase: 'received' })
  }

  function report(draftId, correction) {
    update({ ...state, phase: 'correction-failed', correction,
      issues: { ...state.issues, [draftId]: correction } })
  }

  async function run(messages, text, language, id, stockChoice) {
    current = new AbortController()
    const { signal } = current
    // A deliberate retry replaces the same bubble, but produces a new voice turn.
    // The acknowledged utterance ID stays unchanged for the API.
    const reply = { id: id ? 'retry-' + ++retrySequence : messages.length, role: 'assistant' }
    function show(phase, data = {}) {
      update({ phase, messages: [...messages, { ...reply, utteranceId: id, ...data }] })
    }
    try {
      if (!id) {
        show('submitting')
        const record = await createUtterance(text, language, { signal })
        if (signal.aborted) return
        if (typeof record?.id !== 'string' || !record.id.trim()) throw new Error('Missing receipt')
        id = record.id
      }
      show('understanding')
      const previousQueries = messages.at(-2)?.batch?.query_context
      const batch = await understandUtterance(id, { signal, previousQueries, quickStock: quickStock || Boolean(stockChoice), stockChoice })
      if (!signal.aborted) show('received', responseMessage(batch, id))
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403].includes(error.status) || error.code === 'stale_session') {
        reset()
        return
      }
      const { phase, ...feedback } = failure(error, Boolean(id))
      show(phase, { ...feedback, failed: true, stockChoiceRequest: stockChoice })
    } finally {
      if (!signal.aborted) current = undefined
    }
  }

  function ready() {
    return !current && !state.review?.check && !(state.messages.at(-1)?.retryAt > Date.now()) &&
      !(state.correction?.retryAt > Date.now())
  }

  function followUp(text, products) {
    const last = state.messages.at(-1)
    const draft = selectedDraft(last)
    if (!ready() || !text.trim() || draft?.status !== 'pending' || !Array.isArray(draft.corrections) ||
        state.review?.reserved || state.correction?.refresh || state.correction?.partial) return false
    const policy = reviewPolicy(last.batch, draft, state.correction)
    if (policy.separate || policy.replace) return false
    if (last.question?.field === 'received' || (['quantity', 'occurred_at'].includes(last.question?.field) &&
        ['production', 'stock_received', 'opening_stock'].includes(draft.fields.event_type))) {
      const value = spokenValue(last.question, text, products)
      if (value !== null) {
        answer(draft.id, last.question.field, value, text)
        return true
      }
    }
    if (last.question?.field === 'stock_count') {
      const reply = text.trim().toLowerCase().replace(/[.!।]$/u, '')
      const yes = ['yes', 'అవును', 'avunu', 'हाँ', 'हां', 'haan', 'ಹೌದು', 'howdu', 'houdu'].includes(reply)
      const no = ['no', 'లేదు', 'లేదు అండి', 'ledu', 'नहीं', 'नही', 'nahi', 'nahin', 'ಇಲ್ಲ', 'illa'].includes(reply)
      if (yes || no) {
        const prompt = yes ? 'How many were there in total just before the sale?'
          : 'I’ll leave the stock unchanged. Edit the sale quantity or leave this sale out of your records.'
        const id = state.messages.length
        update({ ...state, phase: 'received', correction: undefined, messages: [...state.messages,
          { id, role: 'user', draftId: draft.id, text },
          { ...last, id: id + 1, text: prompt, question: { ...last.question, text: prompt, answered: true } },
        ] })
        return true
      }
    }
    answer(draft.id, last.question?.field, null, text, false, true)
    return true
  }

  async function answer(draftId, field, value, label, refresh = false, natural = false) {
    const { messages, correction } = state
    const { question, utteranceId, batch: previous, selectedId } = messages.at(-1) ?? {}
    if (!ready() || selectedDraft(messages.at(-1))?.id !== draftId) return
    if (!natural && !refresh && (!field || question?.field !== field || question.draft.id !== draftId)) return
    if (Boolean(correction?.refresh) !== refresh) return
    const partial = field === 'event_type' && value === 'partial'
    if (state.review?.reserved || (!refresh && !natural && !partial && !validAnswer(field, value))) return

    current = new AbortController()
    const { signal } = current
    let updated = correction?.updated
    const changes = partial ? { received: null } : { [field]: value }
    update({ ...state, phase: 'applying', correction: undefined })
    try {
      if (!refresh && !natural) {
        updated = await patchDraft(draftId, changes, { signal })
        if (signal.aborted) return
        if (updated?.id !== draftId || updated.status !== 'pending' || !updated.fields) {
          updated = undefined
          throw new Error('Invalid draft response')
        }
      }
      // Existing stored drafts make this a fresh review of the same batch.
      // PATCH alone cannot tell us the batch status or updated review actions.
      const inventory = previous.inventory?.[draftId]
      const options = natural ? { pendingDraftId: draftId, answer: label,
        revision: selectedDraft(messages.at(-1)).corrections.length,
        stock: inventory ? { version: inventory.version, review_id: inventory.review_id } : undefined } : {}
      const batch = await understandUtterance(utteranceId, { signal, ...options })
      if (natural) {
        updated = batch.drafts.find(item => item.id === draftId)
        const proposal = batch.inventory?.[draftId]?.review_id
        const valid = inventory
          ? proposal && proposal !== inventory.review_id && sameFields(updated?.fields, selectedDraft(messages.at(-1)).fields)
          : updated?.corrections?.length === options.revision + 1
        if (updated?.status !== 'pending' || !valid) {
          updated = undefined
          throw new Error('Invalid answer response')
        }
      }
      if (signal.aborted) return
      if (previous.drafts.some(draft => !batch.drafts.some(item => item.id === draft.id))) {
        throw new Error('Incomplete review')
      }
      const reply = responseMessage(batch, utteranceId, selectedId)
      if (refresh && !updated && reply.question?.draft?.id === draftId &&
          reply.question.field === field && ['quantity', 'amount', 'received', 'occurred_at'].includes(field)) {
        reply.question.previousValue = correction.value
      }
      const history = updated
        ? [...messages, { id: messages.length, role: 'user', text: label, draftId, updated }]
        : messages
      const issues = { ...state.issues }
      delete issues[draftId]
      savedAnswers.delete(draftId)
      const reviews = { ...state.reviews }
      delete reviews[draftId]
      update({ phase: 'received', issues, reviews, messages: [
        ...history, { id: history.length, role: 'assistant', ...reply },
      ] })
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403].includes(error.status) || error.code === 'stale_session') {
        reset()
        return
      }
      const check = refresh || Boolean(updated) || ![422, 429].includes(error.status)
      const feedback = {
        404: 'This activity is unavailable. Check its latest status.',
        409: 'Please check the new details.',
        422: 'That answer wasn’t accepted. Please check it and try again.',
        429: 'Please wait before trying again.',
      }
      const message = error.code === 'invalid_receipt' ? 'The payment amounts don’t match. Check the total and how much you received.'
        : natural && previous.inventory?.[draftId] && error.status === 422
        ? 'Please give the total before the sale, including recorded stock. If the sale quantity is wrong, edit it.'
        : updated ? 'Your answer was saved. I couldn’t refresh the review.'
        : feedback[error.status] ?? 'I couldn’t check your change. Please check again.'
      report(draftId, {
        error: message, refresh: check, updated, label, value: value ?? correction?.value,
        retryAt: retryTime(error.retryAfter),
      })
    } finally {
      if (!signal.aborted) current = undefined
    }
  }

  async function refreshSummary(signal) {
    try {
      const summary = business ? await business.summary() : await getSummary({ signal })
      if (!summary?.product_id) throw new Error('Missing summary')
      if (!signal.aborted) update({ ...state, summary, summaryError: false, phase: 'received' })
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403].includes(error.status) || error.code === 'stale_session') return reset()
      update({ ...state, phase: 'received', summaryError: true })
    }
  }

  async function reviewDraft(kind, draft, products = [], values = {}) {
    const { messages, review, correction } = state
    const last = messages.at(-1)
    if (current || reconciliation || !draft || selectedDraft(last) !== draft || review?.reserved) return
    if (review?.retryAt > Date.now() || (kind === 'check' ? !review?.check : !ready())) return
    const policy = reviewPolicy(last.batch, draft, correction, products)
    const action = { kind }
    if (kind === 'confirm' && policy.confirm) {
      const previous = review?.intent
      const stockReviewId = policy.inventory?.review_id
      const revision = draft.fields.received != null ? draft.corrections.length : undefined
      action.intent = previous && previous.revision === revision && previous.stockReviewId === stockReviewId && sameFields(previous.fields, draft.fields) ? previous : {
        stockReviewId, revision,
        key: crypto.randomUUID(), fields: Object.freeze({ ...draft.fields }),
      }
    } else if (kind === 'edit' && policy.edit) {
      const { changes, errors } = validateChanges(draft.fields, values, products)
      if (Object.keys(errors).length || !Object.keys(changes).length) return
      action.changes = changes
    } else if (kind === 'check') {
      action.intent = review.intent
    } else if (kind !== 'reject' || !policy.reject) return

    current = new AbortController()
    const { signal } = current
    update({ ...state, phase: kind, review: undefined })
    try {
      // Even an interrupted confirmation can have reached the server.
      if (action.intent) business?.invalidate()
      const result = await performReview(action, last.batch, draft, { signal })
      if (result.event) business?.invalidate()
      if (signal.aborted) return
      const reply = responseMessage(result.batch, last.utteranceId, last.selectedId)
      if (result.event || result.rejected) {
        reply.question = null
        reply.text = result.event ? 'This activity has been recorded.'
          : 'I left this out of your records.'
      }
      const next = result.retry ? { intent: result.retry } : undefined
      const issues = { ...state.issues }
      delete issues[draft.id]
      savedAnswers.delete(draft.id)
      update({
        phase: result.event ? 'summary' : 'received', issues,
        reviews: { ...state.reviews, [draft.id]: next }, review: next,
        messages: [...messages, {
          ...reply, id: messages.length, role: 'assistant', event: result.event,
          products: result.event ? products : undefined,
        }],
      })
      if (result.event) await refreshSummary(signal)
      return Boolean(result.rejected)
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403].includes(error.status) || error.code === 'stale_session') return reset()
      const problem = { ...reviewFailure(error, action), retryAt: retryTime(error.retryAfter) }
      const issues = problem.reserved ? { ...state.issues, [draft.id]: problem } : state.issues
      update({ ...state, phase: 'review-failed', review: problem, issues,
        reviews: { ...state.reviews, [draft.id]: problem } })
    } finally {
      if (!signal.aborted) current = undefined
    }
  }

  return {
    finishStock(message, confirmed = false) {
      if (!ready() || state.messages.at(-1) !== message || !message.stock) return
      update({ phase: 'received', messages: [...state.messages, {
        id: state.messages.length, role: 'assistant',
        text: confirmed ? 'Your business records have been updated.' : 'What else happened in your business?',
      }] })
    },
    reviewDraft,
    resume,
    async retrySummary() {
      if (current || !state.summaryError) return
      current = new AbortController()
      const { signal } = current
      update({ ...state, phase: 'summary' })
      await refreshSummary(signal)
      if (!signal.aborted) current = undefined
    },
    continueConversation(done) {
      if (!ready()) return
      const { messages } = state
      const batch = messages.at(-1)?.batch
      if (!batch || batch.drafts.some(item => item.status === 'pending')) return
      update({ phase: 'received', messages: [...messages,
        { id: messages.length, role: 'user', text: done ? "I'm done for now" : 'Record another activity' },
        { id: messages.length + 1, role: 'assistant', closing: done,
          text: done ? 'I’m here whenever you need me.' : 'What else happened in your business?' },
      ] })
    },
    answer,
    followUp,
    answerTranscript(question, text, products) {
      const last = state.messages.at(-1)
      // Check the exact question instance, even if the same field was reopened.
      if (!ready() || last?.question !== question || !canAnswerQuestion(last) ||
          state.correction || state.review?.reserved) return false
      const value = spokenValue(question, text, products)
      if (value === null) return (question.field === 'stock_count' || contextualSpeech(text)) && followUp(text)
      answer(question.draft.id, question.field, value, text)
      return true
    },
    selectActivity,
    rememberAnswer(id, field, value) {
      savedAnswers.set(id, { field, value })
    },
    submit(text, language, acceptRisk = false, spoken = false) {
      if (!ready() || !text.trim() || [...text].length > 4000 || blocksReplacement(state.messages, text) ||
          (state.phase === 'submission-uncertain' && !acceptRisk)) return false
      const user = { id: state.messages.length, role: 'user', text, ...(spoken && { spoken }) }
      const last = state.messages.at(-1)
      if (last?.stock?.kind === 'historical') {
        // The new answer supplies the current count. Never copy the earlier quantity.
        const stock = stockAnswer({ ...last.stock, kind: 'count', quantity: null }, text, language)
        if (stock) {
          update({ phase: 'received', messages: [...state.messages, user, {
            id: user.id + 1, role: 'assistant', stock, text: stockText(stock, 'en-IN'),
          }] })
          return true
        }
      }
      if (last?.stock && last.stock.kind !== 'historical') {
        if (last.stock.kind === 'count' && last.stock.quantity != null) return false
        const stock = stockAnswer(last.stock, text, language)
        const messages = [...state.messages, { ...user, draftId: last.utteranceId }]
        if (stock && ['production', 'stock_received'].includes(stock.kind)) {
          const { kind, quantity, product_id } = stock
          run(messages, text, language, stock.priorDraft ? undefined : last.utteranceId, { kind, quantity, product_id })
        } else {
          const next = stock ?? last.stock
          update({ phase: 'received', messages: [...messages, { ...last, id: user.id + 1,
            stock: next, text: stockText(next, 'en-IN'), invalidStock: !stock }] })
        }
        return true
      }
      savedAnswers.clear()
      const phrase = text.trim().toLowerCase().replace(/[.!?।]+$/u, '').trim()
      if (!reconciliation && [stockStarter, translate(language, stockStarter), 'Add stock', 'స్టాక్ జోడించాలి',
        'स्टॉक जोड़ना है', 'ಸ್ಟಾಕ್ ಸೇರಿಸಬೇಕು'].some(
        value => value.toLowerCase() === phrase)) {
        update({ phase: 'received', messages: [...state.messages, user, {
          id: user.id + 1, role: 'assistant', stockChoice: true,
          text: 'Did you already have these products, make them or receive them?',
        }] })
        return true
      }
      run([...state.messages, user], text, language)
      return true
    },
    retry() {
      const last = state.messages.at(-1)
      if (ready() && last?.retryable && last.resume) {
        update(idle)
        return resume()
      }
      if (ready() && last?.retryable) run(state.messages.slice(0, -1), null, null, last.utteranceId, last.stockChoiceRequest)
    },
    reset,
    dispose() {
      current?.abort()
      current = undefined
    },
  }
}
