import { useTranslation } from '../../i18n/language'
import { CircleAlert, LoaderCircle, Mic, MicOff } from 'lucide-react'
import VoiceCompanion from './VoiceCompanion'

const visuals = {
  ready: Mic,
  review: MicOff,
  listening: Mic,
  muted: MicOff,
  processing: LoaderCircle,
  error: CircleAlert,
}

export default function VoiceOrb({ mode, compact, onToggle, actionLabel }) {
  const t = useTranslation()
  const Icon = visuals[mode]
  const muted = mode === 'muted'
  const interactive = actionLabel ? true : muted || mode === 'ready'
  const surface = muted || mode === 'error' ? 'bg-ink' : 'bg-primary'
  const size = compact ? 'size-16 sm:size-20' : 'size-24 sm:size-28'

  return (
    <button
      type="button"
      aria-label={t(actionLabel || "Mute voice mode")}
      aria-pressed={actionLabel ? undefined : muted}
      aria-describedby="voice-availability"
      disabled={!interactive}
      onClick={onToggle}
      autoFocus={interactive && !actionLabel}
      data-mode={mode}
      className={`voice-orb relative isolate grid shrink-0 place-items-center rounded-full text-canvas shadow-panel ring-8 ring-canvas/70 enabled:cursor-pointer enabled:hover:brightness-95 focus-visible:outline-offset-[18px] motion-safe:transition motion-safe:enabled:active:scale-95 ${surface} ${size}`}
    >
      {mode === 'speaking' ? (
        <VoiceCompanion state="responding" />
      ) : (
        <Icon aria-hidden="true" strokeWidth={1.8}
          className={`size-1/2 ${mode === 'processing' ? 'motion-safe:animate-spin' : ''}`} />
      )}
    </button>
  )
}
