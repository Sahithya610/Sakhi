import { createUtterance, getSummary, patchDraft, understandUtterance } from '../../services/understand.js'
import { reviewPolicy, sameFields, selectedDraft, validateChanges } from './review.js'
import { performReview, reviewFailure } from './reviewActions.js'
import { nextQuestion, partialNotice, validAnswer } from './clarifications.js'
import { activityStatus } from './activities.js'
import { canAnswerQuestion, spokenValue } from './spokenAnswer.js'
import { blocksReplacement } from './transcript.js'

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
    422: 'I couldn’t use that input. Please check your message.',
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

// One controller per mounted conversation. Lock immediately, before React renders.
export function createConversation(publish, { reconciliation = false, business } = {}) {
  let state = idle
  let current
  let retrySequence = 0
  const savedAnswers = new Map()

  function update(next) {
    state = next
    publish(next)
  }

  function reset() {
    current?.abort()
    current = undefined
    savedAnswers.clear()
    update(idle)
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

  async function run(messages, text, language, id) {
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
      const batch = await understandUtterance(id, { signal })
      if (!signal.aborted) show('received', responseMessage(batch, id))
    } catch (error) {
      if (signal.aborted) return
      if ([401, 403].includes(error.status) || error.code === 'stale_session') {
        reset()
        return
      }
      const { phase, ...feedback } = failure(error, Boolean(id))
      show(phase, { ...feedback, failed: true })
    } finally {
      if (!signal.aborted) current = undefined
    }
  }

  function ready() {
    return !current && !state.review?.check && !(state.messages.at(-1)?.retryAt > Date.now()) &&
      !(state.correction?.retryAt > Date.now())
  }

  async function answer(draftId, field, value, label, refresh = false) {
    const { messages, correction } = state
    const { question, utteranceId, batch: previous, selectedId } = messages.at(-1) ?? {}
    if (!ready() || !field || question?.field !== field || question.draft.id !== draftId) return
    if (Boolean(correction?.refresh) !== refresh) return
    if (field === 'event_type' && value === 'partial') {
      report(draftId, { partial: true, error: partialNotice })
      return
    }
    if (correction?.partial || state.review?.reserved || (!refresh && !validAnswer(field, value))) return

    current = new AbortController()
    const { signal } = current
    let updated = correction?.updated
    const changes = { [field]: value }
    update({ ...state, phase: 'applying', correction: undefined })
    try {
      if (!refresh) {
        updated = await patchDraft(draftId, changes, { signal })
        if (signal.aborted) return
        if (updated?.id !== draftId || updated.status !== 'pending' || !updated.fields) {
          updated = undefined
          throw new Error('Invalid draft response')
        }
      }
      // Existing stored drafts make this a fresh review of the same batch.
      // PATCH alone cannot tell us the batch status or updated review actions.
      const batch = await understandUtterance(utteranceId, { signal })
      if (signal.aborted) return
      if (previous.drafts.some(draft => !batch.drafts.some(item => item.id === draft.id))) {
        throw new Error('Incomplete review')
      }
      const reply = responseMessage(batch, utteranceId, selectedId)
      if (refresh && !updated && reply.question?.draft?.id === draftId &&
          reply.question.field === field && ['quantity', 'amount', 'occurred_at'].includes(field)) {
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
      const message = updated ? 'Your answer was saved. I couldn’t refresh the review.'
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
      action.intent = previous && sameFields(previous.fields, draft.fields) ? previous : {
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
    reviewDraft,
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
    answerTranscript(question, text, products) {
      const last = state.messages.at(-1)
      // Check the exact question instance, even if the same field was reopened.
      if (!ready() || last?.question !== question || !canAnswerQuestion(last) ||
          state.correction || state.review?.reserved) return false
      const value = spokenValue(question, text, products)
      if (value === null) return false
      answer(question.draft.id, question.field, value, text)
      return true
    },
    selectActivity,
    rememberAnswer(id, field, value) {
      savedAnswers.set(id, { field, value })
    },
    submit(text, language, acceptRisk = false, spoken = false) {
      if (!ready() || !text.trim() || blocksReplacement(state.messages, text) ||
          (state.phase === 'submission-uncertain' && !acceptRisk)) return false
      const user = { id: state.messages.length, role: 'user', text, ...(spoken && { spoken }) }
      savedAnswers.clear()
      run([...state.messages, user], text, language)
      return true
    },
    retry() {
      const last = state.messages.at(-1)
      if (ready() && last?.retryable) run(state.messages.slice(0, -1), null, null, last.utteranceId)
    },
    reset,
    dispose() {
      current?.abort()
    },
  }
}
