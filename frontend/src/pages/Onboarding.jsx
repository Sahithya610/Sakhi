import { useTranslation } from '../i18n/language'
import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Package, Store, Wallet } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import Header from '../components/layout/Header'
import Button from '../components/ui/Button'
import { Field, ProductFields } from '../features/onboarding/Fields'
import { cashAmount, formatCash, selectedUnit, summaryRows, validName } from '../features/onboarding/answers'
import { mergeSaved } from '../features/onboarding/setup'
import '../features/onboarding/onboarding.css'

const steps = [
  { icon: Store, color: 'bg-accent', title: 'Every big dream starts small.',
    description: "Let's begin with the name of your business.", action: 'Continue' },
  { icon: Package, color: 'bg-support', title: 'Made with love.',
    description: 'Tell me a little about what you make or sell.', action: 'Continue' },
  { icon: Wallet, color: 'bg-highlight', title: "Let's start where you are.",
    description: 'How much money do you currently have for your business?', action: 'Review amount' },
  { icon: Check, color: 'bg-support', title: "Here's to new beginnings!",
    description: "Every little step matters. I'm here for all of them.", action: "Let's get started" },
]

function StepIcon({ step }) {
  const reduced = useReducedMotion()
  const { icon: Icon, color } = steps[step]
  return (
    <motion.div aria-hidden="true" initial={reduced ? false : { opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22 }}
      className={`setup-icon ${color}`}>
      {step === 3 && !reduced ? (
        <svg width="36" height="36" viewBox="0 0 24 24">
          <motion.path d="M5 12l5 5L20 7" fill="none" stroke="currentColor" strokeWidth="2"
            strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }}
            animate={{ pathLength: 1 }} transition={{ duration: 0.4, delay: 0.12 }} />
        </svg>
      ) : <Icon size={34} strokeWidth={1.75} />}
    </motion.div>
  )
}

function Summary({ answers, locked, edit, disabled }) {
  const t = useTranslation()
  return (
    <dl className="rounded-panel border border-ink/15 bg-white px-5 text-left">
      {summaryRows(answers).map(([label, value], index) => (
        <div key={label} className="flex flex-wrap justify-between">
          <dt className="text-sm text-ink/80">{t(label)}</dt>
          <dd className="flex max-w-full items-center gap-2 font-bold">
            <span className="min-w-0">{(index === 2 && answers.unit !== 'Other') || index === 3 ? t(value) : value}</span>
            {!locked[index] && <button type="button" disabled={disabled}
              onClick={() => edit([0, 1, 1, 2][index])} aria-label={t('Edit {label}', { label: t(label) })}
              className="min-h-10 cursor-pointer px-1 text-sm text-action underline underline-offset-4">{t("Edit")}</button>}
          </dd>
        </div>
      ))}
    </dl>
  )
}

