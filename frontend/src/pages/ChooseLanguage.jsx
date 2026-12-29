import { ArrowRight } from 'lucide-react'
import Logo from '../components/ui/Logo'

const choices = [
  { locale: 'en-IN', name: 'English', symbol: 'A', color: 'bg-accent' },
  { locale: 'te-IN', name: 'తెలుగు', symbol: 'అ', color: 'bg-support' },
  { locale: 'hi-IN', name: 'हिन्दी', symbol: 'अ', color: 'bg-highlight' },
]

export default function ChooseLanguage({ onChoose }) {
  return (
    <main className="grid min-h-svh place-items-center bg-canvas px-5 py-10 text-ink">
      <div className="w-full max-w-md text-center motion-safe:animate-[arrive_360ms_ease-out]">
        <Logo />
        <h1 className="my-8 space-y-2 text-xl font-bold leading-relaxed sm:my-10 sm:text-2xl">
          <span className="block" lang="en">Choose your language</span>
          <span className="block" lang="te">మీ భాషను ఎంచుకోండి</span>
          <span className="block" lang="hi">अपनी भाषा चुनें</span>
        </h1>
        <div className="grid gap-4">
          {choices.map(({ locale, name, symbol, color }) => (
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
