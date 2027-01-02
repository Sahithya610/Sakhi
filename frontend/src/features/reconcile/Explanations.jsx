import { useTranslation } from '../../i18n/language'
import VoiceInput from '../voice/VoiceInput'
import { useCallback, useRef, useState } from 'react'
import { useReducedMotion } from 'motion/react'
import { Gift, HandCoins, Mic, PackageMinus, PackagePlus, ShoppingBag } from 'lucide-react'
import Button from '../../components/ui/Button'
import MessageBubble from '../../components/ui/MessageBubble'
import TypingReply from '../../components/ui/TypingReply'
import { ReviewForm } from '../../components/ui/TransactionReviewCard'
import Evidence from './Evidence'
import Clarification from '../understand/Clarification'
import { activities, isPartial, validAnswer } from '../understand/clarifications'
import QuantityInput from '../stock/QuantityInput'
import { dateLabel, formatDecimal } from '../business/format'
import { settlement } from '../understand/payments'
import { canReview, choicesFor, countDay, direction, guideField, problem, question, starters } from './rules'

const icons = { cash_sale: ShoppingBag, credit_sale: HandCoins, production: PackagePlus, gift: Gift, damage: PackageMinus }
const link = 'min-h-12 cursor-pointer rounded-xl px-2 font-bold text-action hover:bg-accent'

export function Reply({ text }) {
  const t = useTranslation()
  const log = useRef(null)
  const [done, setDone] = useState(false)
  const finish = useCallback(() => setDone(true), [])
  const reduced = useReducedMotion()
  if (done || reduced) return <MessageBubble role="assistant" text={t(text)} />
  return <><span className="sr-only" role="status">{t(text)}</span><TypingReply text={t(text)} log={log} onFinish={finish} /></>
}

const prompts = {
  quantity: 'What quantity should I use?',
  amount: 'What was the total amount in rupees?',
  event_type: 'Did the customer pay in full, pay part, or buy on credit?',
  received: 'How much money did you actually receive?',
  occurred_at: 'When did this happen?',
  time: 'Enter the exact activity time for the day of the count.',
}

function Guided({ state, check, locale }) {
  const t = useTranslation()
  const { guide, product, review, answerText, busy } = state
  const field = guideField(guide, review)
  const answer = (_, key, value) => check.answerGuide(key, value, locale)
  const cancel = () => check.input({ guide: null, source: null, answerText: '', text: '', error: '' })
  return <section className="grid gap-3 rounded-panel bg-white p-4">
    <strong>{t(starters[guide.kind])} · {product.name} · {guide.quantity} {product.unit}</strong>
    {['occurred_at', 'time'].includes(field) && <p>{t('Pending stock check')} · {dateLabel(review.observation.observed_at, 'Asia/Kolkata', locale)}</p>}
    {prompts[field] && <Reply key={field} text={prompts[field]} />}
    {field === 'quantity' ? <form className="grid gap-3" onSubmit={e => {
      e.preventDefault()
      answer(null, field, answerText)
    }}>
      <QuantityInput label={t('Quantity ({unit})', { unit: product.unit })} product={product}
        value={answerText} onChange={answerText => check.input({ answerText })} disabled={Boolean(busy)} />
      {answerText && !validAnswer(field, answerText) && <p>{t('Enter a positive quantity with up to three decimal places.')}</p>}
      <Button type="submit" disabled={!validAnswer(field, answerText)}>{t('Continue')}</Button>
    </form> : field === 'time' ? <form className="grid gap-2" onSubmit={e => {
      e.preventDefault()
      answer(null, field, e.currentTarget.elements.when.value)
    }}>
      <label>{t('Exact activity time (India)')} · {countDay(review)}
        <input type="time" name="when" required className="block min-h-12 rounded-xl border px-3" />
      </label>
      <Button type="submit">{t('Apply time')}</Button>
      <button type="button" className={link} onClick={() =>
        check.input({ guide: { ...guide, occurred_at: null }, error: '' })}>{t('Choose another date')}</button>
    </form> : field === 'ready' ? !busy && <Button onClick={() => check.extract(locale)}>{t('Try again')}</Button>
      : <Clarification key={field} question={{ field, draft: { fields: guide } }} answer={answer} busy={Boolean(busy)} />}
    <button className={link} type="button" onClick={() => {
      if (!state.source || window.confirm(t('Set this message aside? Any pending drafts will remain on the server.'))) cancel()
    }}>{t('Cancel')}</button>
  </section>
}

