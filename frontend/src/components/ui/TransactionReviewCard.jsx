import { useTranslation } from '../../i18n/language'
import { useLayoutEffect, useRef, useState } from 'react'
import { HandCoins, LoaderCircle, Pencil, ReceiptText, ShoppingBag } from 'lucide-react'
import { activities, activityDates } from '../../features/understand/clarifications'
import { reviewFields, reviewRows, validateChanges } from '../../features/understand/review'
import BusinessEffects from './BusinessEffects'
import { settlement } from '../../features/understand/payments'
import Button from './Button'

const badges = {
  sale: { icon: ShoppingBag, color: 'bg-accent' },
  expense: { icon: ReceiptText, color: 'bg-highlight' },
  payment: { icon: HandCoins, color: 'bg-support' },
}

export function ReviewForm({ fields, products, onUpdate, onCancel, disabled }) {
  const t = useTranslation()
  const [draft, setDraft] = useState(fields)
  const [errors, setErrors] = useState({})

  function submit(event) {
    event.preventDefault()
    const result = validateChanges(fields, draft, products)
    const firstError = Object.keys(result.errors)[0]
    if (firstError) {
      setErrors(result.errors)
      event.currentTarget.elements.namedItem(firstError).focus()
      return
    }
    if (Object.keys(result.changes).length) onUpdate(result.changes)
    else onCancel()
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-4">
      {reviewFields(draft, products).map(({ name, label, options, mode }) => {
        const control = {
          name, disabled,
          value: draft[name] ?? '',
          'aria-invalid': Boolean(errors[name]),
          'aria-describedby': errors[name] ? name + '-error' : undefined,
          className: 'mt-1 min-h-12 w-full rounded-xl border border-ink/30 bg-canvas px-3 text-base',
          onChange: event => {
            if (name === 'event_type' && event.target.value === 'partial') {
              setDraft({ ...draft, received: '' })
            } else setDraft({ ...draft, [name]: event.target.value })
            setErrors({ ...errors, [name]: null })
          },
        }
        return (
          <label key={name} className="min-w-0 text-sm font-medium">
            {t(label)}
            {options ? (
              <select {...control}>
                {Object.entries(options).map(([key, value]) => <option key={key} value={key}>{name === 'product_id' ? value : t(value)}</option>)}
                {name === 'event_type' && <option value="partial">{t('Partially paid')}</option>}
              </select>
            ) : <input {...control} inputMode={mode}
              type={name === 'occurred_at' && !fields.occurred_at?.includes('T') ? 'date' : 'text'}
              max={name === 'occurred_at' ? activityDates()[0] : undefined} />}
            {errors[name] && <span role="alert" id={name + '-error'} className="mt-1 block text-action">{t(errors[name])}</span>}
          </label>
        )
      })}
      <div className="flex flex-wrap gap-3">
        <button disabled={disabled} type="submit" className="min-h-12 cursor-pointer rounded-full bg-action px-5 font-bold text-white hover:bg-action-hover">{t("Update details")}</button>
        <Button variant="secondary" disabled={disabled} onClick={onCancel}>{t("Cancel")}</Button>
      </div>
    </form>
  )
}

export default function TransactionReviewCard({ draft, products, onUpdate, onConfirm, confirming, disabled, policy, retry, children }) {
  const t = useTranslation()
  const [editing, setEditing] = useState(false)
  const [hasEdited, setHasEdited] = useState(false)
  const heading = useRef(null)
  const { fields } = draft
  const type = fields.event_type
  const badge = type === 'credit_repayment' ? 'payment' : type === 'expense' ? 'expense' : 'sale'
  const { icon: Icon, color } = badges[badge]
  const rows = reviewRows(fields, products)

  useLayoutEffect(() => {
    if (document.activeElement === heading.current) {
      heading.current.scrollIntoView({ block: 'start', container: 'nearest' })
    }
  }, [editing])

  function changeMode(value) {
    setEditing(value)
    setHasEdited(true)
    heading.current.focus({ preventScroll: true })
  }

  return (
    <article className="demo-card max-w-2xl space-y-4 rounded-panel border border-ink/15 bg-white p-4 text-ink [overflow-wrap:anywhere] sm:ml-10 sm:p-6">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full p-2.5 ${color}`}><Icon aria-hidden="true" size={22} /></span>
        <div className="min-w-32 flex-1">
          <h2 ref={heading} tabIndex={-1} className="scroll-mt-12 text-lg">
            {t(editing ? "Let's get the details right" : settlement(fields)?.partial ? 'Partially paid' : type === 'cash_sale' ? 'Cash sale' : activities[type])}
          </h2>
        </div>
        <span className="rounded-full bg-highlight px-3 py-1 text-xs font-bold">{t("Not recorded yet")}</span>
      </div>

      {editing ? (
        <ReviewForm fields={fields} products={products} disabled={disabled} onCancel={() => changeMode(false)}
          onUpdate={onUpdate} />
      ) : (
        <>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt>{t(label)}</dt>
                <dd className="font-bold">{label === 'Product' ? value : t(value)}</dd>
              </div>
            ))}
          </dl>
          {children}
          {policy.confirm && <BusinessEffects fields={fields} products={products} reveal={!hasEdited} />}
          <div className="flex flex-wrap gap-3">
            {policy.confirm && <Button onClick={onConfirm} disabled={disabled}>
              <span className="inline-flex min-w-30 items-center justify-center gap-1">
                {confirming ? <><LoaderCircle size={16} aria-hidden="true" className="motion-safe:animate-spin" />{t("Confirming...")}</> : t(settlement(fields)?.partial
                  ? policy.inventory ? 'Confirm stock, sale and payment' : 'Confirm sale and payment'
                  : policy.inventory ? 'Confirm stock and sale' : retry ? 'Retry confirmation' : 'Confirm & record')}
              </span>
            </Button>}
            <Button variant="secondary" disabled={disabled} onClick={() => changeMode(true)}>
              <Pencil aria-hidden="true" size={17} /> {t("Edit details")}
            </Button>
          </div>
          {retry && <p role="status" className="text-sm">{t("Still pending. Retrying uses the same reviewed details.")}</p>}
        </>
      )}
    </article>
  )
}
