import { Languages } from 'lucide-react'
import Logo from '../ui/Logo'

export default function Header() {
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 py-5 sm:py-7">
      <div className="lg:hidden"><Logo /></div>
      <p className="order-last w-full font-heading text-lg font-bold sm:text-xl lg:order-first lg:w-auto">
        Your business, in your words.
      </p>
      <div>
        <label className="flex items-center gap-2 rounded-full border border-ink/30 bg-white/60 px-3">
          <Languages size={18} aria-hidden="true" />
          <span className="sr-only">Preferred language</span>
          <select aria-describedby="interface" className="min-h-11 cursor-pointer text-sm font-bold">
            <option>English</option>
            <option lang="te">తెలుగు</option>
            <option lang="hi">हिन्दी</option>
          </select>
        </label>
        <p id="interface" className="mt-1 text-center text-xs">Interface in English</p>
      </div>
    </header>
  )
}
