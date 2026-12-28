import { useTranslation } from '../../i18n/language'
import { useEffect, useRef, useState } from 'react'
import { CalendarDays, CalendarMinus, CalendarPlus, Clock, HandCoins, Package, Wallet } from 'lucide-react'
import ClarificationOptions from '../../components/ui/ClarificationOptions'
import { activityDates, validAnswer } from './clarifications'

const paymentOptions = [
  { value: 'cash_sale', label: 'Paid in full', description: 'I received the entire amount', icon: Wallet },
  { value: 'credit_sale', label: 'Udhaar', description: 'The full amount is still due', icon: Clock },
  { value: 'partial', label: 'Partially paid', description: 'I received only part of the amount', icon: HandCoins },
]

function displayDate(date, locale) {
  return new Date(date + 'T00:00:00Z').toLocaleDateString(locale, {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata',
  })
}

const action = 'min-h-12 cursor-pointer rounded-full border border-action px-4 font-bold text-action hover:bg-accent disabled:cursor-wait'

function ProductChoices({ draft, field, select, selected, renderInput, catalog }) {
  const t = useTranslation()
  const products = catalog.products?.filter(item => item.is_active === true)
  if (!products) return <p role="status">{t("Checking your registered products…")}</p>
  const product = products.find(item => item.id === draft.fields.product_id)
  if (!products.length || (field === 'quantity' && !product)) {
    return <>
      <p role="alert">{t("I couldn’t find an active product with a registered unit.")}</p>
      <button type="button" className={action} onClick={catalog.reload}>{t("Check products again")}</button>
    </>
  }
  if (field === 'quantity') return renderInput(product.name + ' · ' + product.unit, product.unit)
  return <>
    {draft.extracted_product_name && <p>{t("You mentioned “")}{draft.extracted_product_name}{t("”. Choose only if it matches.")}</p>}
    <ClarificationOptions options={products.map(item => ({
      raw: true, value: item.id, label: item.name, description: item.unit, icon: Package,
    }))} selected={selected} onSelect={select} />
  </>
}

export default function Clarification({ question, answer, correction, busy, cooling, rememberAnswer, catalog }) {
  const t = useTranslation()
  const { field, draft, help, notes } = question
  const [selected, setSelected] = useState(question.previousValue ? 'other' : '')
  const [input, setInput] = useState(question.previousValue ?? '')
  const [invalid, setInvalid] = useState(false)
  const dateInput = useRef(null)
  useEffect(() => {
    if (selected === 'other' && dateInput.current) {
      dateInput.current.focus({ preventScroll: true })
      dateInput.current.form.scrollIntoView({ block: 'nearest' })
    }
  }, [selected])
  const [today, yesterday] = activityDates()
  const date = field === 'occurred_at'
  const amount = field === 'amount'
  const disabled = busy || cooling || correction?.refresh || correction?.partial
  const dates = [
    { value: today, label: 'Today', description: displayDate(today, t.locale), icon: CalendarDays },
    { value: yesterday, label: 'Yesterday', description: displayDate(yesterday, t.locale), icon: CalendarMinus },
    { value: 'other', label: 'Choose another date', icon: CalendarPlus },
  ]
  if (date && help?.suggested_date && ![today, yesterday].includes(help.suggested_date) &&
      validAnswer(field, help.suggested_date)) {
    dates.push({ value: help.suggested_date, label: 'Suggested date', description: displayDate(help.suggested_date, t.locale), icon: CalendarDays })
  }

  function select(option) {
    setSelected(option.value)
    if (option.value !== 'other') {
      answer(draft.id, field, option.value, date ? option.description : option.raw ? option.label : t(option.label))
    }
  }

  function renderInput(label, unit) {
    const hint = date ? 'Choose a valid date up to today.'
      : amount ? 'Use zero or more with up to two decimal places.'
        : 'Enter a positive quantity with up to three decimal places.'
    return (
      <form className="space-y-2" onSubmit={event => {
        event.preventDefault()
        if (!validAnswer(field, input)) return setInvalid(true)
        const text = date ? displayDate(input, t.locale) : amount ? '₹' + input : input + ' ' + unit
        answer(draft.id, field, input, text)
      }}>
        <label className="block font-bold">{unit ? label : t(label)}
          <input ref={date ? dateInput : null} type={date ? 'date' : 'text'} max={date ? today : undefined}
            inputMode={date ? undefined : 'decimal'} value={input} aria-invalid={invalid}
            aria-describedby="answer-hint" onChange={event => {
              setInput(event.target.value)
              rememberAnswer?.(draft.id, field, event.target.value)
              setInvalid(false)
            }}
            className="mt-1 block min-h-12 w-full min-w-0 rounded-xl border border-ink/30 bg-white px-3 font-medium" />
        </label>
        <p id="answer-hint" role={invalid ? 'alert' : undefined} className={invalid ? 'text-action' : 'text-sm'}>{t(hint)}</p>
        <button className={action}>{t("Apply answer")}</button>
      </form>
    )
  }

  return (
    <div className="max-w-md space-y-2 px-1 text-sm [overflow-wrap:anywhere] sm:ml-10 sm:text-base">
      {notes.map((note, index) => <p key={index}>{t(note)}</p>)}
      {question.originalNotes?.length > 0 && <details>
        <summary className="cursor-pointer text-action">{t("Original questions")}</summary>
        {question.originalNotes.map((note, index) => <p key={index}>{note}</p>)}
      </details>}
      <fieldset disabled={Boolean(disabled)} className="min-w-0 space-y-2">
        {date && <ClarificationOptions options={dates} selected={selected} onSelect={select} />}
        {date && selected === 'other' && renderInput('Activity date')}
        {field === 'event_type' && <ClarificationOptions options={paymentOptions} selected={selected} onSelect={select} />}
        {field === 'amount' && renderInput('Total amount (₹)')}
        {['quantity', 'product_id'].includes(field) && (
          <ProductChoices catalog={catalog} draft={draft} field={field} selected={selected} select={select} renderInput={renderInput} />
        )}
      </fieldset>
      {busy && <p role="status">{t("Checking your draft…")}</p>}
      {correction && <p role="alert">{t(correction.error)}</p>}
      {correction?.refresh && <button className={action} disabled={Boolean(cooling)} type="button"
        onClick={() => answer(draft.id, field, null, correction.label, true)}>{t("Check latest draft")}</button>}
    </div>
  )
}
