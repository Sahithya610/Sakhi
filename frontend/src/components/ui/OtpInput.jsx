import { useTranslation } from '../../i18n/language'
import { useId, useState } from 'react'
import { codeDigits } from '../../utils/verification'
import './OtpInput.css'

export default function OtpInput({ value, onChange, length = 6, error, disabled }) {
  const t = useTranslation()
  const id = useId()
  const [selection, setSelection] = useState([0, 0])

  function syncSelection({ currentTarget }) {
    setSelection([currentTarget.selectionStart, currentTarget.selectionEnd])
  }

  function handlePaste(event) {
    const digits = codeDigits(event.clipboardData.getData('text'), length)
    if (digits.length === length) {
      event.preventDefault()
      onChange(digits)
      event.currentTarget.setSelectionRange(length, length)
      setSelection([length, length])
    }
  }

  return (
    <div className="text-left">
      <label htmlFor={id} className="font-bold">{t("Verification code")}</label>
      <span id={id + '-hint'} className="sr-only">{t('Enter {length} digits.', { length })}</span>
      <div className="otp-field">
        <input id={id} autoFocus type="text" inputMode="numeric" autoComplete="one-time-code"
          required disabled={disabled} value={value} aria-invalid={Boolean(error)}
          aria-describedby={id + '-hint ' + id + '-error'}
          onChange={({ currentTarget }) => {
            const { value, selectionStart } = currentTarget
            const position = codeDigits(value.slice(0, selectionStart), length).length
            setSelection([position, position])
            onChange(codeDigits(value, length))
          }}
          onKeyUp={syncSelection}
          onPaste={handlePaste}
          onSelect={syncSelection}
          onClick={event => {
            const input = event.currentTarget
            if (input.selectionStart !== input.selectionEnd) return
            const slot = Math.floor((event.clientX - input.getBoundingClientRect().left) * length / input.clientWidth)
            const position = Math.min(slot, value.length)
            input.setSelectionRange(position, position)
            setSelection([position, position])
          }}
          className="otp-control" />
        <div aria-hidden="true" className="otp-slots"
          style={{ gridTemplateColumns: `repeat(${length}, minmax(0, 1fr))` }}>
          {Array.from({ length }, (_, i) => {
            const active = selection[0] === selection[1]
              ? i === Math.min(selection[0], length - 1)
              : i >= selection[0] && i < selection[1]
            return (
              <span key={i} className="otp-slot text-2xl font-bold tabular-nums" data-active={active}>
                {value[i]}
              </span>
            )
          })}
        </div>
      </div>
      <p id={id + '-error'} role="alert" className="min-h-7 pt-1 text-sm text-action">{t(error)}</p>
    </div>
  )
}
