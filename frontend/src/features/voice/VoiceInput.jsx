import useRecording from '../../hooks/useRecording'
import VoicePanel from './VoicePanel'
import Button from '../../components/ui/Button'
import './voice.css'

export default function VoiceInput({ locale, onExit, onUse, compact = true, simulation,
  playback, stopPlayback, processing, available = 4000, submitLabel = 'Use in message' }) {
  const { bars, ...mic } = useRecording(locale, simulation)
  const playing = ['starting', 'speaking'].includes(playback)
  const hindi = locale?.startsWith('hi')
  const mode = playing ? playback : processing && mic.mode === 'ready' ? 'processing'
    : hindi ? 'error' : mic.mode
  const muted = mode === 'muted'
  const listening = mode === 'listening'
  const reviewing = mode === 'review'
  const tooLong = reviewing && [...mic.text].length > available
  const hint = hindi ? 'Hindi voice isn’t supported yet. Type instead or select English or Telugu.'
    : mode === 'error' ? mic.error : listening ? 'Stop to transcribe. Mute discards this clip.' : null

  function toggle() { mic.reset(muted ? 'ready' : 'muted') }
  function dispatch(action) {
    if (action === 'toggleMute') return toggle()
    mic.reset()
    stopPlayback?.()
    onExit(action)
  }
  const actions = {
    ready: { label: 'Start recording', run: mic.start },
    listening: { label: 'Stop recording', run: mic.stop },
    muted: { label: 'Unmute microphone', run: toggle },
    error: { label: 'Try recording again', run: mic.start },
    speaking: { label: 'Stop playback', run: stopPlayback },
    starting: { label: 'Cancel playback', run: stopPlayback },
    requesting: { label: 'Cancel request', run: mic.cancel },
    transcribing: { label: 'Cancel transcription', run: mic.cancel },
  }
  const action = hindi ? null : actions[mode]
  return <VoicePanel mode={mode} compact={compact} dispatch={dispatch} action={action}
    canMute={!hindi && ['ready', 'listening', 'muted'].includes(mode)}
    hintText={hint} simulation={simulation}>
    {listening && <div className="mt-2 flex items-center gap-3">
      <span ref={bars} aria-hidden="true" className="voice-level">
        {[10, 18, 28, 22, 14].map(size => <i key={size} style={{ height: size }} />)}
      </span>
      <span role="timer" className="tabular-nums">0:{String(mic.seconds).padStart(2, '0')} / 0:29</span>
    </div>}
    {action && <div className="mt-3"><Button type="button" onClick={action.run}>{action.label}</Button></div>}
    {mode === 'error' && mic.previous && <Button variant="secondary" onClick={mic.restore}>
      Restore previous transcript
    </Button>}
    {reviewing && <div className="voice-review mt-3 grid w-full max-w-xl gap-2">
      <textarea aria-label="Edit transcript" autoFocus className="w-full rounded-xl bg-white p-3" rows={3}
        value={mic.text} onChange={event => mic.edit(event.target.value)} />
      {tooLong && <p role="alert">Shorten the transcript to fit alongside your existing text.</p>}
      <Button type="button" disabled={!mic.text.trim() || tooLong || processing} onClick={() => {
        if (onUse(mic.text, mic.language) !== false) mic.reset()
      }}>{submitLabel}</Button>
      <div className="flex flex-wrap justify-center gap-3">
        <button type="button" className="min-h-12 cursor-pointer font-bold text-action" onClick={mic.start}>Record again</button>
        <button type="button" className="min-h-12 cursor-pointer font-bold text-action" onClick={() => mic.reset()}>Discard</button>
      </div>
    </div>}
  </VoicePanel>
}
