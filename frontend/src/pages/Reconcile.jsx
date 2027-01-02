import { useTranslation } from '../i18n/language'
import { useEffect, useRef, useSyncExternalStore } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { Check, RefreshCw } from 'lucide-react'
import Button from '../components/ui/Button'
import { Feedback, Snapshot } from '../features/business/Snapshot'
import { useRead } from '../features/business/useRead'
import { formatDecimal } from '../features/business/format'
import { Comparison, Count, Difference } from '../features/reconcile/Stock'
import Explanations, { Explanation } from '../features/reconcile/Explanations'
import { canReview, effect } from '../features/reconcile/rules'
import '../features/reconcile/reconcile.css'

function Steps({ step }) {
  const t = useTranslation()
  return <ol className="grid grid-cols-3 gap-2 text-center text-xs font-bold sm:text-base">
    {['Check your stock', 'Explain the difference', 'Review and confirm'].map((label, i) =>
      <li key={label} aria-current={i + 1 === step ? 'step' : undefined}>
        <span className={`mx-auto mb-2 grid size-9 place-items-center rounded-full motion-safe:transition-colors ${i + 1 === step ? 'bg-action text-white' : i < step ? 'bg-support' : 'bg-white'}`}>
          {i + 1 < step ? <Check size={18} aria-hidden="true" /> : i + 1}
        </span><span className="mb-3">{t(label)}</span>
        <div className="mt-3 h-1 overflow-hidden rounded-full bg-ink/10">
          <div className={`h-full origin-left bg-primary motion-safe:transition-transform motion-safe:duration-300 ${i < step ? 'scale-x-100' : 'scale-x-0'}`} />
        </div>
      </li>)}
  </ol>
}

function Review({ state, check }) {
  const t = useTranslation()
  const { review, product, items } = state
  const effects = [
    ['Stock correction', formatDecimal(review.discrepancy.value) + ' ' + product.unit],
    ['Cash', effect(items, 'cash_sale')],
    ['Udhaar', effect(items, 'credit_sale')],
  ]
  return <>
    <h1 className="text-3xl">{t("Let’s put things right.")}</h1>
    <p>{product.name} {t("· Remaining difference")} {formatDecimal(review.unresolved_discrepancy.value)} {product.unit}</p>
    <Comparison recorded={review.expected_stock.value} actual={review.observation.quantity} unit={product.unit} proposed />
    {items.map(item => <Explanation key={item.draft.id} item={item} state={state} final />)}
    <h2 className="text-xl">{t("Proposed changes")}</h2>
    <dl className="grid gap-3 sm:grid-cols-3">
      {effects.map(([name, value], i) => <div key={name} style={{ animationDelay: i * 100 + 'ms' }}
        className="stock-entry rounded-2xl bg-support p-4"><dt>{t(name)}</dt><dd className="text-xl font-bold">{t(value)}</dd></div>)}
    </dl>
    <p>{t("Nothing will change until you confirm these corrections.")}</p>
    <Button disabled={!canReview(state)} onClick={check.confirm}>
      {t(state.busy === 'Confirming corrections' ? 'Confirming…' : 'Confirm & update records')}
    </Button>
    <Button variant="secondary" onClick={() => check.input({ step: 2 })}>{t("Back to explanations")}</Button>
  </>
}

function Success({ state, check, navigate, demo, balances, embedded }) {
  const t = useTranslation()
  const reduced = useReducedMotion()
  return <>
    <section role="status" className="rounded-panel bg-support p-7 text-center">
      <motion.svg aria-hidden="true" className="mx-auto mb-4 size-20 rounded-full bg-canvas" viewBox="0 0 100 100"
        initial={reduced ? false : { scale: 0.8 }} animate={{ scale: reduced ? 1 : [0.8, 1.08, 1] }} transition={{ duration: 0.65 }}>
        <motion.path d="M27 51l15 15 31-33" stroke="currentColor" fill="none" strokeWidth="6" strokeLinecap="round"
          strokeLinejoin="round" initial={reduced ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.55 }} />
      </motion.svg>
      <h1 className="text-3xl">{t("Everything adds up now!")}</h1>
      <p className="mt-2">{t(demo ? 'Simulated confirmation · No real records changed.' : 'Your business records have been updated.')}</p>
      <p className="mt-3 font-bold">{t("Count confirmed ·")} {formatDecimal(state.review.observation.quantity)} {state.product.unit} · {state.review.event_ids.length} {t("activities recorded")}</p>
    </section>
    {balances.loading ? <Feedback request={balances} label={t("updated balances")} /> :
      <Snapshot product={state.product} request={balances} />}
    {!embedded && <div className="flex flex-wrap justify-center gap-3">
      {!demo && <>
        <Button onClick={() => navigate('My Business')}>{t("View My Business")}</Button>
        <Button variant="secondary" onClick={() => navigate('Stock')}>{t("Stock")}</Button>
      </>}
      <Button variant="secondary" onClick={() => {
        check.another()
        if (!demo) navigate('Stock', 'count')
      }}>{t("Start another stock check")}</Button>
    </div>}
  </>
}

