import { assistantText } from '../../i18n/translate'
import { useTranslation } from '../../i18n/language'
import { useLayoutEffect, useState } from 'react'
import useRecording from '../../hooks/useRecording'
import { createTurns } from './turns'
import VoicePanel from './VoicePanel'
import Button from '../../components/ui/Button'
import './voice.css'

export default function VoiceInput({ locale, onExit, onUse, compact = true, simulation, conversation,
  playback, stopPlayback, processing, available = 4000, submitLabel = 'Use in message' }) {
  const t = useTranslation()
  const { bars, ...mic } = useRecording(locale, simulation)
  const [turns] = useState(createTurns)
  const playing = ['starting', 'speaking'].includes(playback)
  const sessionStop = conversation?.speech.stop
  const cancel = mic.cancel
  const question = conversation?.message?.question
  // An on-screen answer or activity switch invalidates pending audio and STT.
  useLayoutEffect(() => cancel, [cancel, question])
  useLayoutEffect(() => {
    if (!sessionStop) return cancel
    function suspend() {
      turns.pause()
      cancel()
      sessionStop()
    }
    function visibility() { if (document.hidden) suspend() }
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', suspend)
    return () => {
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('pagehide', suspend)
      suspend()
    }
  }, [turns, sessionStop, cancel, locale])

  useLayoutEffect(() => {
    if (!conversation) return
    const { message, speech, blocked, revealing } = conversation
    // A financial lock can arrive before typing finishes or during playback.
    // Cancel capture immediately, without cancelling the session or its audio.
    if (blocked) cancel()
    const step = turns.next({ message, blocked, busy: revealing, mode: mic.mode,
      playback: speech.playback, visible: !document.hidden })
    if (step === 'pause') {
      cancel()
      if (playing) speech.stop()
    }
    if (step === 'stop') speech.stop()
    if (step === 'speak') speech.speak(message.id, assistantText(locale, question?.text ?? message.text), { session: true })
    if (step === 'listen') mic.listenAfterConsent(question)
    if (mic.mode === 'review') {
      const hold = blocked || processing || speech.playback.status !== 'idle' || document.hidden
      if (mic.answerFor || question) {
        // Never fall through to a new utterance, including after a stale or
        // ambiguous answer. The existing controls remain available on screen.
        turns.submitTranscript(mic, text => conversation.answerTranscript(question, text),
          hold || mic.answerFor !== question)
        mic.reset()
      } else if (turns.submitTranscript(mic, conversation.submitTranscript, hold)) mic.reset()
    }
  })
  const hindi = locale?.startsWith('hi')
  const mode = mic.mode === 'review' && hindi ? 'review' : playing ? playback : processing && mic.mode === 'ready' ? 'processing'
    : hindi ? 'error' : mic.mode
  const muted = mode === 'muted'
  const listening = mode === 'listening'
  const reviewing = mode === 'review'
  const tooLong = reviewing && [...mic.text].length > available
  const hint = hindi ? 'Hindi voice isn’t supported yet. Type instead or select English or Telugu.'
    : mode === 'error' ? mic.error : listening ? 'Stop to transcribe. Mute discards this clip.' : null

  function startSession() {
    if (hindi || processing || conversation.blocked || document.hidden) return
    if (!window.confirm(t('Start a voice session? Sarvam processes your recordings and spoken replies, which may include business details. When you stop or after 29 seconds, your words are sent automatically. The microphone can reopen after replies until you mute or end voice. Transactions still need your approval.'))) return
    sessionStop()
    turns.begin(conversation.message)
    mic.listenAfterConsent(question)
  }
  function pause() {
    turns.pause()
    stopPlayback?.()
  }
  function toggle() {
    pause()
    mic.reset(muted ? 'ready' : 'muted')
  }
  function dispatch(action) {
    if (action === 'toggleMute') return toggle()
    mic.reset()
    pause()
    onExit(action)
  }
  const actions = {
    ready: conversation ? { label: 'Start voice session', run: startSession }
      : { label: 'Start recording', run: mic.start },
    listening: { label: 'Stop recording', run: mic.stop },
    muted: { label: 'Unmute microphone', run: toggle },
    error: { label: 'Try recording again', run: conversation ? startSession : mic.start },
    speaking: { label: 'Stop playback', run: pause },
    starting: { label: 'Cancel playback', run: pause },
    requesting: { label: 'Cancel request', run: () => { turns.pause(); cancel() } },
    transcribing: { label: 'Cancel transcription', run: () => { turns.pause(); cancel() } },
  }
  const paused = (conversation?.blocked || conversation?.message?.question) && mode === 'ready'
  const action = hindi || paused || (conversation?.blocked && mode === 'error') ? null : actions[mode]
  return <VoicePanel mode={mode} compact={compact} dispatch={dispatch} action={action}
    canMute={!hindi && !paused && (['ready', 'listening', 'muted'].includes(mode) ||
      Boolean(conversation && (playing || mode === 'processing')))}
    hintText={paused ? 'Voice paused. Finish the current step on screen.' : hint} simulation={simulation}>
    {listening && <div className="mt-2 flex items-center gap-3">
      <span ref={bars} aria-hidden="true" className="voice-level">
        {[10, 18, 28, 22, 14].map(size => <i key={size} style={{ height: size }} />)}
      </span>
      <span role="timer" className="tabular-nums">0:{String(mic.seconds).padStart(2, '0')} / 0:29</span>
    </div>}
    {action && <div className="mt-3"><Button type="button" onClick={action.run}>{t(action.label)}</Button></div>}
    {mode === 'error' && mic.previous && <Button variant="secondary" onClick={mic.restore}>
      {t("Restore previous transcript")}
    </Button>}
    {reviewing && !mic.answerFor && !question && <div className="voice-review mt-3 grid w-full max-w-xl gap-2">
      <textarea aria-label={t("Edit transcript")} autoFocus={!conversation} className="w-full rounded-xl bg-white p-3" rows={3}
        value={mic.text} onChange={event => mic.edit(event.target.value)} />
      {tooLong && <p role="alert">{t("Shorten the transcript to fit alongside your existing text.")}</p>}
      <Button type="button" disabled={!mic.text.trim() || tooLong || processing || conversation?.blocked} onClick={() => {
        if (onUse(mic.text, mic.language) !== false) mic.reset()
      }}>{t(submitLabel)}</Button>
      <div className="flex flex-wrap justify-center gap-3">
        <button type="button" className="min-h-12 cursor-pointer font-bold text-action" disabled={hindi || conversation?.blocked} onClick={mic.start}>{t("Record again")}</button>
        <button type="button" className="min-h-12 cursor-pointer font-bold text-action" onClick={() => mic.reset()}>{t("Discard")}</button>
      </div>
    </div>}
  </VoicePanel>
}
