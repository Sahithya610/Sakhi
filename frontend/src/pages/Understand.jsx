import { Fragment, useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react'
import VoicePanel from '../features/voice/VoicePanel'
import { initialVoiceMode, voiceSession } from '../features/voice/voiceSession'
import { useReducedMotion } from 'motion/react'
import useSpeech from '../hooks/useSpeech'
import TransactionReviewCard from '../components/ui/TransactionReviewCard'
import TypingReply from '../components/ui/TypingReply'
import { ArrowUp, HandCoins, Mic, ReceiptText, ShoppingBag } from 'lucide-react'
import VoiceCompanion from '../components/ui/VoiceCompanion'
import ConversationHeader from '../components/layout/ConversationHeader'
import MessageBubble from '../components/ui/MessageBubble'
import ClarificationOptions from '../components/ui/ClarificationOptions'
import TransactionConfirmationCard from '../components/ui/TransactionConfirmationCard'
import Button from '../components/ui/Button'
import { beginConfirmation, completeConfirmation, followUp, newSession, submitMessage } from '../mocks/demoSession'

const starters = [
  { phrase: 'I sold something today', icon: ShoppingBag, color: 'bg-accent' },
  { phrase: 'I spent money on my business', icon: ReceiptText, color: 'bg-highlight' },
  { phrase: 'Someone paid me today', icon: HandCoins, color: 'bg-support' },
]

function VoiceCard({ onSpeak }) {
  return (
    <section className="rounded-panel bg-accent px-4 py-6 text-center sm:px-8">
      <p className="text-xs font-bold tracking-[0.16em] text-action">YOUR SPACE TO TALK</p>
      <h1 className="mt-2 text-3xl font-extrabold tracking-tight text-balance sm:text-4xl">
        What's on your mind today?
      </h1>
      <p className="mt-2 text-balance sm:text-lg">Big wins or little things — tell me how your business went today.</p>

      <button
        type="button"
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
        Speak naturally, just like you're talking to a friend.
      </p>
    </section>
  )
}

export default function Understand({ entry, locale, onHome }) {
  const speech = useSpeech(locale)
  const input = useRef(null)
  const log = useRef(null)
  const reducedMotion = useReducedMotion()
  const [conversation, setConversation] = useState(newSession)
  const { messages, options, state, typing, pending, error } = conversation
  const active = messages.length > 0
  const [draft, setDraft] = useState('')
  const [mode, dispatchVoice] = useReducer(voiceSession, entry, initialVoiceMode)
  const voiceMode = mode !== 'text'
  const panel = useRef(null)
  const focusDraft = useRef(false)

  useEffect(() => {
    if (!pending) return
    const timer = setTimeout(() => {
      setConversation(previous => completeConfirmation(previous, pending, reducedMotion))
    }, 550)
    return () => clearTimeout(timer)
  }, [pending, reducedMotion])

  useLayoutEffect(() => {
    if (voiceMode) {
      panel.current.scrollIntoView({ block: 'nearest' })
      return
    }
    if ((!messages.length && !focusDraft.current) || document.querySelector('dialog[open]')) return
    focusDraft.current = false
    input.current.focus({ preventScroll: true })
    input.current.form.scrollIntoView({ block: 'nearest' })
  }, [messages, voiceMode])

  useLayoutEffect(() => {
    if (!messages.length) return
    const area = log.current
    const last = messages.at(-1)
    if (!typing && (last.review || last.snapshot)) {
      const card = area.querySelector('article:last-of-type')
      // Keep Sakhi's confirmation visible above the summary, even on narrow screens.
      const start = last.snapshot || card.offsetHeight > area.clientHeight ? card.previousElementSibling : card
      const padding = start === card ? Math.min(12, (area.clientHeight - card.offsetHeight) / 2) : 12
      area.scrollTop = start.offsetTop - padding
    } else if (!typing && options?.length) {
      // On narrow screens keep the question visible even if its choices need scrolling.
      const question = area.lastElementChild.previousElementSibling
      area.scrollTop = question.offsetTop - 12
    } else {
      area.scrollTop = area.scrollHeight
    }
  }, [messages, typing, options, voiceMode])

  const finishReply = useCallback(() => {
    setConversation(previous => ({ ...previous, typing: false }))
  }, [])

  function updateDetails(details) {
    setConversation(previous => ({
      ...previous,
      error: null,
      state: { ...previous.state, details },
    }))
  }

  function handleVoice(action) {
    if (action === 'type' || action === 'end') focusDraft.current = true
    dispatchVoice(action)
  }

  function chooseStarter(phrase) {
    setDraft(phrase)
    input.current.focus()
    input.current.scrollIntoView({ block: 'nearest' })
  }

  function send(text, fromOption = false) {
    if (typing || pending) return
    setConversation(previous => submitMessage(previous, messages.length, text, reducedMotion))
    if (!fromOption) setDraft('')
  }

  function handleSubmit(event) {
    event.preventDefault()
    if (draft.trim()) send(draft.trim())
  }

  function resetConversation() {
    speech.stop()
    setConversation(newSession())
    dispatchVoice('reset')
    setDraft('')
    window.scrollTo(0, 0)
  }

  return (
    <div className={`mx-auto grid max-w-4xl grid-cols-1 ${voiceMode ? 'gap-3' : 'gap-6'}`}>
      {active || voiceMode ? (
        <ConversationHeader onReset={resetConversation} voiceMode={voiceMode} />
      ) : (
        <VoiceCard onSpeak={() => handleVoice('open')} />
      )}

      {active ? (
        <div
          ref={log}
          role="log"
          aria-label="Conversation messages"
          tabIndex={0}
          className={`conversation-log relative space-y-3 overflow-y-auto rounded-lg px-1 py-3 ${voiceMode
            ? 'h-[max(15rem,calc(100dvh-43rem))] lg:h-[max(15rem,calc(100dvh-36rem))]'
            : 'h-[max(13rem,calc(100dvh-28rem))] lg:h-[max(13rem,calc(100dvh-23rem))]'}`}
        >
          {messages.map(message => typing && message === messages.at(-1) ? (
            <TypingReply key={message.id} text={message.text} log={log} onFinish={finishReply} />
          ) : (
            <Fragment key={message.id}>
              <MessageBubble {...message} speech={speech} />
              {message.review && (
                <TransactionReviewCard
                  type={state.type}
                  details={state.details}
                  onUpdate={updateDetails}
                  confirming={Boolean(pending)}
                  disabled={typing || Boolean(pending)}
                  error={error}
                  onConfirm={() => setConversation(previous => beginConfirmation(previous, message.id))}
                />
              )}
              {message.confirmed && <p className="pl-10 text-sm font-bold">Confirmed for this demo</p>}
              {message.snapshot && (
                <>
                  <TransactionConfirmationCard snapshot={message.snapshot} />
                  <MessageBubble id={`follow-up-${message.id}`} role="assistant" text={followUp} speech={speech} />
                </>
              )}
              {message.closing && message === messages.at(-1) && <Button onClick={onHome}>Back to home</Button>}
            </Fragment>
          ))}
          {!typing && options?.length > 0 && (
            <ClarificationOptions key={messages.length} options={options} onSelect={text => send(text, true)} />
          )}
        </div>
      ) : !voiceMode && <section>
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
      </section>}

      {voiceMode ? (
        <div ref={panel}>
          <VoicePanel mode={mode} compact={active} dispatch={handleVoice} />
          {active && <p className="mt-2 text-center text-sm">Demo mode · Transactions are not permanently saved.</p>}
        </div>
      ) : <form onSubmit={handleSubmit}>
        <div className="flex items-end rounded-panel border border-ink/20 bg-white p-2 pl-4 has-[textarea:focus]:border-action has-[textarea:focus]:ring-1 has-[textarea:focus]:ring-action sm:gap-2 sm:pl-5">
          <textarea
            ref={input}
            autoFocus={entry === 'text'}
            aria-label="Message to SAKHI"
            aria-describedby="draft-status"
            placeholder={active ? 'Tell me in your own words...' : "Tell me what's on your mind..."}
            value={draft}
            onChange={event => setDraft(event.target.value)}
            rows={1}
            className="max-h-40 min-h-12 min-w-0 flex-1 resize-none scroll-my-16 rounded-lg py-3 placeholder:text-ink/75 focus-visible:outline-hidden [field-sizing:content]"
          />
          <button
            type="button"
            onClick={() => handleVoice('open')}
            aria-label="Speak instead of typing"
            className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full hover:bg-accent active:bg-highlight"
          >
            <Mic size={22} aria-hidden="true" />
          </button>
          <button
            type="submit"
            disabled={typing || Boolean(pending) || !draft.trim()}
            aria-label="Send message"
            className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full bg-action text-white enabled:hover:bg-action-hover disabled:cursor-not-allowed disabled:bg-accent disabled:text-action"
          >
            <ArrowUp aria-hidden="true" />
          </button>
        </div>
        <p id="draft-status" role="status" className="mt-3 text-center text-sm">
          {active ? 'Demo mode · Transactions are not permanently saved.' : "We'll review everything together before saving."}
        </p>
      </form>}
    </div>
  )
}
