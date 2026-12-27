import { useLayoutEffect, useRef, useState } from 'react'
import { HandCoins, LoaderCircle, Pencil, ReceiptText, ShieldCheck, ShoppingBag } from 'lucide-react'
import { rupees, proposedSale, transactions, validateEdit } from '../../utils/transactionReview'
import BusinessEffects from './BusinessEffects'
import Button from './Button'

const badges = {
  sale: { icon: ShoppingBag, color: 'bg-accent' },
  expense: { icon: ReceiptText, color: 'bg-highlight' },
  payment: { icon: HandCoins, color: 'bg-support' },
}

function fieldsFor(type, values) {
  const config = transactions[type]
  const fields = [{ name: config.field, label: config.label }]
  if (type === 'sale') fields.push({ name: 'quantity', label: 'Quantity', mode: 'numeric' })
  fields.push({ name: 'amount', label: config.total, mode: 'decimal' })
  if (type === 'payment') fields.push({ name: 'description', label: 'Payment description' })
  fields.push({ name: 'paymentStatus', label: type === 'payment' ? 'Payment purpose' : 'Payment status', options: config.statuses })
  if (type === 'payment' && values.paymentStatus === 'newSale') {
    fields.push(
      { name: 'product', label: 'Product' },
      { name: 'quantity', label: 'Quantity', mode: 'numeric' },
      { name: 'saleTotal', label: 'Total sale amount', mode: 'decimal' },
    )
  }
  if (type === 'sale' && values.paymentStatus === 'partial') {
    fields.push({ name: 'received', label: 'Amount received', mode: 'decimal' })
  }
  return fields
}

function ReviewForm({ type, details, onUpdate, onCancel }) {
  const [draft, setDraft] = useState(details)
  const [errors, setErrors] = useState({})

  function submit(event) {
    event.preventDefault()
    const result = validateEdit(type, draft)
    const firstError = Object.keys(result.errors)[0]
    if (firstError) {
      setErrors(result.errors)
      event.currentTarget.elements.namedItem(firstError).focus()
      return
    }
    onUpdate(result.details)
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-4">
      {fieldsFor(type, draft).map(({ name, label, options, mode }) => {
        const control = {
          name,
          value: draft[name] ?? '',
          'aria-invalid': Boolean(errors[name]),
          'aria-describedby': errors[name] ? name + '-error' : undefined,
          className: 'mt-1 min-h-12 w-full rounded-xl border border-ink/30 bg-canvas px-3 text-base',
          onChange: event => {
            setDraft({ ...draft, [name]: event.target.value })
            setErrors({ ...errors, [name]: null })
          },
        }
        return (
          <label key={name} className="min-w-0 text-sm font-medium">
            {label}{mode === 'decimal' && ' (₹)'}
            {options ? (
              <select {...control}>
                {Object.entries(options).map(([key, value]) => <option key={key} value={key}>{value}</option>)}
              </select>
            ) : <input {...control} inputMode={mode} />}
            {errors[name] && <span role="alert" id={name + '-error'} className="mt-1 block text-action">{errors[name]}</span>}
          </label>
        )
      })}
      <div className="flex flex-wrap gap-3">
        <button type="submit" className="min-h-12 cursor-pointer rounded-full bg-action px-5 font-bold text-white hover:bg-action-hover">Update details</button>
        <Button variant="secondary" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  )
}

export default function TransactionReviewCard({ type, details, onUpdate, onConfirm, confirming, disabled, error }) {
  const [editing, setEditing] = useState(false)
  const [hasEdited, setHasEdited] = useState(false)
  const heading = useRef(null)
  const { icon: Icon, color } = badges[type]
  const rows = fieldsFor(type, details).map(({ name, label, options, mode }) => {
    const value = details[name]
    return [label, options ? options[value] : mode === 'decimal' ? rupees(value) : value]
  })
  const sale = proposedSale(type, details)
  if (sale) {
    const { paid, due } = sale
    if (details.paymentStatus === 'full') rows.push(['Amount received', rupees(paid)])
    if (due > 0) rows.push(['Amount yet to receive', rupees(due)])
  }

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
            {editing ? "Let's get the details right" : transactions[type].title}
          </h2>
          {!editing && <p className="text-sm">Ready for your review</p>}
        </div>
        <span className="rounded-full bg-highlight px-3 py-1 text-xs font-bold">Not saved</span>
      </div>

      {editing ? (
        <ReviewForm type={type} details={details} onCancel={() => changeMode(false)}
          onUpdate={values => { onUpdate(values); changeMode(false) }} />
      ) : (
        <>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className="font-bold">{value}</dd>
              </div>
            ))}
          </dl>
          <BusinessEffects type={type} details={details} reveal={!hasEdited} />
          <div className="flex flex-wrap gap-3">
            <Button onClick={onConfirm} disabled={disabled}>
              <span className="inline-flex min-w-30 items-center justify-center gap-1">
                {confirming ? <><LoaderCircle size={16} aria-hidden="true" className="motion-safe:animate-spin" />Confirming...</> : 'Confirm & save'}
              </span>
            </Button>
            <Button variant="secondary" disabled={disabled} onClick={() => changeMode(true)}>
              <Pencil aria-hidden="true" size={17} /> Edit details
            </Button>
          </div>
          <p role="status" className="flex items-start gap-2 text-sm">
            <ShieldCheck aria-hidden="true" className="shrink-0" size={18} />
            {error || (confirming ? 'Confirming for this demo only…' : 'For this demo conversation only.')}
          </p>
        </>
      )}
    </article>
  )
}