function Composer({ state, check, locale, example }) {
  const t = useTranslation()
  const input = useRef(null)
  const [mic, setMic] = useState(false)
  const shortage = direction(state.review.discrepancy.value) === 'missing'
  const choices = choicesFor(state.review)
  if (state.guide) return <Guided state={state} check={check} locale={locale} />
  const prompt = shortage ? 'What happened to the missing stock? Tell me in your own words.'
    : 'Did you make or receive more products?'
  const reading = state.busy === 'Reading your explanation'
  return <section className="grid grid-cols-1 gap-3">
    <div className="grid min-h-20 items-start">
      {/* Reserve the full reply height so typing never moves the controls below it. */}
      <div aria-hidden="true" className="invisible col-start-1 row-start-1">
        <MessageBubble role="assistant" text={t(prompt)} />
      </div>
      <div className="col-start-1 row-start-1">
        {reading ? <Reply key="pending" text="" /> : <Reply key={prompt} text={t(prompt)} />}
      </div>
    </div>
    <p className="text-sm">{t("Tell me what changed and when.")}</p>
    {!state.source && !mic && !state.text.trim() && <div className="flex flex-wrap gap-2">
      {[...choices, ...(example && shortage ? [example] : [])].map(choice =>
        <button key={choice} className="min-h-12 cursor-pointer rounded-full border border-ink/20 bg-white px-4 text-sm font-semibold hover:bg-accent"
          onClick={() => {
            if (choice !== example) return check.guide(choice, t(starters[choice]))
            check.input({ text: choice })
            input.current.focus()
          }}>
          {choice === example ? t('Use sample explanation') : t(starters[choice])}
        </button>)}
    </div>}
    <form onSubmit={e => { e.preventDefault(); if (!mic) check.extract(locale) }} className="rounded-3xl border border-ink/20 bg-white p-4">
      <textarea ref={input} aria-label={t("Your stock explanation")} placeholder={t("Tell me what happened…")} rows={3}
        className="w-full resize-y rounded-lg p-1" value={state.text} maxLength={4000} readOnly={Boolean(state.source)}
        onChange={e => check.input({ text: e.target.value })} />
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className="stock-mic grid size-12 cursor-pointer place-items-center rounded-full bg-accent"
          aria-label={t("Record a message")} disabled={Boolean(state.source) || mic || Boolean(state.busy)} onClick={() => setMic(true)}><Mic aria-hidden="true" size={21} /></button>
        <Button type="submit" disabled={mic || Boolean(state.busy) || !state.text.trim()}>{t(state.source ? 'Try again' : 'Send message')}</Button>
      </div>
      {mic && (example ? <p role="status">{t("Microphone disabled in this preview.")} <button type="button" onClick={() => setMic(false)}>{t("Close")}</button></p>
        : <div className="mt-4"><VoiceInput locale={locale} onExit={() => setMic(false)}
            available={4000 - (state.text ? state.text.length + 1 : 0)}
            onUse={text => {
              check.input({ text: state.text ? state.text + ' ' + text : text })
              setMic(false)
            }} /></div>)}
      {state.source && !reading && <button type="button" className={link} onClick={() => {
        if (window.confirm(t('Set this message aside? Any pending drafts will remain on the server.'))) {
          check.editFailedMessage()
          input.current.focus()
        }
      }}>{t("Edit message")}</button>}
    </form>
  </section>
}

function TimeForm({ onSave }) {
  const t = useTranslation()
  return <form className="flex flex-wrap items-end gap-3" onSubmit={event => {
    event.preventDefault()
    onSave({ occurred_at: event.currentTarget.elements.when.value + ':00+05:30' })
  }}>
    <label className="min-w-0 text-sm">{t("Exact activity time (India)")}
      <input type="datetime-local" name="when" required className="mt-1 block min-h-12 w-full min-w-0 rounded-xl border border-ink/30 px-2" />
    </label>
    <button className={link}>{t("Apply time")}</button>
  </form>
}

