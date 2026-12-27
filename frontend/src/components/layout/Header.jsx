import { Languages } from 'lucide-react'
import Logo from '../ui/Logo'

export default function Header({ locale, onLocaleChange, compact = false }) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 py-5 sm:py-7">
      <div className={compact ? '' : 'lg:hidden'}><Logo /></div>
      {!compact && (
        <p className="order-last w-full font-heading text-lg font-bold sm:text-xl lg:order-first lg:w-auto">
          Your business, in your words.
        </p>
      )}
      <div>
        <label className="flex items-center gap-2 rounded-full border border-ink/30 bg-white/60 px-3">
          <Languages size={18} aria-hidden="true" />
          <span className="sr-only">Preferred language</span>
          <select value={locale} onChange={event => onLocaleChange(event.target.value)}
            aria-describedby="interface" className="min-h-11 cursor-pointer text-sm font-bold">
            <option value="en-IN">English</option>
            <option value="te-IN" lang="te">తెలుగు</option>
            <option value="hi-IN" lang="hi">हिन्दी</option>
          </select>
        </label>
        <p id="interface" className="mt-1 text-center text-xs">Interface in English</p>
      </div>
    </header>
  )
}
