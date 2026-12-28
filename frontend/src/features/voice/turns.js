// Only Understand owns an ongoing conversation. Other features keep one-shot recording.
export function pausesVoice(message, locked = false) {
  const batch = message?.batch
  return Boolean(locked || message?.event || message?.closing ||
    batch?.status === 'review_required' || batch?.status === 'operations_proposed' ||
    batch?.proposals?.length || batch?.drafts?.length > 1 ||
    (batch?.drafts?.length && !message.question))
}

// Consume each reply once, after its visible text is complete. Idle alone never
// authorizes recording: only the natural end of our own playback can do that.
export function createTurns() {
  let active = false
  let lastId
  let waiting
  function pause() {
    active = false
    waiting = undefined
  }
  return {
    begin(message) {
      active = true
      lastId = message?.id
      waiting = undefined
    },
    pause,
    next({ message, blocked, busy, mode, playback, visible }) {
      if (!active) return
      if (blocked || !visible || mode === 'muted' || mode === 'error' ||
          playback.status === 'error' || (message?.failed && message.id !== lastId)) {
        pause()
        return 'pause'
      }
      if (waiting !== undefined) {
        if (message?.id !== waiting || busy || mode !== 'ready' ||
            (playback.status !== 'idle' && playback.id !== waiting)) {
          pause()
          return 'pause'
        }
        if (playback.status !== 'idle') return
        const completed = playback.completedId === waiting
        waiting = undefined
        if (!completed) pause()
        else if (!message.question) return 'listen'
        return
      }
      if (busy || !message || message.role !== 'assistant' || message.id === lastId ||
          !message.text || mode !== 'ready' || playback.status !== 'idle') return
      lastId = waiting = message.id
      return 'speak'
    },
  }
}
