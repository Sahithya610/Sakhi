import { useState } from 'react'
import { Mic } from 'lucide-react'
import VoiceInput from '../voice/VoiceInput'
import SpeakerControl from '../../components/ui/SpeakerControl'
import useSpeech from '../../hooks/useSpeech'
import { useTranslation } from '../../i18n/language'
import { spokenCount } from '../understand/spokenAnswer'
import { validCount } from '../reconcile/rules'

export default function QuantityInput({ label, product, value, onChange, disabled, parseNumber }) {
  const t = useTranslation()
  const speech = useSpeech(t.locale)
  const [previous, savePrevious] = useState(null)
  const listening = previous !== null
  const [error, setError] = useState(false)
  return <div className="grid gap-2">
    <label className="font-semibold">{label}
      <input inputMode="decimal" value={value} disabled={disabled || listening}
        onChange={event => { setError(false); onChange(event.target.value) }}
        className="mt-2 min-h-14 w-full rounded-xl border border-ink/30 bg-canvas px-4 text-xl" />
    </label>
    {!disabled && !listening && <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={() => { speech.stop(); savePrevious(value); setError(false); onChange('') }}
        className="inline-flex min-h-12 items-center gap-2 font-bold text-action">
        <Mic size={20} aria-hidden="true" />{t('Speak instead of typing')}
      </button>
      <SpeakerControl speech={speech} id="stock-question" text={label} />
    </div>}
    {listening && <VoiceInput locale={t.locale} onExit={() => { onChange(previous); setError(false); savePrevious(null) }} submitLabel="Use this number"
      onUse={text => {
        const number = parseNumber ? parseNumber(text) : spokenCount(text, product)
        if (parseNumber ? number == null : !validCount(number)) { setError(true); return false }
        setError(false)
        onChange(number)
        savePrevious(null)
      }} />}
    {error && <p role="alert">{t('Please say just one number, or type it.')}</p>}
  </div>
}
