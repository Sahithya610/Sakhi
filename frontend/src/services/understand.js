import { ApiError, apiRequest } from './api.js'

const serviceErrors = {
  429: 'Please wait before trying again.',
  502: 'The extraction result could not be understood.',
  503: 'The service is temporarily unavailable.',
  504: 'Understanding timed out.',
}

async function request(path, { method, body, signal } = {}) {
  signal?.throwIfAborted()
  try {
    const result = await apiRequest(path, { method, body, signal, timezone: 'Asia/Kolkata' })
    signal?.throwIfAborted()
    return result
  } catch (error) {
    // The shared client maps fetch failures (including aborts) to network errors.
    signal?.throwIfAborted()
    if (error instanceof ApiError && error.status in serviceErrors) {
      // Keep the backend code and retry hint without forwarding provider diagnostics.
      throw new ApiError(error.status, error.code, serviceErrors[error.status], [], error.retryAfter)
    }
    throw error
  }
}

// Creation is not idempotent. Keep the returned record and retry only
// understandUtterance(record.id) if extraction fails.
export function createUtterance(originalText, language, { signal } = {}) {
  return request('/utterances', {
    method: 'POST',
    body: { original_text: originalText, language },
    signal,
  })
}

export function understandUtterance(utteranceId, { pendingDraftId, answer, revision, stock, signal, previousQueries, quickStock, stockChoice } = {}) {
  // Return the whole batch for every status. Drafts and proposals can coexist.
  const context = previousQueries?.length ? { previous_queries: previousQueries } : {}
  // Match Understand's existing byte limit, including multibyte product names.
  const review = { ...(quickStock && { quick_stock: true }), ...(stockChoice && { stock_choice: stockChoice }) }
  const fits = new TextEncoder().encode(JSON.stringify({ ...context, ...review })).length <= 1024
  return request(`/utterances/${encodeURIComponent(utteranceId)}/understand`, {
    method: 'POST',
    body: pendingDraftId == null ? {
      ...(fits ? context : {}), ...review,
    } : { pending_draft_id: pendingDraftId, answer, revision, stock },
    signal,
  })
}

function draftPath(id) {
  return `/drafts/${encodeURIComponent(id)}`
}

export function getDraft(id, { signal } = {}) {
  return request(draftPath(id), { signal })
}

// Supply only edited fields. Explicit null clears a value.
export function patchDraft(id, changes, { signal } = {}) {
  return request(draftPath(id), { method: 'PATCH', body: changes, signal })
}

// Pass the complete reviewed draft.fields and reuse the same key for that action.
export async function confirmDraft(id, fields, idempotencyKey, { signal, stockReviewId, revision } = {}) {
  if (typeof idempotencyKey !== 'string' || !/^\S{1,128}$/u.test(idempotencyKey)) {
    throw new TypeError('Provide a stable idempotency key for this confirmation.')
  }
  return request(`${draftPath(id)}/confirm`, {
    method: 'POST',
    body: { fields, idempotency_key: idempotencyKey, stock_review_id: stockReviewId, revision },
    signal,
  })
}

export function cancelDraft(id, { signal } = {}) {
  return request(`${draftPath(id)}/cancel`, { method: 'POST', signal })
}

export function getProducts({ signal } = {}) {
  return request('/products', { signal })
}

export function getSummary({ signal } = {}) {
  return request('/summary', { signal })
}

// Used only when a confirmation response was lost and the draft is confirmed.
export async function getRecordedEvent(draftId, { signal } = {}) {
  const events = await request('/events', { signal })
  return events.find(event => event.draft_id === draftId)
}
