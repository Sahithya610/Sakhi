import { ArrowRight } from 'lucide-react'
import Logo from '../components/ui/Logo'
import { languages } from '../i18n/locales'

export default function ChooseLanguage({ onChoose }) {
  return (
    <main className="grid min-h-svh place-items-center bg-canvas px-5 py-10 text-ink">
      <div className="w-full max-w-md text-center motion-safe:animate-[arrive_360ms_ease-out]">
        <Logo />
        <h1 className="my-8 space-y-2 text-xl font-bold leading-relaxed sm:my-10 sm:text-2xl">
          {languages.map(({ locale, heading }) => (
            <span key={locale} className="block" lang={locale}>{heading}</span>
          ))}
        </h1>
        <div className="grid gap-4">
          {languages.map(({ locale, name, symbol, color }) => (
            <button key={locale} type="button" lang={locale} onClick={() => onChoose(locale)}
              className={`flex min-h-20 cursor-pointer items-center gap-4 rounded-panel px-5 py-4 text-xl font-bold hover:shadow-panel motion-safe:transition-shadow ${color}`}>
              <span aria-hidden="true" className="grid size-12 place-items-center rounded-full bg-white/70 text-2xl">{symbol}</span>
              {name}
              <ArrowRight aria-hidden="true" className="ml-auto" />
            </button>
          ))}
        </div>
      </div>
    </main>
  )
}