export default function Reconcile({ check, business, locale, navigate, example, onCancel }) {
  const t = useTranslation()
  const state = useSyncExternalStore(check.subscribe, check.snapshot)
  const { step, busy, review, recover, stale } = state
  const balances = useRead(step === 1 || step === 4 ? business.summary : null, step)
  const top = useRef(null)
  const alert = useRef(null)
  useEffect(() => {
    const timer = setTimeout(() => {
      if (!check.snapshot().review) check.start()
    }, 0)
    return () => clearTimeout(timer)
  }, [check])
  useEffect(() => {
    top.current.focus({ preventScroll: true })
    if (onCancel) top.current.scrollIntoView({ block: 'nearest' })
    else window.scrollTo(0, 0)
  }, [step, onCancel])
  useEffect(() => {
    if (state.error) alert.current?.scrollIntoView({ block: 'nearest' })
  }, [state.error])
  useEffect(() => {
    function warn(event) {
      if (busy || review?.confirmation_status === 'pending' || state.intent) {
        event.preventDefault()
        event.returnValue = true
      }
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy, review, state.intent])

  return <div ref={top} tabIndex={-1} className="stock-check mx-auto grid max-w-3xl grid-cols-1 gap-4 outline-none [overflow-wrap:anywhere]">
    <div className="flex flex-wrap items-center justify-between gap-x-4">
      <p className="font-heading text-2xl font-extrabold">{t("Correct stock")}</p>
      {step < 4 && <button disabled={Boolean(busy)} onClick={review ? check.refresh : () => {
        business.invalidate()
        balances.retry()
      }} className="inline-flex min-h-12 items-center gap-2 font-bold text-action">
        <RefreshCw aria-hidden="true" size={17} className={busy || balances.loading ? 'motion-safe:animate-spin' : ''} />
        {t("Refresh")} {t(review ? 'check' : 'stock')}
      </button>}
    </div>
    {!example && !onCancel && <button className="min-h-12 justify-self-start font-bold text-action" disabled={Boolean(busy)}
      onClick={() => navigate('Stock')}>← {t('Stock')}</button>}
    <Steps step={step} />
    {busy && <p role="status" className="fixed top-3 left-1/2 z-20 -translate-x-1/2 rounded-xl bg-ink px-5 py-3 text-center text-sm font-bold text-white shadow-panel">{t(busy)}…</p>}
    {step !== 2 && state.error && <p ref={alert} role="alert" className="rounded-2xl bg-highlight p-4">{t(state.error)}</p>}
    {state.notice && <p role="status" className="font-medium">{t(state.notice)}</p>}
    <fieldset key={step} disabled={Boolean(busy)} className="min-w-0">
      <div className="grid grid-cols-1 gap-5">
        {step === 1 && <Count state={state} check={check} balances={balances} />}
        {step === 2 && <>
          <h1 className="text-2xl">{t("Correct stock")}</h1>
          <Difference state={state} />
          {state.error && <p ref={alert} role="alert" className="rounded-2xl bg-highlight p-4">{t(state.error)}</p>}
          {recover ? <Button onClick={check.refresh}>{t("Check latest status")}</Button> : stale ?
            <p>{t("Stock changed. Cancel this check and start again.")}</p> :
            <Explanations state={state} check={check} locale={locale} example={example} />}
        </>}
        {step === 3 && <Review state={state} check={check} />}
        {step === 4 && <Success state={state} check={check} navigate={navigate} demo={Boolean(example)} balances={balances} embedded={Boolean(onCancel)} />}
        {review?.confirmation_status === 'pending' && !recover && <button className="min-h-12 font-bold text-action underline"
          onClick={async () => {
            if (window.confirm(t('Cancel this check? Your stock will stay the same.'))) {
              await check.cancel()
              if (!example && !check.snapshot().review) {
                if (onCancel) onCancel()
                else if (stale) navigate('Stock', 'count')
                else navigate('Stock')
              }
            }
          }}>{t(stale ? 'Cancel and start a fresh count' : 'Cancel stock check')}</button>}
      </div>
    </fieldset>
  </div>
}
