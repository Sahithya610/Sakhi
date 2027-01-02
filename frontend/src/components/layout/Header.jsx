import { useTranslation } from '../../i18n/language'
import { Languages } from 'lucide-react'
import { languages } from '../../i18n/locales'
import Logo from '../ui/Logo'
import AccountControl from './AccountControl'

export default function Header({ locale, onLocaleChange, compact = false, account }) {
  const t = useTranslation()
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 py-5 sm:py-7">
      <div className={`${compact ? '' : 'lg:hidden'} ${account ? 'max-[360px]:[&>span>span]:hidden' : ''}`}><Logo /></div>
      {!compact && (
        <p className="order-last w-full font-heading text-lg font-bold sm:text-xl lg:order-first lg:w-auto">
          {t("Your business, in your words.")}
        </p>
      )}
      <div className="ml-auto flex items-start gap-2">
        <div>
        <label className="flex items-center gap-2 rounded-full border border-ink/30 bg-white/60 px-3">
          <Languages size={18} aria-hidden="true" />
          <span className="sr-only">{t("Preferred language")}</span>
          <select lang={locale} value={locale} onChange={event => onLocaleChange(event.target.value)}
            aria-describedby="interface" className="min-h-11 cursor-pointer text-sm font-bold">
            {languages.map(({ locale, name }) => (
              <option key={locale} value={locale} lang={locale}>{name}</option>
            ))}
          </select>
        </label>
        <p id="interface" className="mt-1 text-center text-xs">{t("Interface in English")}</p>
        </div>
        {account && <AccountControl {...account} />}
      </div>
      {account?.pending && <p role="status" className="order-last w-full text-center text-sm font-bold">
        {t(account.pending === 'logout' ? 'Logging out...' : 'Checking your session…')}
      </p>}
      {account?.error && <div role="alert" className="order-last flex w-full flex-wrap items-center justify-center gap-x-3 rounded-xl bg-accent px-3 py-1 text-sm font-bold">
        {t(account.error)}
        {account.retryLogout && <button type="button" onClick={account.onLogout}
          className="min-h-12 cursor-pointer text-action underline">{t("Retry logout")}</button>}
      </div>}
    </header>
  )
}
