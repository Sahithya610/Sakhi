import { ArrowUpRight, BookOpen, Keyboard, Mic, Sprout } from 'lucide-react'
import sakhiGrowth from '../assets/sakhi-growth.gif'
import Button from '../components/ui/Button'
import { features } from '../constants/navigation'

function FeatureArt({ name }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 100 72" className="w-24" stroke="currentColor" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" fill="var(--color-canvas)">
      {name === 'Understand' && <>
        <path fill="var(--color-primary)" d="M39 21Q83 8 84 34Q86 47 76 50L80 62L60 54Q32 56 39 21Z"/>
        <path d="M25 47L15 58L16 41C-7 5 60-6 62 24Q64 49 25 47Z"/>
        <path d="M22 25v4m7-10v15m7-21v26m7-20v15m7-10v4"/>
      </>}
      {name === 'Reconcile' && <>
        <path d="M10 12L45 6L51 53L44 50L38 56L31 52L24 59L17 55Z"/>
        <path d="M20 23L36 20M22 31L33 29M48 20L81 25L75 65L41 60Z"/>
        <circle cx="65" cy="43" r="15" fill="var(--color-highlight)"/>
        <path d="M58 43L63 48L73 37"/>
      </>}
      {name === 'Decide' && <>
        <circle cx="58" cy="28" r="21" fill="var(--color-primary)" stroke="none"/>
        <path d="M7 58Q29 19 57 58M34 58Q67 8 92 58Z"/>
        <path d="M26 37V7L47 13L26 21M55 58Q72 52 58 47Q49 44 65 36" fill="var(--color-accent)"/>
      </>}
    </svg>
  )
}

export default function Home({ navigate }) {
  const openUnderstand = () => navigate('Understand')

  return (
    <div className="grid gap-8 motion-safe:animate-[arrive_350ms_ease-out]">
      <section className="grid items-center rounded-panel bg-accent px-6 sm:px-8 md:grid-cols-[1.3fr_1fr] xl:px-12">
        <div className="pt-6 pb-3 sm:pt-8 md:pb-8">
          <h1 className="text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl xl:text-5xl">
            Hello, I’m <span className="text-action">Sakhi.</span>
          </h1>
          <p className="mt-3 max-w-sm text-lg">What happened in your business today? Start with a few words.</p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button onClick={openUnderstand}><Mic size={19} aria-hidden="true" />Talk to SAKHI</Button>
            <Button variant="secondary" onClick={openUnderstand}><Keyboard size={19} aria-hidden="true" />Type instead</Button>
          </div>
        </div>
        <div className="hero-art mx-auto w-full max-w-60 self-end md:mt-3 md:max-w-80">
          <img
            src={sakhiGrowth}
            alt="Woman in a sari at a table with coins and a savings jar"
            className="h-auto w-full object-contain"
          />
        </div>
      </section>

      <section>
        <h2 className="mb-4 text-2xl tracking-tight">How can I help?</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          {features.map(item => (
            <button key={item.name} onClick={() => navigate(item.name)}
              className={`flex cursor-pointer flex-col items-start rounded-panel p-5 text-left hover:shadow-panel motion-safe:transition motion-safe:hover:-translate-y-1 ${item.color}`}>
              <span className="mb-3 flex w-full justify-between">
                <FeatureArt name={item.name} />
                <ArrowUpRight aria-hidden="true" className="size-9 rounded-full bg-canvas/80 p-2" />
              </span>
              <span className="font-heading text-xl font-bold">{item.name}</span>
              <span className="mt-1">{item.description}</span>
            </button>
          ))}
        </div>
      </section>

      <section>
        <h2 className="mb-4 text-2xl tracking-tight">Business overview</h2>
        <div className="flex flex-wrap items-center gap-5 rounded-panel border border-ink/15 bg-white/60 p-6">
          <div aria-hidden="true" className="relative grid size-16 place-items-center rounded-full bg-support">
            <BookOpen size={32} /><Sprout className="absolute -top-1 right-0 bg-support rounded-full" />
          </div>
          <div>
            <h3 className="text-lg">No confirmed transactions yet</h3>
            <p>Once you confirm a transaction, it will appear here.</p>
          </div>
        </div>
      </section>
    </div>
  )
}
