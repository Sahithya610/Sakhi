import { useTranslation } from '../../i18n/language'
import { Square, Volume2 } from 'lucide-react'

export default function SpeakerControl({ id, text, speech }) {
  const t = useTranslation()
  const { playback, speak, stop } = speech
  const own = playback.id === id
  const speaking = own && playback.status === 'speaking'
  const starting = own && playback.status === 'starting'
  const active = speaking || starting

  return (
    <div className="mt-1 text-sm">
      <button
        type="button"
        onClick={() => active ? stop() : speak(id, text)}
        aria-label={t(active ? 'Stop listening to Sakhi' : 'Listen to Sakhi')}
        className="inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-xl px-1 font-bold text-action hover:bg-accent/60 active:bg-accent"
      >
        <span aria-hidden="true" className="grid size-5 shrink-0 place-items-center">
          <Square size={16} fill="currentColor" className={`col-start-1 row-start-1 motion-safe:transition-opacity ${active ? 'opacity-100' : 'opacity-0'}`} />
          <Volume2 size={18} className={`col-start-1 row-start-1 motion-safe:transition-opacity ${active ? 'opacity-0' : 'opacity-100'}`} />
        </span>
        {speaking && (
          <span aria-hidden="true" className="inline-flex h-5 items-center gap-0.5">
            {[8, 14, 20, 14, 8].map((height, index) => (
              <span key={index} className="speech-bar w-0.5 rounded-full bg-primary"
                style={{ height, animationDelay: index * -130 + 'ms' }} />
            ))}
          </span>
        )}
        {t(speaking ? 'Speaking...' : starting ? 'Loading audio...' : 'Listen to Sakhi')}
      </button>
      {own && playback.error && <p role="status" className="max-w-xs font-normal">{t(playback.error)}</p>}
    </div>
  )
}
