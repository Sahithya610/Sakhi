import { useTranslation } from '../i18n/language'
import VoiceInput from '../features/voice/VoiceInput'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowRight, Calculator, LoaderCircle, Mic, PackageCheck, Send } from 'lucide-react'
import Button from '../components/ui/Button'
import MessageBubble from '../components/ui/MessageBubble'
import { Reply } from '../features/reconcile/Explanations'
import { useRead } from '../features/business/useRead'
import { Snapshot } from '../features/business/Snapshot'
import { formatDecimal } from '../features/business/format'
import Forms, { Terms } from '../features/decide/Forms'
import { Decision } from '../features/decide/Decision'
import InlineCount from '../features/understand/InlineCount'
import '../features/decide/decide.css'

function Growth() {
  return <svg viewBox="0 0 160 140" className="advisor-growth" fill="none" aria-hidden="true">
    <circle cx="80" cy="70" r="64" fill="var(--color-canvas)" />
    <g stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
      <rect x="32" y="83" width="25" height="26" rx="6" fill="var(--color-accent)" />
      <rect x="68" y="64" width="25" height="45" rx="6" fill="var(--color-highlight)" />
      <rect x="104" y="47" width="25" height="62" rx="6" fill="var(--color-support)" />
      <path d="M27 110h107M28 68Q69 63 103 23m-18 1 18-1-1 17" />
      <path className="advisor-leaf" fill="var(--color-primary)" d="M57 50Q33 48 36 26 58 27 57 50Z" />
      <path className="advisor-leaf" fill="var(--color-support)" d="M57 50Q53 32 75 31 74 49 57 50Z" />
    </g>
  </svg>
}

const steps = {
  order: ['Order details', 'Review', 'Decision'], cost: ['Batch costs', 'Review', 'Save'],
  advance: ['Receipt', 'Review', 'Recorded'], accept: ['Decision', 'Review', 'Accepted'],
}

function Progress({ page }) {
  const t = useTranslation()
  const kind = page === 'result' ? 'order' : page === 'receipt' ? 'advance' :
    page === 'accepted' ? 'accept' : page.replace('Review', '')
  if (!steps[kind]) return null
  const stage = ['result', 'receipt', 'accepted'].includes(page) ? 3 : page.endsWith('Review') || page === 'accept' ? 2 : 1
  return <ol className="grid grid-cols-3 gap-2 text-center text-sm font-semibold">
    {steps[kind].map((step, i) => <li key={step} aria-current={stage === i + 1 ? 'step' : undefined}>
      {t(step)}
      <div className="mt-2 h-1 overflow-hidden rounded-full bg-ink/10">
        <div className={`h-full origin-left bg-primary motion-safe:transition-transform motion-safe:duration-300 ${stage > i ? 'scale-x-100' : 'scale-x-0'}`} />
      </div>
    </li>)}
  </ol>
}

