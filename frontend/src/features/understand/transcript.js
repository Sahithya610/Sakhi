// Clarification answers belong to the original voice turn. A new standalone
// message ends that turn, but never rewrites the original transcript.
export function transcriptState(messages) {
  const source = messages.findLast(item => item.role === 'user' && !item.draftId)
  if (!source?.spoken) return null
  const last = messages.at(-1)
  const drafts = last.batch?.drafts ?? []
  const pending = drafts.filter(item => item.status === 'pending')
  const recorded = drafts.some(item => item.status === 'confirmed')
  const multiple = drafts.length > 1
  return {
    source,
    multiple,
    pending: pending.length > 0,
    // Never offer the entire recording for replay after any part was posted.
    editable: !recorded && !last.retryable && (!multiple || drafts.every(item => item.status === 'rejected')),
    partialReplacement: recorded && drafts.some(item => item.status === 'rejected'),
  }
}

export function blocksReplacement(messages, text) {
  const turn = transcriptState(messages)
  if (!turn) return false
  if (turn.pending || messages.at(-1).retryable) return true
  const normalize = value => value.normalize('NFC').toLowerCase().replace(/[\s.!।]+/gu, '')
  return !turn.editable && normalize(text) === normalize(turn.source.text)
}
