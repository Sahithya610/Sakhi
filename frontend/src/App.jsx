import { Language, useTranslation } from './i18n/language'
import { languageReady, loadLanguage, readLanguage, saveLanguage, translate } from './i18n/translate'
import { useEffect, useMemo, useRef, useState } from 'react'
import { lazyPage } from './components/layout/lazyPage'
import { createBusinessData } from './features/business/data'
import { createStockEntry } from './features/stock/entry'
import { createCheck } from './features/reconcile/flow'
import { createAuthFlow, startSessionCheck, watchExpiry } from './features/auth/authFlow'
import { resolveDestination } from './features/auth/navigation'
import SetupGate from './features/onboarding/SetupGate'
import AppLayout from './components/layout/AppLayout'
import Home from './pages/Home'
import ChooseLanguage from './pages/ChooseLanguage'
import { createAdvisor } from './features/decide/advisor'

const OnboardingPreview = import.meta.env.DEV ? lazyPage(() => import('./pages/Onboarding'), true) : null
const MobileAuth = lazyPage(() => import('./pages/MobileAuth'), true)
const PasswordAuth = lazyPage(() => import('./pages/PasswordAuth'), true)
const MyBusiness = lazyPage(() => import('./pages/MyBusiness'))
const Stock = lazyPage(() => import('./pages/Stock'))
const Reconcile = lazyPage(() => import('./pages/Reconcile'))
const Understand = lazyPage(() => import('./pages/Understand'))
const Decide = lazyPage(() => import('./pages/Decide'))

const loadingCopy = {
  'en-IN': ['Loading language…', 'Language unavailable. Try again'],
  'te-IN': ['భాష లోడ్ అవుతోంది…', 'భాష లోడ్ కాలేదు. మళ్లీ ప్రయత్నించండి'],
  'hi-IN': ['भाषा लोड हो रही है…', 'भाषा लोड नहीं हुई। फिर कोशिश करें'],
  'kn-IN': ['ಭಾಷೆ ಲೋಡ್ ಆಗುತ್ತಿದೆ…', 'ಭಾಷೆ ಲೋಡ್ ಆಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ'],
}

