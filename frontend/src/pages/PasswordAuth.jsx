import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Eye, EyeOff } from 'lucide-react'
import Header from '../components/layout/Header'
import AuthSubmit from '../components/ui/AuthSubmit'
import { passwordErrors } from '../features/auth/passwordFields'
import { useTranslation } from '../i18n/language'
import steps from '../assets/sakhi-dream-steps.gif'
import still from '../assets/sakhi-dream-steps-still.png'

function Field({ name, label, autoComplete, hint, error, pending }) {
  const t = useTranslation()
  const [visible, setVisible] = useState(false)
  const secret = name !== 'username'
  const Icon = visible ? EyeOff : Eye
  const toggle = name === 'confirmation'
    ? (visible ? 'Hide repeated password' : 'Show repeated password')
    : (visible ? 'Hide password' : 'Show password')
  return (
    <div>
      <label className="font-bold" htmlFor={name}>{t(label)}</label>
      <div className={`mt-1 flex items-center rounded-2xl border bg-white pl-4 pr-1 focus-within:border-action focus-within:ring-4 focus-within:ring-primary/20 motion-safe:transition-shadow ${error ? 'border-action' : 'border-ink/40'}`}>
        <input id={name} name={name} type={secret && !visible ? 'password' : 'text'}
          required readOnly={pending} autoComplete={autoComplete} autoCapitalize="none" spellCheck={false}
          aria-invalid={Boolean(error)} aria-describedby={error || hint ? name + '-help' : undefined}
          className="min-h-13 min-w-0 flex-1 outline-none" />
        {secret && <button type="button" aria-label={t(toggle)} aria-controls={name}
          className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full hover:bg-accent"
          onClick={() => setVisible(!visible)}>
          <Icon size={20} aria-hidden="true" />
        </button>}
      </div>
      <p id={name + '-help'} aria-live="polite" className={`text-sm empty:hidden mt-1 ${error ? 'text-action' : 'text-ink/80'}`}>
        {t(error || hint)}
      </p>
    </div>
  )
}

export default function PasswordAuth({ locale, onLocaleChange, session, flow, onBack }) {
  const t = useTranslation()
  const [registering, setRegistering] = useState(false)
  const [errors, setErrors] = useState({})
  const heading = useRef(null)
  const pending = Boolean(session.pending)
  const title = registering ? 'Create account' : 'Sign in'

  useEffect(() => {
    window.scrollTo(0, 0)
    heading.current.focus({ preventScroll: true })
  }, [registering])

  function submit(event) {
    event.preventDefault()
    if (pending) return
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    const problems = passwordErrors(values, registering)
    setErrors(problems)
    const first = Object.keys(problems)[0]
    if (first) {
      form.elements.namedItem(first).focus()
      return
    }
    const authenticate = registering ? flow.register : flow.login
    authenticate(values.username.trim().toLowerCase(), values.password)
  }

  function clearField(event) {
    flow.clearError()
    const { name } = event.target
    setErrors(previous => {
      const next = { ...previous }
      delete next[name]
      if (name === 'password') delete next.confirmation
      return next
    })
  }

  return (
    <div className="mx-auto flex min-h-svh max-w-6xl flex-col px-4 pb-8 sm:px-8">
      <Header compact locale={locale} onLocaleChange={onLocaleChange} />
      <button type="button" disabled={pending} onClick={onBack}
        className="flex min-h-12 cursor-pointer items-center gap-2 self-start rounded-full px-2 font-bold hover:text-action">
        <ArrowLeft size={20} aria-hidden="true" /> {t('Back')}
      </button>
      <main className="mx-auto my-auto w-full max-w-sm text-center">
        <picture>
          <source media="(prefers-reduced-motion: reduce)" srcSet={still} />
          <img src={steps} width="362" height="362" alt="" className="mx-auto w-[clamp(6rem,18svh,12rem)]" />
        </picture>
        <h1 ref={heading} tabIndex={-1} className="text-3xl font-extrabold tracking-tight sm:text-4xl">{t(title)}</h1>
        <p className="mt-2">{t(registering ? "Let's take the first step together." : 'Your business, in your words.')}</p>
        {session.expired && <p role="status" className="mt-3 text-action">{t('Your session has ended. Sign in again to continue.')}</p>}
        <form key={title} method="post" noValidate onSubmit={submit} onChange={clearField} className="mt-5 space-y-4 text-left">
          <Field name="username" label="Username" autoComplete="username" error={errors.username} pending={pending}
            hint={registering ? 'Use 3–32 English letters, numbers or underscores.' : undefined} />
          <Field name="password" label="Password" autoComplete={registering ? 'new-password' : 'current-password'}
            error={errors.password} pending={pending} hint={registering ? 'Use 15–128 characters. Spaces alone won’t work.' : undefined} />
          {registering && <Field name="confirmation" label="Confirm password" autoComplete="new-password"
            error={errors.confirmation} pending={pending} />}
          {session.error && <p className="text-action" role="alert">{t(session.error)}</p>}
          <AuthSubmit pending={pending}>
            {t(pending ? (registering ? 'Creating account…' : 'Signing in…') : title)}
          </AuthSubmit>
        </form>
        <button type="button" disabled={pending} className="mt-2 min-h-12 cursor-pointer font-bold text-action underline underline-offset-4"
          onClick={() => {
            flow.clearError()
            setErrors({})
            setRegistering(!registering)
          }}>
          {t(registering ? 'Already have an account? Sign in' : 'New to SAKHI? Create an account')}
        </button>
      </main>
    </div>
  )
}
