import { initialState, respond } from './conversationEngine.js'
import { proposedSale, validateEdit } from '../utils/transactionReview.js'

const another = 'Record another activity'
const done = "I'm done for now"
export const followUp = "Is there anything else you'd like to tell me about your business today?"

export function newSession() {
  return { messages: [], state: initialState, typing: false }
}

export function submitMessage(session, turn, text, reducedMotion) {
  if (session.typing || session.pending || session.messages.length !== turn || !text.trim()) return session

  const continuation = session.messages.at(-1)?.snapshot
  const closing = continuation && text === done
  let reply
  if (closing) {
    reply = { state: initialState, text: "That's all for now. I'm here whenever you need me." }
  } else if (continuation && text === another) {
    reply = { state: initialState, text: 'Of course! Tell me what else happened in your business today.' }
  } else {
    reply = respond(session.state, text)
  }

  const review = reply.state.ready && !session.state.ready
  return {
    state: reply.state,
    reviewId: review ? turn + 1 : session.reviewId,
    typing: !reducedMotion,
    options: reply.options,
    messages: [
      ...session.messages,
      { id: turn, role: 'user', text },
      { id: turn + 1, role: 'assistant', text: reply.text, review, closing },
    ],
  }
}

export function beginConfirmation(session, id) {
  if (!session.state.ready || session.reviewId !== id || session.pending || session.typing) return session
  const { type, details } = session.state
  const result = validateEdit(type, details)
  if (Object.keys(result.errors).length) {
    return { ...session, error: 'Please use Edit details to check the transaction before confirming.' }
  }
  // The validated fields are all primitive values, separate from the editable draft.
  const pending = Object.freeze({ id, type, details: Object.freeze(result.details) })
  return { ...session, error: null, pending }
}

function confirmationText({ type, details }) {
  const sale = proposedSale(type, details)
  if (sale) {
    if (!sale.due) return 'Your fully paid sale is recorded for this demo. Here’s the summary!'
    if (!sale.paid) return 'Your sale is recorded for this demo, with the full payment still due.'
    return 'I’ve noted your sale and the part payment in this demo. Here’s what’s still due.'
  }
  if (type === 'expense') {
    return details.paymentStatus === 'paid'
      ? 'I’ve noted this paid expense in the demo. Here’s your summary.'
      : 'I’ve noted this expense as still payable in the demo.'
  }
  return details.paymentStatus === 'advance'
    ? 'I’ve noted the customer advance in this demo for the future order.'
    : 'I’ve noted the repayment in this demo. The udhaar balance still needs verification.'
}

export function completeConfirmation(session, snapshot, reducedMotion) {
  // A cancelled timer or repeated completion cannot affect a different review.
  if (!snapshot || session.pending !== snapshot) return session
  const messages = session.messages.map(message => message.id === snapshot.id
    ? { ...message, review: false, confirmed: true }
    : message)
  return {
    state: initialState,
    typing: !reducedMotion,
    options: [another, done],
    messages: [
      ...messages,
      { id: messages.length, role: 'assistant', text: confirmationText(snapshot), snapshot },
    ],
  }
}
