// Only UI actions are available until an actual voice provider reports activity.
export function initialVoiceMode(entry) {
  return entry === 'voice' ? 'ready' : 'text'
}

export function voiceSession(mode, action) {
  switch (action) {
    case 'open':
      return mode === 'text' ? 'ready' : mode
    case 'toggleMute':
      if (mode === 'muted') return 'ready'
      return mode === 'ready' ? 'muted' : mode
    case 'end':
    case 'type':
    case 'reset':
      return 'text'
    default:
      return mode
  }
}