export function Explanation({ item, state, check, final = false }) {
  const t = useTranslation()
  const { draft, batch } = item
  const { fields, id } = draft
  const payment = settlement(fields)
  const editing = state.editor === id
  const setEditing = value => check.input({ editor: value ? id : null })
  const { review, product } = state
  const unit = /^1(?:\.0+)?$/.test(fields.quantity) && /^(jars|pieces)$/i.test(product.unit)
    ? product.unit.slice(0, -1) : product.unit
  const linked = review.draft_ids.includes(id)
  const Icon = icons[fields.event_type] ?? ShoppingBag
  const sale = batch?.original_sales[id]
  const blocked = item.partial || isPartial(draft, sale) || !batch || draft.status !== 'pending'
  const issue = problem(item, review)
  const ask = batch && !blocked && question(item)
  const products = [product]
  function save(changes) {
    setEditing(false)
    check.edit(id, changes)
  }
  return <article className="stock-entry grid grid-cols-1 gap-3 rounded-panel border border-ink/10 bg-white p-4 sm:p-6">
    <div className="flex items-center gap-3">
      <Icon aria-hidden="true" className={`size-11 shrink-0 rounded-full p-2.5 ${linked ? 'bg-support' : 'bg-accent'}`} />
      <div>
        <h3 className="text-lg">{t(payment?.partial ? 'Partially paid' : fields.event_type === 'cash_sale' ? 'Cash sale · paid in full' : activities[fields.event_type] || 'Activity to check')}</h3>
        <p className="text-sm">{fields.occurred_at ? dateLabel(fields.occurred_at, 'Asia/Kolkata', t.locale) : t('Date needed')}</p>
      </div>
    </div>
    <p className="font-bold">{formatDecimal(fields.quantity)} {fields.product_id === product.id ? unit + ' · ' + product.name : t('· Check product')}
      {(fields.event_type?.endsWith('_sale') || fields.amount != null) && ' · ' + formatDecimal(fields.amount, true)}</p>
    {draft.potential_duplicates?.map((note, i) => <p key={i} className="rounded-xl bg-highlight p-2">{t("Possible duplicate ·")} {note}</p>)}
    {draft.contradictions?.map((note, i) => <p key={i} className="text-action">{note}</p>)}
    {payment?.partial && <p>{t('Cash received')} {formatDecimal(fields.received, true)} · {t('Still owed (₹)')} {payment.due}</p>}
    <Evidence draft={draft} original={item.original} sale={sale} />
    {issue && <p className="font-semibold text-action">{t(issue)}</p>}
    {!final && <>
      {ask?.field && !editing && <Clarification key={id + ask.field} question={ask} catalog={{ products, reload: check.refresh }}
        busy={Boolean(state.busy)} answer={(_, field, value) => save({ [field]: value })} />}
      {!blocked && !editing && !ask && fields.occurred_at === countDay(review) && <TimeForm onSave={save} />}
      {editing && <div className="stock-edit grid min-w-0 grid-cols-1 gap-4">
        <ReviewForm fields={fields} products={products} onUpdate={save} onCancel={() => setEditing(false)} />
        <TimeForm onSave={save} />
      </div>}
      <div className="flex flex-wrap justify-between gap-1">
        {!blocked && !editing && <button className={link} onClick={() => setEditing(true)}>{t("Edit details")}</button>}
        {!editing && <button className={link} onClick={() => check.remove(id)}>{t("Remove explanation")}</button>}
      </div>
    </>}
  </article>
}

export default function Explanations({ state, check, locale, example }) {
  const t = useTranslation()
  const { review, items, removed } = state
  const ready = canReview(state)
  const match = direction(review.discrepancy.value) === 'matching'
  const unsaved = state.dirty || items.some(i => !review.draft_ids.includes(i.draft.id))
  return <>
    {!match && (!ready || state.text || state.source) && <Composer state={state} check={check} locale={locale} example={example} />}
    {items.map(item => <Explanation key={item.draft.id} item={item} state={state} check={check} />)}
    {removed.length > 0 && <details>
      <summary className="cursor-pointer py-3 font-semibold">{t("Removed from selection · drafts kept")}</summary>
      {removed.map(item => <button key={item.draft.id} className={link} onClick={() => check.restore(item)}>
        {t("Add back ·")} {t(activities[item.draft.fields.event_type] || 'Activity')} {item.draft.fields.quantity}</button>)}
    </details>}
    {match && <p>{t('Your count matches. No stock will change.')}</p>}
    {unsaved ? <Button disabled={Boolean(state.editor || state.source || state.guide) || !items.length || items.some(i => problem(i, review))}
      onClick={check.saveAndReview}>{t('Check my explanation')}</Button>
      : <Button disabled={!ready} onClick={check.review}>{t(match ? 'Review' : 'Review corrections')}</Button>}
  </>
}