function Welcome({ state, advisor, locale, demo }) {
  const t = useTranslation()
  const [mic, setMic] = useState(false)
  const reading = state.busy === 'Reading your order'
  const prompt = 'How many units, at what price each, and when is delivery due?'
  return <>
    <section className="advisor-welcome advisor-rise flex items-center gap-3 rounded-panel bg-accent p-5 sm:p-8">
      <div>
        <p className="text-xs font-bold tracking-widest text-action">{t("LET’S THINK BIGGER")}</p>
        <h1 className="mt-3 max-w-lg text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">{t("Ready for your next big opportunity?")}</h1>
        <p className="mt-3 max-w-md">{t("Tell me about your next order. We’ll figure out what’s possible, together.")}</p>
      </div>
      <Growth />
    </section>
    <div className="grid gap-3 sm:grid-cols-2">
      <button className="advisor-start bg-support" onClick={() => advisor.input({ page: 'order', order: {
        quantity: '', unit_selling_price: '', deadline: '',
      }, proposal: null })}>
        <PackageCheck aria-hidden="true" />{t("Can I accept a new order?")}<ArrowRight aria-hidden="true" />
      </button>
      <button className="advisor-start bg-highlight" onClick={advisor.openCosts}>
        <Calculator aria-hidden="true" />{t("Understand my production costs")}<ArrowRight aria-hidden="true" />
      </button>
    </div>
    {state.result && <Button variant="secondary" onClick={() => advisor.input({ page: 'result' })}>
      {t("Return to")} {t(state.accepted ? 'accepted' : 'pending')} {t("order ·")} {state.result.requested_quantity} {state.product.unit}
    </Button>}
    {state.previous.map(entry => <button key={entry.result.order_id} className="advisor-link" onClick={() => advisor.open(entry)}>
      {t("Reopen")} {t(entry.accepted ? 'accepted' : 'pending')} {t("order ·")} {entry.result.requested_quantity} {state.product.unit} · {entry.result.inputs.terms.deadline}
    </button>)}
    <div className="grid items-start">
      <div aria-hidden="true" className="invisible col-start-1 row-start-1"><MessageBubble role="assistant" text={t(prompt)} /></div>
      <div className="col-start-1 row-start-1"><Reply key={String(reading)} text={t(reading ? '' : prompt)} /></div>
    </div>
    <form className="advisor-card" onSubmit={event => { event.preventDefault(); if (!mic) advisor.extract(locale) }}>
      <textarea aria-label={t("Describe your order")} className="w-full resize-y rounded-xl p-2" rows={3} maxLength={4000}
        placeholder={t("Tell me about your order…")} readOnly={Boolean(state.source)} value={state.text}
        onChange={e => advisor.input({ text: e.target.value, choice: null })} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button type="button" aria-label={t("Record a message")} disabled={Boolean(state.source) || mic || Boolean(state.busy)} className="advisor-mic grid size-12 place-items-center rounded-full bg-accent" onClick={() => setMic(true)}>
          <Mic size={21} aria-hidden="true" />
        </button>
        <Button type="submit" disabled={mic || !state.text.trim()}><Send size={17} aria-hidden="true" />{t(state.source ? 'Retry extraction' : 'Read order')}</Button>
      </div>
      {mic && (demo ? <p role="status">{t("Microphone disabled in this preview.")} <button type="button" onClick={() => setMic(false)}>{t("Close")}</button></p>
        : <VoiceInput locale={locale} onExit={() => setMic(false)}
            available={4000 - (state.text ? state.text.length + 1 : 0)}
            onUse={text => {
              advisor.input({ text: state.text ? state.text + ' ' + text : text, choice: null })
              setMic(false)
            }} />)}
      {state.source && <button type="button" className="advisor-link" onClick={() => advisor.input({ source: null, text: '' })}>{t("Set saved message aside")}</button>}
      {state.choice?.map((p, i) => <button key={i} type="button" className="advisor-link" onClick={() => advisor.propose(p)}>
        {t("Review suggestion")} {i + 1} · {p.evidence ?? p.product_name ?? p.quantity}
      </button>)}
    </form>
  </>
}

function Success({ state, advisor, business, demo }) {
  const t = useTranslation()
  const reduced = useReducedMotion()
  const receipt = state.page === 'receipt'
  const balances = useRead(receipt ? business.summary : null)
  return <>
    <section className="advisor-rise rounded-panel bg-support p-6 text-center" role="status">
      <motion.svg className="mx-auto mb-4 size-20 rounded-full bg-canvas" aria-hidden="true" viewBox="0 0 100 100"
        initial={reduced ? false : { scale: 0.85 }} animate={{ scale: reduced ? 1 : [0.85, 1.06, 1] }} transition={{ duration: 0.65 }}>
        <motion.path d="M27 51l15 15 31-33" stroke="currentColor" fill="none" strokeWidth="6" strokeLinecap="round"
          strokeLinejoin="round" initial={reduced ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.55 }} />
      </motion.svg>
      <h1 className="text-3xl">{t(receipt ? 'Advance recorded' : 'Order accepted')}</h1>
      <p className="mt-2">{receipt ? formatDecimal(state.receipt.amount, true) + t(' received · ') + state.product.name :
        t('You’ve made a commitment. Cash and recorded stock haven’t changed.')}</p>
      {demo && <p className="mt-2 font-bold">{t("Simulated success · No real records changed.")}</p>}
    </section>
    {!receipt && <Terms order={state.result.inputs.terms} product={state.product} />}
    {receipt && <Snapshot request={balances} product={state.product} />}
    {state.refreshFailed && <p role="alert">{t("The receipt is saved. The decision couldn’t refresh. Reassess without recording the advance again.")}</p>}
    {!receipt && <Button onClick={advisor.openAdvance}>{t("Record actual advance")}</Button>}
    {state.refreshFailed ? <Button onClick={advisor.reassess}>{t("Reassess same order")}</Button> :
      <Button variant="secondary" onClick={() => advisor.input({ page: 'result' })}>{t(receipt ? 'View reassessment' : 'View decision')}</Button>}
    <button className="advisor-link" onClick={() => advisor.input({ page: 'welcome' })}>{t("Back to Decide")}</button>
  </>
}

