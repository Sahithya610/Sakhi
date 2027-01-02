import { useTranslation } from '../../i18n/language'
import { Keyboard, Mic, MicOff, PhoneOff } from 'lucide-react'
import VoiceOrb from '../../components/ui/VoiceOrb'

const copy = {
  ready: ['Ready when you are.', 'Speak naturally, at your own pace.'],
  requesting: ['Waiting for microphone permission…', 'Allow access in your browser.'],
  transcribing: ['Transcribing…', 'You can review the words before sending.'],
  review: ['Check your words', 'Check quantities and amounts before continuing.'],
  starting: ['Loading audio…', 'You can stop at any time.'],
  listening: ["I'm listening...", 'Speak naturally, at your own pace.'],
  processing: ['Understanding you...', 'Give me a moment.'],
  speaking: ['Sakhi is speaking...', 'Tap the microphone when you’re ready.'],
  muted: ['Microphone muted.', 'Resume whenever you’re ready.'],
  error: ['Voice is unavailable.', 'You can switch to typing and keep your conversation.'],
}

function VoiceControl({ icon: Icon, label, onClick, pressed, end = false }) {
  const t = useTranslation()
  const colors = end ? 'bg-action text-white group-hover:bg-action-hover' : 'bg-white text-ink group-hover:bg-canvas'
  return (
    <button type="button" onClick={onClick} aria-pressed={pressed}
      className="group flex min-h-12 min-w-12 cursor-pointer flex-col items-center gap-1.5 rounded-xl text-xs font-bold sm:text-sm">
      <span className={`grid size-12 place-items-center rounded-full motion-safe:transition motion-safe:group-hover:-translate-y-0.5 motion-safe:group-active:scale-95 ${colors}`}>
        <Icon aria-hidden="true" size={21} />
      </span>
      {t(label)}
    </button>
  )
}

export default function VoicePanel({ mode, compact, dispatch, action, children, hintText, simulation, canMute = true }) {
  const t = useTranslation()
  const [title, hint] = copy[mode]
  const muted = mode === 'muted'
  const toggle = () => dispatch('toggleMute')

  return (
    <section aria-label={t(dispatch ? "Voice mode" : "Voice mode preview")}
      className={`flex flex-col items-center rounded-panel bg-accent px-3 text-center ${compact ? 'pt-6 pb-4' : 'pt-12 pb-7 sm:pt-16 sm:pb-10'}`}>
      <VoiceOrb mode={['requesting', 'transcribing', 'starting'].includes(mode) ? 'processing' : mode === 'ready' && !canMute ? 'review' : mode}
        compact={compact} actionLabel={action?.label} onToggle={action?.run ?? toggle} />
      <div role="status" className={compact ? 'mt-5' : 'mt-8'}>
        <h2 className={compact ? 'text-xl' : 'text-2xl sm:text-3xl'}>{t(title)}</h2>
        <p className={compact ? 'text-sm' : 'mt-1 text-base'}>{t(hintText || hint)}</p>
      </div>
      <p id="voice-availability" className="mt-2 text-sm font-medium text-balance">
        {t(!dispatch || simulation ? 'Voice preview · Simulated audio only.' : 'Sarvam · English, Telugu, Hindi and Kannada · 29 seconds maximum')}
      </p>
      {children}
      <div className={`grid w-full max-w-sm ${canMute ? 'grid-cols-3' : 'grid-cols-2'} ${compact ? 'mt-4' : 'mt-7'}`}>
        {canMute && <VoiceControl icon={muted ? MicOff : Mic} label={t(muted ? 'Unmute' : 'Mute')} pressed={muted} onClick={toggle} />}
        <VoiceControl icon={PhoneOff} label={t("End voice")} end onClick={() => dispatch('end')} />
        <VoiceControl icon={Keyboard} label={t("Type instead")} onClick={() => dispatch('type')} />
      </div>
    </section>
  )
}
