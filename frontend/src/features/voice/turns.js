import { canAnswerQuestion } from '../understand/spokenAnswer.js'

// Locks apply to microphone input, not to reading the assistant's visible reply.
export function pausesVoice(message, locked = false) {
  const batch = message?.batch
  if (locked || message?.event || message?.closing) return true
  if (message?.question) return !canAnswerQuestion(message)
  return Boolean(batch?.status === 'review_required' || batch?.status === 'operations_proposed' ||
    batch?.proposals?.length || batch?.drafts?.length > 1 ||
    (batch?.drafts?.length && !message.question))
}

// Consume each reply once, after its visible text is complete. Idle alone never
// authorizes recording: only the natural end of our own playback can do that.
export function createTurns() {
  let active = false
  let lastId
  let lastQuestion
  let waiting
  const handled = new WeakSet()
  function pause() {
    active = false
    waiting = undefined
  }
  return {
    begin(message) {
      active = true
      lastId = message?.id
      lastQuestion = message?.question
      waiting = undefined
    },
    pause,
    // Consume a recording once, even if the component renders again, or the
    // founder edits/restores a transcript that needed manual attention.
    submitTranscript({ clip, text, language }, submit, blocked = false) {
      if (!clip || handled.has(clip)) return false
      handled.add(clip)
      if (!active || waiting || blocked || !text?.trim() || [...text].length > 4000) return false
      return submit(text, language)
    },
    next({ message, blocked, busy, mode, playback, visible }) {
      if (!active) return
      if (!visible || mode === 'muted' || mode === 'error' || playback.status === 'error') {
        pause()
        return 'pause'
      }
      // An explicit answer, retry or confirmation can replace a speaking turn.
      // Release the old audio before allowing the next reply to speak.
      if (waiting && (message?.id !== waiting.id || message?.question !== waiting.question)) {
        waiting = undefined
        if (playback.status !== 'idle') return 'stop'
      }
      if (waiting !== undefined) {
        if (mode !== 'ready' ||
            (playback.status !== 'idle' && playback.id !== waiting.id)) {
          pause()
          return 'pause'
        }
        if (blocked || busy) waiting.resume = false
        if (playback.status !== 'idle') return
        const completed = playback.completedId === waiting.id
        const resume = waiting.resume
        waiting = undefined
        if (!completed) pause()
        else if (resume) return 'listen'
        return
      }
      const sameReply = message?.id === lastId && (!message?.question || message.question === lastQuestion)
      if (busy || !message || message.role !== 'assistant' || sameReply ||
          !message.text || mode !== 'ready' || playback.status !== 'idle') return
      lastId = message.id
      lastQuestion = message.question
      waiting = { id: message.id, question: lastQuestion,
        resume: !blocked && !message.failed && (!lastQuestion || canAnswerQuestion(message)) }
      return 'speak'
    },
  }
}