function Recovery({ state, advisor }) {
  const t = useTranslation()
  const { intent, result, recoveryReady } = state
  return <section className="advisor-card">
    <h1 className="text-2xl">{t("Let’s check what was saved")}</h1>
    <p role="alert">{t("The")} {intent.kind === 'accept' ? t('acceptance') : t('advance of ') + formatDecimal(intent.body.amount, true)} {t("is unverified. Don’t start a second request or refresh the browser.")}</p>
    <Terms order={result.inputs.terms} product={state.product} />
    {recoveryReady && <p>{t("Recorded advances for this order ·")} {formatDecimal(result.inputs.advances_received, true)}{t(". A total alone can’t verify this request. Retrying uses the original details and receipt key.")}</p>}
    <Button variant="secondary" onClick={advisor.recover}>{t("Check latest status")}</Button>
    {recoveryReady && <Button onClick={advisor.retry}>{t("Retry original request")}</Button>}
  </section>
}

export default function Decide({ advisor, business, check, locale, demo = false }) {
  const t = useTranslation()
  const state = useSyncExternalStore(advisor.subscribe, advisor.snapshot)
  const { page, busy, error, notice, product } = state
  const top = useRef(null)
  const alert = useRef(null)
  useEffect(() => {
    const timer = setTimeout(advisor.start, 0)
    return () => clearTimeout(timer)
  }, [advisor])
  useEffect(() => {
    top.current.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [page])
  useEffect(() => {
    if (error) alert.current?.scrollIntoView({ block: 'nearest' })
  }, [error])
  useEffect(() => {
    if (!busy && !state.intent) return
    function warn(event) { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy, state.intent])
  const props = { state, advisor, business, locale, demo, check }
  return <div ref={top} tabIndex={-1} className="advisor mx-auto grid max-w-4xl grid-cols-1 gap-5 outline-none">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="font-heading text-2xl font-extrabold">{t("Decide")}</p>
      {product && <p className="rounded-full bg-support px-4 py-2 text-sm font-bold">{product.name} · {product.unit}</p>}
    </div>
    <Progress page={page} />
    {busy && <span role="status" className="fixed top-2 left-1/2 z-20 flex -translate-x-1/2 items-center gap-2 rounded-xl bg-ink px-4 py-3 text-sm text-white">
      <LoaderCircle size={18} className="shrink-0 motion-safe:animate-spin" aria-hidden="true" />{t(busy)}…</span>}
    {error && <p ref={alert} role="alert" className="advisor-warning rounded-2xl bg-highlight p-4">{t(error)}</p>}
    {notice && <p role="status" className="rounded-xl bg-support p-3">{t(notice)}</p>}
    {!product ? error ? <Button onClick={advisor.start}>{t("Retry product check")}</Button> :
      <div className="h-48 rounded-panel bg-accent motion-safe:animate-pulse" aria-label={t("Loading product")} /> :
      <fieldset disabled={Boolean(busy)} className="min-w-0">
        <div className="grid grid-cols-1 gap-5">
          {page === 'welcome' ? <Welcome {...props} /> :
            page === 'stock' ? <>
              <Terms order={state.result.inputs.terms} product={product} />
              <InlineCount business={business} check={check} locale={locale} autoFinish
                stock={{ product_id: product.id, unit: product.unit }}
                finish={advisor.finishStock} returnLabel="Back to decision" onRestart={advisor.restartStock} />
            </> :
            page === 'result' || page === 'accept' ? <Decision {...props} /> :
              page === 'accepted' || page === 'receipt' ? <Success {...props} /> :
                page === 'recovery' ? <Recovery {...props} /> : <Forms key={page} {...props} />}
        </div>
      </fieldset>}
  </div>
}
