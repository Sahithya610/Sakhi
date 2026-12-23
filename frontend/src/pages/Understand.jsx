import { useRef, useState } from 'react'
import { ArrowUp, HandCoins, Mic, ReceiptText, ShoppingBag } from 'lucide-react'
import VoiceCompanion from '../components/ui/VoiceCompanion'

const starters = [
  { phrase: 'I sold something today', icon: ShoppingBag, color: 'bg-accent' },
  { phrase: 'I spent money on my business', icon: ReceiptText, color: 'bg-highlight' },
  { phrase: 'Someone paid me today', icon: HandCoins, color: 'bg-support' },
]

const voiceNotice = 'Recording isn’t available yet. You can type a message instead.'

function VoiceCard({ focusMic, onSpeak, showNotice }) {
  return (
    <section className="rounded-panel bg-accent px-4 py-6 text-center sm:px-8">
      <p className="text-xs font-bold tracking-[0.16em] text-action">YOUR SPACE TO TALK</p>
      <h1 className="mt-2 text-3xl font-extrabold tracking-tight text-balance sm:text-4xl">
        What's on your mind today?
      </h1>
      <p className="mt-2 text-balance sm:text-lg">Big wins or little things — tell me how your business went today.</p>

      <button
        type="button"
        autoFocus={focusMic}
        onClick={onSpeak}
        className="group mx-auto mt-3 flex cursor-pointer flex-col items-center gap-6 rounded-panel px-4 pt-5 pb-1 font-heading text-lg font-bold hover:text-action motion-safe:transition motion-safe:active:scale-95"
      >
        <span className="size-20 rounded-full ring-[16px] ring-primary/15 group-hover:ring-primary/25 sm:size-24">
          <VoiceCompanion>
            <Mic className="size-1/2 text-white" strokeWidth={1.8} />
          </VoiceCompanion>
        </span>
        Tap to talk to SAKHI
      </button>
      <p className="mt-2 text-balance">Your language. Your words. Your pace.</p>
      <p role="status" className="mt-3 text-sm text-balance">
        {showNotice ? voiceNotice : "Speak naturally, just like you're talking to a friend."}
      </p>
    </section>
  )
}

export default function Understand({ entry }) {
  const input = useRef(null)
  const [draft, setDraft] = useState('')
  const [notice, setNotice] = useState(null)

  function handleSpeak(event) {
    setNotice(event.currentTarget.form ? 'composerVoice' : 'cardVoice')
  }

  function updateDraft(value) {
    setDraft(value)
    setNotice(null)
  }

  function chooseStarter(phrase) {
    updateDraft(phrase)
    input.current.focus()
    input.current.scrollIntoView({ block: 'nearest' })
  }

  function handleSubmit(event) {
    event.preventDefault()
    if (draft.trim()) setNotice('send')
  }

  return (
    <div className="mx-auto grid max-w-4xl grid-cols-1 gap-6">
      <VoiceCard focusMic={entry === 'voice'} onSpeak={handleSpeak} showNotice={notice === 'cardVoice'} />

      <section>
        <h2 className="mb-3 text-xl tracking-tight">Not sure where to start?</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          {starters.map(({ phrase, icon: Icon, color }) => (
            <button
              key={phrase}
              type="button"
              onClick={() => chooseStarter(phrase)}
              className="flex min-h-12 cursor-pointer items-center gap-3 rounded-2xl border border-ink/15 bg-white/75 p-3 text-left font-medium text-ink hover:border-action hover:bg-white active:border-ink motion-safe:transition motion-safe:active:scale-[0.98]"
            >
              <span className={`shrink-0 rounded-full p-2.5 ${color}`}>
                <Icon size={20} aria-hidden="true" />
              </span>
              {phrase}
            </button>
          ))}
        </div>
      </section>

      <form onSubmit={handleSubmit}>
        <div className="flex items-end rounded-panel border border-ink/20 bg-white p-2 pl-4 focus-within:border-action sm:gap-2 sm:pl-5">
          <textarea
            ref={input}
            autoFocus={entry === 'text'}
            aria-label="Message to SAKHI"
            aria-describedby="draft-status"
            placeholder="Tell me what's on your mind..."
            value={draft}
            onChange={event => updateDraft(event.target.value)}
            rows={1}
            className="max-h-40 min-h-12 min-w-0 flex-1 resize-none scroll-my-16 rounded-lg py-3 placeholder:text-ink/75 [field-sizing:content]"
          />
          <button
            type="button"
            onClick={handleSpeak}
            aria-label="Speak instead of typing"
            className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full hover:bg-accent active:bg-highlight"
          >
            <Mic size={22} aria-hidden="true" />
          </button>
          <button
            type="submit"
            disabled={!draft.trim()}
            aria-label="Send message"
            className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full bg-action text-white enabled:hover:bg-action-hover disabled:cursor-not-allowed disabled:bg-accent disabled:text-action"
          >
            <ArrowUp aria-hidden="true" />
          </button>
        </div>
        <p id="draft-status" role="status" className="mt-3 text-center text-sm">
          {notice === 'send' && 'Sending isn’t available yet. Nothing was sent or saved.'}
          {notice === 'composerVoice' && voiceNotice}
          {notice !== 'send' && notice !== 'composerVoice' && "We'll review everything together before saving."}
        </p>
      </form>
    </div>
  )
}
