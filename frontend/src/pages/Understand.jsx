import { useTranslation } from '../i18n/language'
import { assistantText } from '../i18n/translate'
import { queryOnly, queryText } from '../features/understand/queryAnswers'
import { copy } from '../features/understand/guidanceCopy'
import { spokenGuidance } from '../features/understand/guidance'
import SpeakerControl from '../components/ui/SpeakerControl'
import { useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react'
import VoiceInput from '../features/voice/VoiceInput'
import { pausesVoice } from '../features/voice/turns'
import { initialVoiceMode, voiceSession } from '../features/voice/voiceSession'
import { useReducedMotion } from 'motion/react'
import useSpeech from '../hooks/useSpeech'
import TypingReply from '../components/ui/TypingReply'
import { ArrowUp, HandCoins, Mic, PackagePlus, RefreshCw, ReceiptText, ShoppingBag, Lightbulb, ChartColumn } from 'lucide-react'
import VoiceCompanion from '../components/ui/VoiceCompanion'
import ConversationHeader from '../components/layout/ConversationHeader'
import MessageBubble from '../components/ui/MessageBubble'

import { createComposerSession, idle, stockChoices, stockStarter } from '../features/understand/conversation'
import Clarification from '../features/understand/Clarification'
import useProducts from '../features/understand/useProducts'
import DraftReview from '../features/understand/DraftReview'
import TransactionConfirmationCard from '../components/ui/TransactionConfirmationCard'
import ClarificationOptions from '../components/ui/ClarificationOptions'
import Button from '../components/ui/Button'
import { reviewPolicy, selectedDraft } from '../features/understand/review'
import { questionText } from '../features/understand/questionText'
import { blocksReplacement, transcriptState } from '../features/understand/transcript'
import { reviewNarration } from '../features/understand/readBack'
import ActivityReview, { Proposals } from '../features/understand/ActivityReview'
import InlineCount from '../features/understand/InlineCount'
import { stockLabels, stockOptions, stockText } from '../features/understand/stockIntent'

function useReplyReveal(message) {
  const [revealed, setRevealed] = useState(null)
  const finishReply = useCallback(() => setRevealed(message), [message])
  return { revealed, finishReply }
}

function displayText(message, locale, narration) {
  if (message.role !== 'assistant') return message.text
  if (message.stock) return stockText(message.stock, locale)
  if (queryOnly(message.batch)) return queryText(message.batch, locale)
  if (message.question && message.batch?.drafts.length === 1) return questionText(message.question, locale)
  return narration ?? assistantText(locale, message.text)
}

const starters = [
  { phrase: 'I sold something today', icon: ShoppingBag, color: 'bg-accent' },
  { phrase: 'I spent money on my business', icon: ReceiptText, color: 'bg-highlight' },
  { phrase: 'Someone paid me today', icon: HandCoins, color: 'bg-support' },
  { phrase: stockStarter, icon: PackagePlus, color: 'bg-accent' },
  { phrase: copy.ask, icon: ChartColumn, color: 'bg-highlight' },
  { phrase: copy.start, icon: Lightbulb, color: 'bg-support' },
]

function VoiceCard({ onSpeak }) {
  const t = useTranslation()
  return (
    <section className="rounded-panel bg-accent px-4 py-6 text-center sm:px-8">
      <p className="text-xs font-bold tracking-[0.16em] text-action">{t("YOUR SPACE TO TALK")}</p>
      <h1 className="mt-2 text-3xl font-extrabold tracking-tight text-balance sm:text-4xl">
        {t("What's on your mind today?")}
      </h1>
      <p className="mt-2 text-balance sm:text-lg">{t("Big wins or little things — tell me how your business went today.")}</p>

      {onSpeak && (
        <>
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
            {t("Tap to talk to SAKHI")}
          </button>
          <p className="mt-2 text-balance">{t("Your language. Your words. Your pace.")}</p>
          <p role="status" className="mt-3 text-sm text-balance">
            {t("Speak naturally, just like you're talking to a friend.")}
          </p>
        </>
      )}
    </section>
  )
}

export default function Understand({ entry, locale, onHome, business, check, onOrder, onCount, onCosts }) {
  const t = useTranslation()
  const speech = useSpeech(locale)
  const input = useRef(null)
  const log = useRef(null)
  const reducedMotion = useReducedMotion()
  const [{ messages, phase, correction, issues, review, summaryError }, setConversation] = useState(idle)
  const [draft, setDraft] = useState('')
  const [{ session, submitTyped }] = useState(() => createComposerSession(setConversation, setDraft, business))
  const last = messages.at(-1)
  const advice = queryOnly(last?.batch) && last.batch.answers.find(a => a.state === 'guidance')
  const [countFor, setCountFor] = useState(null)
  const guidedCount = Boolean(advice && countFor === last)
  const counting = guidedCount || (last?.stock?.kind === 'count' && last.stock.quantity != null)
  const { revealed, finishReply } = useReplyReveal(last)
  const multiple = last?.batch?.drafts.length > 1
  const reviewing = Boolean(selectedDraft(last))
  const narration = last?.stock ? stockText(last.stock, locale) : phase === 'received' && !review?.check && !review?.reserved && !correction
    ? (queryOnly(last?.batch) ? queryText(last.batch, locale) : reviewNarration(last, locale)) : undefined
  const selectedReview = narration && multiple ? last.selectedId : undefined
  const stopSpeech = speech.stop
  useLayoutEffect(() => () => stopSpeech(), [stopSpeech, narration, selectedReview])
  const unfinished = last?.batch?.drafts.some(item => item.status === 'pending')
  const target = selectedDraft(last)
  const replying = target?.status === 'pending' && !review?.reserved && !correction?.partial &&
    !last.batch.clarifications.some(item => item.draft_id === target.id && item.action === 'cancel_and_replace')
  const finished = last?.batch?.drafts.length > 0 && !unfinished
  const needsProducts = last?.batch?.drafts.some(item => item.fields?.product_id ||
    item.missing_fields?.includes('product_id')) ||
    ['quantity', 'product_id'].includes(last?.question?.field)
  const catalog = useProducts(needsProducts ? last.utteranceId : null)
  const applying = ['applying', 'confirm', 'reject', 'edit', 'check', 'summary'].includes(phase)
  const locked = Boolean(applying || review?.check)
  const retryAt = review?.retryAt || correction?.retryAt || last?.retryAt
  const pending = phase === 'submitting' || phase === 'understanding'
  const typing = pending || (last && !reducedMotion && revealed !== last &&
    !(multiple && revealed?.batch === last.batch))
  const [wait, setWait] = useState(0)
  useLayoutEffect(() => {
    if (entry !== 'voice') session.resume()
    return () => session.dispose()
  }, [entry, session])
  const active = messages.length > 0
  const draftLength = [...draft].length
  const tooLong = draftLength > 4000
  const transcript = transcriptState(messages)
  const canEdit = !last?.stock && transcript?.editable && !review?.reserved && !correction?.refresh &&
    (!unfinished || reviewPolicy(last.batch, selectedDraft(last), correction).reject)
  const correctionHint = transcript?.multiple && transcript.pending
    ? 'Review each activity separately. Edit it or choose “Don’t record this” for any incorrect activity.'
    : transcript?.partialReplacement
      ? 'Describe only the activity you left out. Don’t repeat recorded activities.'
      : transcript?.pending ? 'Resolve the pending activity before sending a replacement.' : null
  const [mode, dispatchVoice] = useReducer(voiceSession, entry, initialVoiceMode)
  const voiceMode = mode !== 'text'
  const panel = useRef(null)
  const focusDraft = useRef(false)
  const blocked = replying ? correction?.refresh : blocksReplacement(messages, draft)

  useEffect(() => {
    if (!retryAt) return
    let timer
    function tick() {
      const seconds = Math.max(0, Math.ceil((retryAt - Date.now()) / 1000))
      setWait(seconds)
      if (seconds) timer = setTimeout(tick, 1000)
    }
    timer = setTimeout(tick, 0)
    return () => clearTimeout(timer)
  }, [retryAt])
  const cooling = Boolean(retryAt && wait > 0)

  useLayoutEffect(() => {
    if (counting) return
    if (voiceMode) {
      panel.current.scrollIntoView({ block: 'nearest' })
      return
    }
    if ((!messages.length && !focusDraft.current) || document.querySelector('dialog[open]')) return
    if (focusDraft.current === 'edit') {
      focusDraft.current = false
      input.current.focus()
      input.current.form.scrollIntoView({ block: 'nearest' })
      return
    }
    focusDraft.current = false
    if (!last?.question && !multiple && !reviewing) input.current.focus({ preventScroll: true })
    else input.current.blur()
    if (multiple || reviewing) {
      log.current.scrollIntoView({ block: 'nearest' })
      return
    }
    input.current.form.scrollIntoView({ block: 'nearest' })
  }, [messages, last, voiceMode, multiple, reviewing, counting])

  useLayoutEffect(() => {
    if (!messages.length) return
    const area = log.current
    const latest = area.lastElementChild
    if ((multiple || reviewing || last.question) && !typing) {
      const reveal = () => {
        const showReply = (last.event && (!multiple || last.selectedId === last.event.draft_id)) ||
          (!multiple && (last.question || finished))
        const start = (showReply ? latest.previousElementSibling : latest).offsetTop - 8
        const editing = latest.contains(document.activeElement) && document.activeElement.matches('input')
        if (!editing) area.scrollTop = correction || review?.error ? area.scrollHeight : start
      }
      reveal()
      if (area.getBoundingClientRect().top < 0) area.scrollIntoView({ block: 'start' })
      const observer = new ResizeObserver(reveal)
      observer.observe(latest)
      return () => observer.disconnect()
    }
    area.scrollTop = latest.offsetHeight > area.clientHeight
      ? latest.offsetTop
      : area.scrollHeight
  }, [messages, last, typing, voiceMode, correction, multiple, reviewing, review, finished])

  function handleVoice(action) {
    if (action === 'type' || action === 'end') focusDraft.current = true
    speech.stop()
    dispatchVoice(action)
  }

  function chooseStarter(phrase) {
    if (draft.trim() && !window.confirm(t('Replace your unsent message?'))) return
    if ((phrase === stockStarter || stockChoices.includes(phrase) || phrase === copy.ask || phrase === copy.start) &&
        session.submit(t(phrase), locale)) {
      setDraft('')
      return
    }
    setDraft(t(phrase))
    input.current.focus()
    input.current.scrollIntoView({ block: 'nearest' })
  }

  function handleSubmit(event) {
    event.preventDefault()
    submitTyped(draft, locale, submitMessage)
  }

  function submitTranscript(text, language) {
    // Keep any unsent typed draft separate. Never accept a duplicate-risk
    // prompt or route a recording into a pending financial decision.
    if (typing || cooling || locked || unfinished || last?.question || phase === 'submission-uncertain') return false
    return session.submit(text, language, false, true)
  }

  async function editTranscript() {
    if (!canEdit || locked || typing || cooling) return
    if (draft && !window.confirm(t('Replace your unsent text with the transcript?'))) return
    if (unfinished && !window.confirm(t('Cancel this pending activity to edit your words? The original message will stay visible.'))) return
    handleVoice('type')
    if (unfinished && !await session.reviewDraft('reject', selectedDraft(last))) return
    if (voiceMode || unfinished) focusDraft.current = 'edit'
    input.current?.focus()
    setDraft(transcript.source.text)
  }

  function submitMessage(text, language, spoken = false) {
    if (typing || cooling || locked || !text.trim()) return false
    if (replying) {
      if (!session.followUp(text, catalog.products)) return false
      setDraft('')
      return true
    }
    if (blocksReplacement(messages, text)) return false
    if (unfinished && !window.confirm(t('This will start a new activity. Send it?'))) return false
    const acceptRisk = phase === 'submission-uncertain' &&
      window.confirm(t('The last message may already be saved. Send this as a new message anyway?'))
    if (!session.submit(text, language, acceptRisk, spoken)) return false
    setDraft('')
    return true
  }

  function resetConversation() {
    speech.stop()
    setCountFor(null)
    session.reset()
    dispatchVoice('reset')
    setDraft('')
    window.scrollTo(0, 0)
  }

  return (
    <div className={`mx-auto grid max-w-4xl grid-cols-1 ${voiceMode ? 'gap-3' : 'gap-6'}`}>
      {active || voiceMode ? (
        <ConversationHeader onReset={resetConversation} voiceMode={voiceMode} disabled={applying || counting} />
      ) : (
        <VoiceCard onSpeak={() => handleVoice('open')} />
      )}

      {active ? (
        <div
          ref={log}
          role="log"
          aria-label={t("Conversation messages")}
          style={(multiple || reviewing || last.failed || last.question) && !typing && !voiceMode ? { minHeight: multiple || reviewing ? '29rem' : '22rem' } : undefined}
          tabIndex={0}
          className={`conversation-log relative space-y-3 overflow-y-auto rounded-lg px-1 py-3 ${voiceMode
            ? 'h-[max(15rem,calc(100dvh-43rem))] lg:h-[max(15rem,calc(100dvh-36rem))]'
            : 'h-[max(13rem,calc(100dvh-28rem))] lg:h-[max(13rem,calc(100dvh-23rem))]'}`}
        >
          {messages.map(message => typing && message === messages.at(-1) ? (
            <TypingReply key={message.id} text={displayText(message, locale, message === last && !multiple ? narration : undefined)} log={log} onFinish={finishReply} />
          ) : message.event ? (
            <TransactionConfirmationCard key={message.id} event={message.event} products={message.products} />
          ) : (
            <MessageBubble key={message.id} id={message.id} role={message.role} answer={queryOnly(message.batch)}
              text={displayText(message, locale, message === last && !multiple ? narration : undefined)} speech={speech}>
              {canEdit && message === transcript.source && (
                <button type="button" className="min-h-12 cursor-pointer font-bold text-action underline"
                  disabled={locked || typing || cooling} onClick={editTranscript}>
                  {t('Edit transcript')}
                </button>
              )}
              {Boolean(message.batch?.answers?.length) && !queryOnly(message.batch) && (
                <aside className="mt-3 whitespace-pre-line rounded-xl bg-accent/40 p-3 tabular-nums">
                  {queryText(message.batch, locale)}
                  {speech && <SpeakerControl id={'query-' + message.id} text={queryText(message.batch, locale)} speech={speech} />}
                </aside>
              )}
              {message.batch?.drafts.length <= 1 && <Proposals proposals={message.batch.proposals}
                countProductId={message.batch.count_product_id} onCount={message === last && !unfinished && !typing && !locked && onCount} onOrder={!locked && !typing && onOrder} />}
              {message === last && advice && !counting && !locked && !cooling && <div className="mt-3 flex flex-wrap gap-2">
                {advice.choices.map(key => <Button key={key} variant="secondary" disabled={Boolean(draft.trim())}
                  onClick={() => submitMessage(t(copy[key]), locale)}>{t(copy[key])}</Button>)}
                {check && advice.product_id && <Button variant="secondary" onClick={() => {
                  speech.stop()
                  setCountFor(last)
                }}>{t('Check my stock')}</Button>}
                {onCosts && advice.product_id && advice.metric === 'guide_plan_query' && <Button variant="secondary"
                  onClick={() => onCosts(advice)}>{t('Update costs & capacity')}</Button>}
                {onOrder && advice.product_id && advice.metric === 'guide_plan_query' && <Button variant="secondary"
                  onClick={() => onOrder({ intent: 'order_check' })}>{t('Review order in Decide')}</Button>}
              </div>}
              {message === last && message.stockChoice && !voiceMode &&
                <ClarificationOptions options={stockChoices} onSelect={chooseStarter} />}
              {message === last && message.stock && !counting && message.stock.kind !== 'historical' &&
                <div className="grid gap-2">
                  {message.invalidStock && <p role="alert">{t('Please choose one of the options or repeat your answer.')}</p>}
                  <ClarificationOptions options={stockOptions(message.stock).map(value => ({ value, label: stockLabels[value] }))}
                    onSelect={option => session.submit(t(option.label), locale)} />
                  <Button variant="secondary" onClick={() => session.finishStock(message)}>{t('Cancel')}</Button>
                </div>}
              {message.failed && (
                <div className="mt-3 space-y-2">
                  {message === last && message.retryable && (
                    <button type="button" onClick={session.retry} disabled={Boolean(cooling)}
                      className="inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-full border border-action px-4 font-bold text-action hover:bg-accent disabled:cursor-wait">
                      <RefreshCw size={18} aria-hidden="true" /> {t("Try again")}
                    </button>
                  )}
                  <p className="text-sm text-ink/80">{t("No transaction has been recorded.")}</p>
                </div>
              )}
            </MessageBubble>
          ))}
          {!typing && (last.batch || last.closing) && (
            <div className="space-y-3">
              {summaryError && <p role="alert" className="rounded-xl bg-highlight p-3 text-sm">
                {t("Activity recorded. I couldn’t refresh your balances.")}
                <button className="min-h-12 px-2 font-bold text-action underline" disabled={applying}
                  onClick={session.retrySummary}>{t("Refresh balances")}</button>
              </p>}
              {multiple && (
                <ActivityReview catalog={catalog} message={last} session={session} issues={issues} onOrder={onOrder}
                  busy={locked} cooling={cooling || review?.reserved} />
              )}
              {!multiple && last.question && !review?.reserved && (
                <Clarification catalog={catalog} key={last.id} question={last.question} answer={session.answer} followUp={session.followUp}
                  correction={correction} busy={locked} cooling={cooling} />
              )}
              {!last.question && correction && <div role="alert">
                {t(correction.error)}
                {correction.refresh && <button disabled={locked || cooling}
                  onClick={() => session.answer(target.id, null, null, null, true)}>{t('Check again')}</button>}
              </div>}
              {selectedReview && <MessageBubble id={last.id} role="assistant" text={narration} speech={speech} />}
              {reviewing && <DraftReview messages={messages} catalog={catalog} session={session}
                phase={phase} review={review} correction={correction} busy={applying || cooling} />}
              {voiceMode && correctionHint && <p role="status" className="text-sm">{t(correctionHint)}</p>}
              {last.closing && <Button onClick={onHome}>{t("Back to Home")}</Button>}
              {finished && !applying && <div className="max-w-md sm:ml-10">
                <p className="text-sm">{t("Is there anything else you'd like to tell me about your business today?")}</p>
                <ClarificationOptions options={['Record another activity', "I'm done for now"]}
                  onSelect={option => session.continueConversation(option === "I'm done for now")} />
              </div>}
            </div>
          )}
        </div>
      ) : !voiceMode && entry !== 'sale' && <section>
        <h2 className="mb-3 text-xl tracking-tight">{t("Not sure where to start?")}</h2>
        <div className="grid gap-3 sm:grid-cols-2">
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
              {t(phrase)}
            </button>
          ))}
        </div>
      </section>}

      {entry === 'sale' && !messages.length && <p className="mb-3 rounded-panel bg-support p-4 font-semibold">
        {t('What did you sell, how many, for how much and when? How did they pay?')}
      </p>}
      {counting ? !typing && <InlineCount stock={guidedCount ? advice : last.stock} business={business} check={check} locale={locale}
        finish={confirmed => {
          if (!guidedCount) return session.finishStock(last, confirmed)
          setCountFor(null)
          session.submit(t(copy.stock), locale)
        }} /> : voiceMode ? (
        <div ref={panel}>
          <VoiceInput locale={locale} compact={active} onExit={handleVoice}
            conversation={{ message: last, speech, narration: spokenGuidance(narration, advice?.choices, locale),
              selectedReview, revealing: typing || applying, submitTranscript,
              answerTranscript: (question, text) => session.answerTranscript(question, text, catalog.products),
              blocked: pausesVoice(last, locked || cooling || Boolean(correction || review?.reserved)) }}
            playback={speech.playback.status} stopPlayback={speech.stop} processing={typing || locked || cooling}
            available={4000 - (draft ? draftLength + 1 : 0)}
            submitLabel={t(draft ? 'Add to typed message' : 'Send reviewed message')}
            onUse={(text, language) => {
              if (!draft) return submitMessage(text, language, true)
              setDraft(draft + ' ' + text)
              handleVoice('type')
            }} />
          {active && <p className="mt-2 text-center text-sm">{t("Messages can be saved. Transactions need your approval.")}</p>}
        </div>
      ) : <form onSubmit={handleSubmit}>
        <div className="flex items-end rounded-panel border border-ink/20 bg-white p-2 pl-4 has-[textarea:focus]:border-action has-[textarea:focus]:ring-1 has-[textarea:focus]:ring-action sm:gap-2 sm:pl-5">
          <textarea
            ref={input}
            autoFocus={entry === 'text' || entry === 'sale'}
            aria-label={t("Message to SAKHI")}
            aria-describedby="draft-status"
            aria-invalid={tooLong}
            placeholder={t(active ? 'Tell me in your own words...' : "Tell me what's on your mind...")}
            value={draft}
            onChange={event => setDraft(event.target.value)}
            rows={1}
            className="max-h-40 min-h-12 min-w-0 flex-1 resize-none scroll-my-16 rounded-lg py-3 placeholder:text-ink/75 focus-visible:outline-hidden [field-sizing:content]"
          />
          <button
            type="button"
            onClick={() => handleVoice('open')}
            aria-label={t("Speak instead of typing")}
            className="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full hover:bg-accent active:bg-highlight"
          >
            <Mic size={22} aria-hidden="true" />
          </button>
          <button
            type="submit"
            disabled={typing || locked || cooling || tooLong || !draft.trim() || blocked}
            aria-label={t("Send message")}
            aria-describedby="draft-status"
            className="inline-flex min-h-12 shrink-0 cursor-pointer items-center gap-1 rounded-full bg-action px-3 font-bold text-white enabled:hover:bg-action-hover disabled:cursor-not-allowed disabled:bg-accent disabled:text-action"
          >
            <ArrowUp aria-hidden="true" /><span className="hidden min-[400px]:inline">{t('Send message')}</span>
          </button>
        </div>
        <p id="draft-status" role="status" className="mt-3 text-center text-sm">
          {canEdit && !unfinished && (
            <span className="block">{t('Sending a correction creates a new message. It won’t change the original.')}</span>
          )}
          {tooLong ? t('Shorten your message to 4,000 characters or fewer.')
            : cooling ? t('Please wait {seconds} seconds before trying again.', { seconds: wait })
            : blocked || review?.check ? t('Check the previous message before sending another.')
            : replying ? t('Reply with details or a correction for this activity.')
            : t(correctionHint ?? (unfinished ? 'A new message won’t change these details.'
              : active ? 'Messages can be saved. Transactions need your approval.' : "We'll review everything together before saving."))}
        </p>
      </form>}
    </div>
  )
}
