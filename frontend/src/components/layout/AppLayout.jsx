import { Language } from '../../i18n/language'
import { translate } from '../../i18n/translate'
import Sidebar from './Sidebar'
import Header from './Header'
import MobileNavigation from './MobileNavigation'

export default function AppLayout({ page, navigate, mainRef, locale, onLocaleChange, account, children }) {
  return (
    <Language.Provider value={locale}>
    <div lang={locale} className="flex min-h-dvh flex-col lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <Sidebar page={page} navigate={navigate} />
      <div className="mx-auto w-full max-w-6xl px-4 pb-8 sm:px-8 xl:px-12">
        <Header account={account} locale={locale} onLocaleChange={onLocaleChange} />
        <main tabIndex={-1} ref={mainRef} aria-label={translate(locale, page)} className="outline-none">
          {children}
        </main>
      </div>
      <MobileNavigation page={page} navigate={navigate} />
    </div>
    </Language.Provider>
  )
}
