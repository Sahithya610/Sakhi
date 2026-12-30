import { createContext, lazy, Suspense, useContext, useState } from 'react'
import { useTranslation } from '../../i18n/language'
import Button from '../ui/Button'

const Retry = createContext(null)

// Only catch module loading failures. Page errors and API requests stay separate.
export function lazyPage(load, fullScreen = false) {
  function LoadFailure() {
    const retry = useContext(Retry)
    const t = useTranslation()
    return (
      <div className="grid min-h-[60svh] place-content-center justify-items-center gap-4 p-6 text-center">
        <p role="alert">{t('This page couldn’t load. Check your connection and try again.')}</p>
        <Button onClick={retry}>{t('Try again')}</Button>
        <button className="min-h-12 cursor-pointer font-bold text-action underline"
          onClick={() => window.location.reload()}>{t('Reload app')}</button>
      </div>
    )
  }

  function createPage() {
    const page = lazy(() => load().catch(() => {
      // React caches the failure. Leave a fresh import for retry or re-entry.
      if (current === page) current = createPage()
      return { default: LoadFailure }
    }))
    return page
  }
  let current = createPage()
  return function LazyPage(props) {
    const t = useTranslation()
    const [Page, setPage] = useState(() => current)
    const retry = () => setPage(current)
    return (
      <Retry.Provider value={retry}>
        <Suspense fallback={
          <div role="status" className={`grid place-content-center p-6 text-center ${fullScreen ? 'min-h-svh' : 'min-h-[60svh]'}`}>
            <p className="loading-panel rounded-panel bg-ink/5 p-6">{t('Loading')}…</p>
          </div>
        }>
          <Page {...props} />
        </Suspense>
      </Retry.Provider>
    )
  }
}
