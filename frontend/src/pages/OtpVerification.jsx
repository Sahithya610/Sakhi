import { useTranslation } from '../i18n/language'
import { useEffect, useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import AuthSubmit from '../components/ui/AuthSubmit'
import OtpInput from '../components/ui/OtpInput'
import VerificationPhone from '../components/ui/VerificationPhone'
import { maskedMobile, remainingSeconds } from '../utils/verification'

function Resend({ seconds, disabled, sending, onResend }) {
  const t = useTranslation()
  return (
    <button type="button" disabled={disabled || seconds > 0} onClick={onResend}
      className="min-h-12 cursor-pointer rounded-lg px-1 font-bold text-action underline-offset-4 enabled:hover:underline disabled:cursor-not-allowed disabled:text-ink">
      {sending ? t('Resending...') : seconds ? t('Resend in {seconds}s', { seconds }) : t('Resend code')}
    </button>
  )
}

export default function OtpVerification({
  number, challenge, onChangeNumber, length = 6, pending, error, clearError, onVerify, onResend,
}) {
  const t = useTranslation()
  const resendAt = challenge ? Date.parse(challenge.resend_at) : 0
  const simulated = challenge?.delivery === 'simulated'
  const [code, setCode] = useState('')
  const [notice, setNotice] = useState('')
  const [now, setNow] = useState(Date.now)
  const seconds = remainingSeconds(resendAt, now)
  const expiresIn = challenge ? remainingSeconds(Date.parse(challenge.expires_at), now) : 0
  const expired = Boolean(challenge) && !expiresIn
  const locked = Boolean(pending)
  const disabled = locked || expired || code.length !== length
  const ticking = seconds > 0 || expiresIn > 0

  useEffect(() => {
    if (!ticking) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [ticking])

  function verify(event) {
    event.preventDefault()
    if (disabled) return
    if (onVerify) onVerify(code)
    else setNotice('Verification is not connected yet. Your code was not checked.')
  }

  function resend() {
    if (onResend) onResend()
    else setNotice('Resending is not connected yet. No code was sent.')
  }

  return (
    <main className="mx-auto my-auto w-full max-w-sm text-center">
      <VerificationPhone />
      <h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">{t("One step closer.")}</h1>
      <p className="mx-auto mt-2 max-w-xs text-balance sm:text-lg">
        {t(simulated ? 'Enter the local development code for this number.' : 'Enter the verification code sent to your mobile number.')}
      </p>
      <div className="mt-2 flex flex-col items-center text-sm sm:text-base">
        <span className="font-bold">{maskedMobile(number)}</span>
        <button type="button" disabled={locked} onClick={onChangeNumber}
          className="min-h-12 cursor-pointer rounded-lg font-bold text-action underline underline-offset-4 hover:text-action-hover">
          {t("Change number")}
        </button>
      </div>
      <p className="text-sm font-bold text-action">
        {t(simulated ? 'Simulated delivery. No SMS or WhatsApp message was sent.' : 'UI preview only. No code was sent.')}
      </p>
      <form onSubmit={verify} className="mt-3">
        <OtpInput value={code} length={length} disabled={locked || expired}
          error={expired ? 'This code has expired. Request a new code.' : error}
          onChange={digits => {
            setCode(digits)
            clearError?.()
            setNotice('')
          }} />
        <AuthSubmit pending={pending === 'verify'} disabled={disabled}>
          {t(pending === 'verify' ? 'Verifying...' : 'Verify & continue')}
        </AuthSubmit>
      </form>
      <div className="mt-1 flex flex-wrap items-center justify-center gap-x-1 text-sm">
        {t("Didn't receive the code?")}
        <Resend seconds={seconds} disabled={locked} sending={pending === 'resend'} onResend={resend} />
      </div>
      {expiresIn > 0 && <p role="timer" className="text-sm tabular-nums">
        {t("Code expires in")} {Math.floor(expiresIn / 60)}:{String(expiresIn % 60).padStart(2, '0')}
      </p>}
      <p role="status" className="text-sm font-bold text-action">{t(expired ? error : notice)}</p>
      <p className="mt-1 flex items-start justify-center gap-2 text-sm">
        <ShieldCheck size={18} className="shrink-0" aria-hidden="true" />
        {t("Never share your verification code with anyone.")}
      </p>
    </main>
  )
}