export default function Onboarding({ account, locale, onLocaleChange, onHome, records = {},
  draft, busy, progress, message, recovery, onSubmit }) {
  const t = useTranslation()
  const cashSaved = records.business?.opening_cash != null
  const locked = [records.business, records.product, records.product, cashSaved]
  const first = !records.business ? 0 : !records.product ? 1 : cashSaved ? 3 : 2
  const [step, setStep] = useState(draft ? 3 : first)
  const [editing, setEditing] = useState(false)
  const [answers, setAnswers] = useState(() => draft ?? mergeSaved({
    business: '', product: '', unit: '', customUnit: '', cash: '', confirmed: null,
  }, records))
  const [review, setReview] = useState(false)
  const [notice, setNotice] = useState(false)
  const heading = useRef(null)
  const current = steps[step]
  const amount = cashAmount(answers.cash)
  const valid = [
    validName(answers.business),
    validName(answers.product) && validName(selectedUnit(answers)) &&
      (answers.unit !== 'Other' || validName(answers.customUnit)),
    amount !== null,
    true,
  ][step]

  useEffect(() => {
    window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
  }, [step, review])

  function change(name, value) {
    setAnswers(previous => ({ ...previous, [name]: value,
      confirmed: name === 'cash' ? null : previous.confirmed }))
  }

  function back() {
    setNotice(false)
    setEditing(false)
    if (review) setReview(false)
    else if (step > first) setStep(step === 3 && cashSaved ? 1 : step - 1)
    else onHome()
  }

  function showSummary(confirmed) {
    setEditing(false)
    setAnswers(previous => ({ ...previous, confirmed }))
    setReview(false)
    setStep(3)
  }

  function advance(event) {
    event.preventDefault()
    if (!valid || busy) return
    if (step === 3) return onSubmit ? onSubmit(answers, recovery) : setNotice(true)
    if (review) return showSummary(amount)
    if (step === 2) return setReview(true)
    if (editing || (step === 1 && cashSaved)) return showSummary(answers.confirmed)
    setStep(step + 1)
  }

  return (
    <div className="mx-auto flex min-h-svh max-w-6xl flex-col px-4 pb-10 sm:px-8">
      <Header compact account={account} locale={locale} onLocaleChange={onLocaleChange} />
      <main className="mx-auto my-auto w-full max-w-md text-center">
        <div className="flex items-center justify-between">
          <button type="button" onClick={back} disabled={busy || recovery}
            className="flex min-h-12 cursor-pointer items-center gap-2 rounded-lg font-bold hover:text-action">
            <ArrowLeft aria-hidden="true" size={18} />
            {t(review ? 'Edit amount' : step === first ? (account ? 'Home' : 'Exit preview') : 'Back')}
          </button>
          <span className="text-sm font-bold">{t('Step {step} of 4', { step: step + 1 })}</span>
        </div>
        <div className="setup-progress" role="progressbar" aria-label={t("Business setup")}
          aria-valuemin={0} aria-valuemax={4} aria-valuenow={step + 1}>
          {steps.map(({ title }, i) => (
            <span key={title} data-filled={i <= step} />
          ))}
        </div>
        <StepIcon key={`icon-${step}`} step={step} />
        {step === 0 && <p className="mb-3 text-xs font-bold tracking-[0.16em] text-action">{t("A LITTLE ABOUT YOUR WORLD")}</p>}
        <h1 ref={heading} tabIndex={-1} className="text-3xl leading-tight font-extrabold tracking-tight text-balance outline-none sm:text-4xl">
          {t(review ? 'Review your opening cash' : current.title)}
        </h1>
        <p className="mt-3 text-balance sm:text-lg">
          {t(review ? 'Is this the amount available for your business right now?' : current.description)}
        </p>

        <form key={review ? 'review' : step} onSubmit={advance} noValidate autoComplete="off" className="setup-form mt-7">
          {step === 0 && <Field name="business" label={t("What do you call your business?")}
            placeholder={t("Enter your business name")} value={answers.business} change={change}
            helper={t("Don't have an official name? That's perfectly fine. Use whatever you call your work.")} />}
          {step === 1 && <ProductFields answers={answers} change={change} />}
          {step === 2 && (review ? (
            <p className="cash-review rounded-2xl p-5 font-heading text-2xl font-extrabold wrap-anywhere tabular-nums">
              {formatCash(amount)}
            </p>
          ) : (
            <Field name="cash" label={t("Opening cash in INR (optional)")} placeholder={t("Enter an amount")}
              value={answers.cash} change={change}
              helper={t("Include only money available for your business today. Leave out personal savings and money you expect to receive.")} />
          ))}
          {step === 3 && <Summary answers={answers} locked={locked} disabled={busy || recovery}
            edit={index => { setStep(index); setEditing(true); setNotice(false) }} />}
          {step === 3 && message && !progress && <p role="alert" className="mt-3 text-sm text-action">{t(message)}</p>}
          <Button type="submit" disabled={!valid || busy}
            className="mt-6 min-h-14 w-full disabled:cursor-not-allowed disabled:bg-accent disabled:text-ink motion-safe:transition motion-safe:enabled:active:scale-[.98]">
            {t(progress || (recovery ? 'Check saved details' : review ? 'Confirm amount' : current.action))}
            <ArrowRight size={18} aria-hidden="true" />
          </Button>
          {step === 2 && !review && <button type="button" disabled={busy} onClick={() => showSummary(null)}
            className="mt-2 min-h-12 cursor-pointer rounded-lg font-bold text-action underline-offset-4 hover:underline">
            {t("I'll do this later")}
          </button>}
        </form>
        {step === 0 && <p className="mt-6 text-sm">{t("One little step at a time. ♡")}</p>}
        {step === 3 && <p role="status" className="mt-4 text-sm text-ink/80">
          {onSubmit ? (progress ? <span className="sr-only">{t(progress)}</span> : t('We’ll keep existing records and save only missing details.'))
            : notice ? t('Preview only. Nothing was saved. You can go back to edit your answers.') : t('UI preview only. Your information has not been saved.')}
        </p>}
      </main>
    </div>
  )
}