export default function App() {
  const [initial] = useState(() => readLanguage(null))
  const [requested, requestLanguage] = useState(initial)
  const [preference, setPreference] = useState(() => languageReady(requested) ? requested : null)
  const [failed, setFailed] = useState(false)
  const pending = requested !== preference
  const locale = preference ?? 'en-IN'
  const [preview, setPreview] = useState(() => import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview'))
  const isolated = ['auth', 'auth-local', 'onboarding'].includes(preview)
  function chooseLanguage(value) {
    setFailed(false)
    requestLanguage(value)
  }
  useEffect(() => {
    if (!pending || failed) return
    let current = true
    loadLanguage(requested).then(() => {
      if (!current) return
      saveLanguage(requested)
      setPreference(requested)
    }, () => {
      if (current) setFailed(true)
    })
    return () => { current = false }
  }, [requested, pending, failed])
  useEffect(() => {
    document.documentElement.lang = locale
    document.title = 'SAKHI | ' + translate(locale, 'Your business, in your words.')
  }, [locale])
  return <Language.Provider value={locale}>
    {preference || (isolated && !initial)
      ? <Application locale={locale} setLocale={chooseLanguage} preview={preview} exitPreview={() => setPreview(null)} />
      : !initial && <ChooseLanguage onChoose={chooseLanguage} />}
    {pending && <div lang={requested} role="status"
      className="fixed inset-x-0 top-4 z-50 mx-auto w-fit max-w-full rounded-xl bg-white px-4 py-3 shadow-sm">
      {failed ? <button type="button" onClick={() => setFailed(false)}>{loadingCopy[requested][1]}</button>
        : loadingCopy[requested][0]}
    </div>}
  </Language.Provider>
}

function Application({ locale, setLocale, preview, exitPreview }) {
  const t = useTranslation()
  const [destination, setView] = useState({ page: 'Home' })
  const main = useRef(null)

  const onboardingPreview = preview === 'onboarding'
  const offline = preview === 'auth' || onboardingPreview
  const [session, setSession] = useState({ status: offline ? 'guest' : 'checking' })
  const [flow] = useState(() => createAuthFlow(setSession, () => {
    setView({ page: 'Home' })
    window.scrollTo(0, 0)
  }))
  useEffect(() => {
    if (!offline) return startSessionCheck(flow)
  }, [flow, offline])
  useEffect(() => watchExpiry(session.identity, flow.expire), [session.identity, flow])
  const business = useMemo(() => createBusinessData(session.identity), [session.identity])
  useEffect(() => business?.clear, [business])
  const check = useMemo(() => business && createCheck(business), [business])
  useEffect(() => check?.clear, [check])
  const advisor = useMemo(() => business && createAdvisor(business), [business])
  useEffect(() => advisor?.clear, [advisor])

  const stock = useMemo(() => business && createStockEntry(business), [business])
  useEffect(() => stock?.clear, [stock])

  const account = session.identity && {
    name: session.identity.display_name || t('My account'),
    pending: session.pending,
    error: session.error,
    retryLogout: session.retryLogout,
    onLogout: flow.signOut,
  }

  const checking = session.status === 'checking'
  const feedback = checking ? (
    <p role="status" className="py-3 text-center text-sm">{t("Checking your session…")}</p>
  ) : session.status === 'check-error' ? (
    <div className="flex flex-wrap items-center justify-center gap-x-3 rounded-2xl bg-accent px-4 py-2 text-center">
      <p role="alert">{t("We couldn’t check your session. Check your connection and try again.")}</p>
      <button type="button" onClick={flow.restore} className="min-h-12 cursor-pointer font-bold text-action underline">
        {t("Try again")}
      </button>
    </div>
  ) : null

  function navigate(page, entry) {
    if (stock?.snapshot().busy || check?.snapshot().busy || advisor?.snapshot().busy) return
    setView({ page, entry })
    window.scrollTo(0, 0)
    main.current?.focus({ preventScroll: true })
  }

  const isolated = offline || preview === 'auth-local'
  const { page, entry } = resolveDestination(destination, session)

  function cancelLogin() {
    if (isolated) {
      const url = new URL(window.location.href)
      url.searchParams.delete('preview')
      window.history.replaceState(null, '', url)
      exitPreview()
    }
    if (session.status === 'guest') flow.reset()
    navigate('Home')
  }

  if (onboardingPreview) {
    return <OnboardingPreview locale={locale} onLocaleChange={setLocale} onHome={cancelLogin} />
  }

  if (feedback && (isolated || page === 'Session')) {
    return (
      <main className="mx-auto flex min-h-svh max-w-md flex-col items-center justify-center gap-3 px-4">
        {feedback}
        <button type="button" onClick={cancelLogin} className="min-h-12 cursor-pointer font-bold">
          {t("Back to Home")}
        </button>
      </main>
    )
  }

  if (page === 'Login' && !isolated) {
    return <PasswordAuth session={session} flow={flow} locale={locale}
      onLocaleChange={setLocale} onBack={cancelLogin} />
  }

  if (isolated) {
    return (
      <MobileAuth key={session.status} session={session} flow={flow} connected={!offline}
        locale={locale} onLocaleChange={setLocale} onBack={cancelLogin} />
    )
  }

  const layout = extra => (
    <AppLayout key={session.identity?.user_id} account={account} page={page} navigate={navigate}
      mainRef={main} locale={locale} onLocaleChange={setLocale}>
      {session.expired && <p role="status" className="mb-4 rounded-2xl bg-accent p-4">
        {t("Your session has ended. Sign in again when you’re ready to continue.")}
      </p>}
      {checking ? <span role="status" className="sr-only">{t("Checking your session…")}</span> : feedback}
      {page === 'Home' && <Home navigate={navigate} business={session.identity?.onboarding_required ? null : business} />}
      {page === 'My Business' && <MyBusiness business={business} />}
      {page === 'Stock' && entry !== 'review' && <Stock countRequest={entry} business={business} stock={stock} check={check} locale={locale} navigate={navigate} />}
      {page === 'Stock' && entry === 'review' && <Reconcile check={check} business={business} locale={locale} navigate={navigate} />}
      {page === 'Decide' && <Decide advisor={advisor} business={business} check={check} locale={locale} />}
      {page === 'Understand' && <Understand business={business} check={check} entry={entry} locale={locale} onHome={() => navigate('Home')}
        onCount={request => navigate('Stock', request)}
        onCosts={plan => {
          if (check?.snapshot().busy || advisor.snapshot().busy) return
          advisor.openCosts(false, plan)
          navigate('Decide')
        }}
        onOrder={proposal => {
          if (check?.snapshot().busy || advisor.snapshot().busy) return
          advisor.propose(proposal)
          navigate('Decide')
        }} />}
      {extra}
    </AppLayout>
  )
  if (page === 'Home') return layout()

  return (
    <SetupGate key={session.identity.user_id} identity={session.identity} account={account} business={business}
      verifySetup={flow.verifySetup} locale={locale} onLocaleChange={setLocale}
      onHome={() => navigate('Home')} page={page}>
      {layout}
    </SetupGate>
  )
}
