import { useTranslation } from '../../i18n/language'
import { useEffect, useRef, useState } from 'react'
import Header from '../../components/layout/Header'
import Button from '../../components/ui/Button'
import { lazyPage } from '../../components/layout/lazyPage'
import { mergeSaved, readSetup, submitSetup } from './setup'

const ReadyStock = lazyPage(() => import('./ReadyStock'), true)
const Onboarding = lazyPage(() => import('../../pages/Onboarding'), true)
const cashProgress = 'Saving your opening cash...'

// The backend flag checks business existence only. An active product is also
// required, including after a reload between the two creation requests.
export default function SetupGate({ identity, account, verifySetup, page, children, business, ...screen }) {
  const t = useTranslation()
  const [records, setRecords] = useState(null)
  const [mode, setMode] = useState('loading')
  const [message, setMessage] = useState('')
  const [progress, setProgress] = useState('')
  const [draft, setDraft] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const request = useRef(null)
  const owner = identity.user_id
  const required = identity.onboarding_required
  useEffect(() => business?.onSetup?.(setRecords), [business])

  useEffect(() => {
    if (mode !== 'loading') return
    const controller = new AbortController()
    const { signal } = controller
    const timer = setTimeout(async () => {
      try {
        const saved = await business.setup()
        if (signal.aborted) return
        setRecords(saved)
        setMode(!required && saved.product ? 'ready' : 'form')
      } catch (error) {
        if (signal.aborted) return
        setMessage(error.code === 'multiple_businesses'
          ? 'More than one business is linked to this account. Please contact support before continuing.'
          : 'We couldn’t check your business details. Please try again.')
        setMode('error')
      }
    }, 0)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [mode, business, required])

  useEffect(() => () => request.current?.abort(), [])

  useEffect(() => {
    if (mode !== 'success') return
    const timer = setTimeout(() => setMode('ready'), 1200)
    return () => clearTimeout(timer)
  }, [mode])

  async function submit(answers, checkOnly) {
    if (request.current || account.pending) return
    const controller = new AbortController()
    request.current = controller
    const { signal } = controller
    let stage = ''
    function report(text) {
      stage = text
      if (!signal.aborted) setProgress(text)
    }
    try {
      if (checkOnly) {
        report('Checking saved details...')
        const saved = await readSetup(owner, signal)
        if (signal.aborted) return
        setRecords(saved)
        setDraft(mergeSaved(answers, saved))
        setAttempt(value => value + 1)
        setMessage(saved.business?.opening_cash != null
          ? 'Review the saved details below. Existing opening cash cannot be changed here.'
          : answers.confirmed !== null
            ? 'Opening cash is not recorded. Review the amount before trying again, or edit it to skip.'
            : 'Review the details below. Only missing information will be submitted.')
        setMode('form')
        return
      }
      business.clear()
      const saved = await submitSetup(answers, owner, signal, report)
      signal.throwIfAborted()
      await verifySetup(signal)
      if (signal.aborted) return
      setRecords(saved)
      setDraft(null)
      setMode(records.product ? 'success' : 'stock')
    } catch (error) {
      if (signal.aborted) return
      if (error.status === 401) {
        setMessage('Your session has ended. Return Home and sign in again.')
        setMode('error')
        return
      }
      setMessage(stage === cashProgress
        ? 'We couldn’t confirm your opening cash. Check what was saved before trying again.'
        : 'We couldn’t confirm all your details. Check what was saved before continuing.')
      setMode('recovery')
    } finally {
      if (!signal.aborted) setProgress('')
      request.current = null
    }
  }

  function signOut() {
    if (request.current) {
      request.current.abort()
      setProgress('')
      setMode('recovery')
      setMessage('Setup was interrupted. Check what was saved before continuing.')
    }
    account.onLogout()
  }

  if (mode === 'ready' && !required) {
    return children(page === 'My Business' && records.business.opening_cash === null && (
      <div className="mt-5 text-center">
        <p className="mb-3">{t("Opening cash hasn’t been provided.")}</p>
        <Button variant="secondary" onClick={() => {
          setMessage('')
          setMode('form')
        }}>{t("Review opening cash")}</Button>
      </div>
    ))
  }

  if (records && mode !== 'success' && mode !== 'stock') {
    return <Onboarding key={attempt} {...screen} account={{ ...account, onLogout: signOut }}
      records={records} draft={draft} busy={Boolean(progress || account.pending)}
      progress={progress} message={message} recovery={mode === 'recovery'} onSubmit={submit} />
  }

  return (
    <div className="mx-auto flex min-h-svh max-w-6xl flex-col px-4 pb-10 sm:px-8">
      <Header compact account={account} locale={screen.locale} onLocaleChange={screen.onLocaleChange} />
      <main className="mx-auto my-auto max-w-md text-center">
        {mode === 'stock' ? <ReadyStock product={records.product} business={business}
          finish={() => setMode('ready')} /> : mode === 'success' ? (
          <div role="status" className="rounded-panel bg-support p-8">
            <h1 className="text-3xl">{t("Your business is ready!")}</h1>
          </div>
        ) : mode === 'error' ? (
          <>
            <p role="alert" className="mb-5">{t(message)}</p>
            <Button onClick={() => { setMessage(''); setMode('loading') }}>{t("Try again")}</Button>
          </>
        ) : <p role="status">{t("Checking your business details…")}</p>}
        {mode !== 'success' && mode !== 'stock' && <button onClick={screen.onHome} className="mx-auto mt-4 block min-h-12 cursor-pointer font-bold text-action">{t("Back to Home")}</button>}
      </main>
    </div>
  )
}
