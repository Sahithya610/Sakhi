import { useState } from 'react'
import { ArrowRight, Languages, RotateCcw } from 'lucide-react'
import Button from '../components/ui/Button'

const greetings = [
  { lang: 'en', name: 'English', text: 'Welcome!' },
  { lang: 'te', name: 'Telugu', text: 'స్వాగతం!' },
  { lang: 'hi', name: 'Hindi', text: 'स्वागत है!' },
  { lang: 'kn', name: 'Kannada', text: 'ಸ್ವಾಗತ!' },
]

const palette = [
  ['Primary coral', 'bg-primary', '#C76850'],
  ['Deep forest', 'bg-ink', '#34463D'],
  ['Warm cream', 'bg-canvas', '#FFF9F3'],
  ['Soft sage', 'bg-support', '#DCEBDD'],
  ['Soft peach', 'bg-accent', '#F8DED3'],
  ['Butter yellow', 'bg-highlight', '#F5E8BF'],
]

export default function DesignPreview() {
  const [index, setIndex] = useState(0)
  const greeting = greetings[index]
  const next = (index + 1) % greetings.length

  return (
    <main className="mx-auto max-w-6xl px-5 py-7 sm:px-10 lg:py-12">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/15 pb-6">
        <span className="font-heading text-3xl font-extrabold tracking-widest">SAKHI</span>
        <span className="rounded-full bg-accent px-4 py-2 text-sm font-medium">
          Design system · Temporary preview
        </span>
      </header>

      <div className="grid items-center gap-9 py-12 md:grid-cols-[1.3fr_1fr] lg:gap-20 lg:py-20">
        <section>
          <h1 className="text-4xl leading-tight font-extrabold tracking-tight sm:text-5xl lg:text-6xl">
            Your business,<br />
            <span className="text-action">in your words.</span>
          </h1>
          <p className="mt-5 max-w-md text-lg leading-relaxed">
            A simple welcome can feel different in every language.
            Try a greeting in English, Telugu, Hindi or Kannada.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Button onClick={() => setIndex(next)}>
              Try {greetings[next].name} <ArrowRight size={18} aria-hidden="true" />
            </Button>
            <Button variant="secondary" onClick={() => setIndex(0)}>
              <RotateCcw size={16} aria-hidden="true" /> Reset
            </Button>
          </div>
        </section>

        <section className="rounded-panel bg-support p-7 shadow-panel lg:p-10">
          <h2 className="flex items-center gap-3">
            <span className="rounded-full bg-canvas p-3"><Languages aria-hidden="true" /></span>
            Language sample
          </h2>
          <div aria-live="polite" aria-atomic="true" className="mt-8">
            <p lang={greeting.lang} className="font-heading text-3xl leading-relaxed font-bold lg:text-4xl">
              {greeting.text}
            </p>
            <p className="mt-2">{greeting.name} · {index + 1} of {greetings.length}</p>
          </div>
        </section>
      </div>

      <section className="border-t border-ink/15 pt-7">
        <h2 className="text-2xl">Brand colours</h2>
        <ul className="mt-5 grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-3 lg:grid-cols-6">
          {palette.map(([name, color, hex]) => (
            <li key={name}>
              <div className={`mb-3 h-24 rounded-2xl border border-ink/15 ${color}`} />
              <p className="font-bold">{name}</p>
              <p className="mt-1 font-mono text-sm">{hex}</p>
            </li>
          ))}
        </ul>
      </section>
    </main>
  )
}
