import { useTranslation } from '../i18n/language'
import { useEffect, useState } from 'react'
import Verified from '../features/auth/Verified'
import { ArrowLeft, ShieldCheck } from 'lucide-react'
import AuthSubmit from '../components/ui/AuthSubmit'
import OtpVerification from './OtpVerification'
import Header from '../components/layout/Header'
import steps from '../assets/sakhi-dream-steps.gif'
import still from '../assets/sakhi-dream-steps-still.png'

export default function MobileAuth({ locale, onLocaleChange, onBack, connected = false, session, flow }) {
  const t = useTranslation()
  const [number, setNumber] = useState('')
  const [touched, setTouched] = useState(false)
  const { challenge, identity, pending, error } = session
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [challenge, identity])
  const [previewCode, setPreviewCode] = useState(false)
  const showCode = connected ? Boolean(challenge) : previewCode
  const valid = /^[6-9][0-9]{9}$/.test(number)
  const showError = !valid && (touched || number.length >= 10)

  function handleSubmit(event) {
    event.preventDefault()
    if (!valid || pending) return
    if (connected) return flow.request(number)
    setPreviewCode(true)
    window.scrollTo(0, 0)
  }

  function changeNumber() {
    flow.reset()
    setPreviewCode(false)
    window.scrollTo(0, 0)
  }

  return (
    <div className="mx-auto flex min-h-svh max-w-6xl flex-col px-4 pb-8 sm:px-8">
      <Header compact locale={locale} onLocaleChange={onLocaleChange} />
      {session.expired && <p role="alert" className="text-center font-bold text-action">
        {t("Your session has ended. Sign in again to continue.")}
      </p>}
      {!identity && <button type="button" disabled={Boolean(pending)} onClick={showCode ? changeNumber : onBack}
        className="flex min-h-12 cursor-pointer items-center gap-2 self-start rounded-full px-2 font-bold hover:text-action">
        <ArrowLeft size={20} aria-hidden="true" /> {t("Back")}
      </button>}

      {identity ? (
        <Verified identity={identity} error={error} pending={Boolean(pending)}
          onLogout={() => flow.signOut()} />
      ) : showCode ? (
        <OtpVerification key={challenge?.challenge_id} number={number} challenge={challenge}
          pending={pending} error={error} clearError={flow.clearError} onChangeNumber={changeNumber}
          onVerify={connected ? flow.verify : undefined}
          onResend={connected ? () => flow.request(number) : undefined} />
      ) : (
        <MobileNumber number={number} setNumber={value => {
          setNumber(value)
          flow.clearError()
        }} showError={showError} connected={connected} pending={Boolean(pending)} error={error}
          valid={valid} onBlur={() => setTouched(true)} onSubmit={handleSubmit} />
      )}
    </div>
  )
}

function MobileNumber({ number, setNumber, showError, valid, onBlur, onSubmit, connected, pending, error }) {
  const t = useTranslation()
  return (
      <main className="mx-auto my-auto w-full max-w-sm text-center">
        <picture>
          <source media="(prefers-reduced-motion: reduce)" srcSet={still} />
          <img src={steps} width="362" height="362" alt=""
            className="mx-auto w-[clamp(9rem,27svh,16rem)] max-w-full" />
        </picture>
        <h1 className="text-4xl leading-[1.1] font-extrabold tracking-tight sm:text-5xl">
          {t("Small steps.")}<br />
          <span className="text-action">{t("Big dreams.")}</span>
        </h1>
        <p className="mt-3 sm:text-lg">{t("Let's take the first step together.")}</p>

        <form onSubmit={onSubmit} noValidate className="mt-7 text-left">
          <label htmlFor="mobile" className="font-bold">{t("Your mobile number")}</label>
          <div className={`mt-2 flex items-center rounded-2xl border bg-white px-3 focus-within:border-action focus-within:ring-4 focus-within:ring-primary/20 motion-safe:transition-shadow sm:px-4 ${showError ? 'border-action' : 'border-ink/40'}`}>
            <span id="prefix" className="border-r border-ink/25 pr-3 font-bold">+91</span>
            <input id="mobile" type="tel" inputMode="numeric" autoComplete="tel-national"
              required readOnly={pending} aria-invalid={showError} aria-describedby="prefix mobile-error"
              placeholder={t("Enter your mobile number")} value={number}
              onBlur={onBlur}
              onChange={event => setNumber(event.target.value.replace(/[\s-]/g, ''))}
              className="min-h-14 min-w-0 flex-1 pl-3 outline-none placeholder:text-ink/70" />
          </div>
          <p id="mobile-error" aria-live="polite" className="min-h-7 pt-1 text-sm text-action">
            {t(showError ? 'Enter 10 digits starting with 6, 7, 8 or 9, without +91.' : error)}
          </p>
          <AuthSubmit disabled={!valid} pending={pending}>
            {t(pending ? 'Sending code...' : "Let's begin")}
          </AuthSubmit>
        </form>
        <p className="mt-4 flex items-start justify-center gap-2 text-sm">
          <ShieldCheck size={18} className="shrink-0" aria-hidden="true" />
          {t("Verify your number to access your business records.")}
        </p>
        <p className="mt-3 text-sm font-bold text-action">
          {t(connected ? 'Local demo. SMS and WhatsApp delivery are simulated.' : 'UI preview only. No code will be sent.')}
        </p>
      </main>
  )
}
