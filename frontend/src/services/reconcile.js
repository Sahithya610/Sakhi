import { apiRequest } from './api.js'
import { createUtterance, understandUtterance, getDraft, patchDraft } from './understand.js'

function request(path, method, body, signal) {
  signal.throwIfAborted()
  return apiRequest('/reconciliations' + path, { method, body, signal, timezone: 'Asia/Kolkata' })
}

const path = id => '/' + encodeURIComponent(id)

export const reconcileApi = {
  createUtterance, understandUtterance, getDraft, patchDraft,
  observe: (body, signal) => request('', 'POST', body, signal),
  read: (id, signal) => request(path(id), 'GET', undefined, signal),
  guidedDraft: (id, source, fields, signal) =>
    request(path(id) + '/drafts' + path(source), 'PUT', fields, signal),
  replace: (id, ids, signal) => request(path(id) + '/explanations', 'PUT', { draft_ids: ids }, signal),
  confirm: (id, body, signal) => request(path(id) + '/confirm', 'POST', body, signal),
  cancel: (id, signal) => request(path(id) + '/cancel', 'POST', undefined, signal),
}
