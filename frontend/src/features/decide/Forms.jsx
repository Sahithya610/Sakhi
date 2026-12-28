import { useState } from 'react'
import { ArrowRight, Check, Pencil } from 'lucide-react'
import Button from '../../components/ui/Button'
import { activityDates } from '../understand/clarifications'
import { formatDecimal } from '../business/format'
import { orderErrors, profileErrors, receiptErrors } from './rules'

export function Terms({ order, product }) {
  return <dl className="grid grid-cols-1 gap-4 rounded-2xl bg-canvas p-4 sm:grid-cols-3">
    <div><dt>Quantity</dt><dd>{formatDecimal(order.quantity)} {product.unit}</dd></div>
    <div><dt>Price per unit</dt><dd>{formatDecimal(order.unit_selling_price, true)}</dd></div>
    <div><dt>Delivery deadline</dt><dd>{order.deadline.includes('T') ? new Intl.DateTimeFormat('en-IN', {
      dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
    }).format(new Date(order.deadline)) + ' IST' : order.deadline}</dd></div>
  </dl>
}

function Field({ label, name, type = 'text', value, set, errors, min, hint }) {
  return <label className="block min-w-0 font-bold">{label}
    {hint && <span className="mt-1 block text-sm font-normal">{hint}</span>}
    <input type={type} name={name} value={value} min={min} inputMode={type === 'text' ? 'decimal' : undefined}
      aria-invalid={Boolean(errors[name])} aria-describedby={errors[name] ? name + '-help' : undefined}
      className="mt-2 block min-h-13 w-full min-w-0 rounded-2xl border border-ink/30 bg-canvas px-3 font-medium"
      onChange={e => set({ [name]: e.target.value })} />
    {errors[name] && <span id={name + '-help'} role="alert" className="mt-1 block text-sm text-action">{errors[name]}</span>}
  </label>
}

export function Choice({ checked, change, children }) {
  return <label className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl bg-canvas px-3 py-2 text-sm font-semibold">
    <input className="size-5 shrink-0 accent-action" type="checkbox" checked={Boolean(checked)}
      onChange={e => change(e.target.checked)} />{children}
  </label>
}

const labels = {
  order: ['Tell me about the order', 'Review order details', 'Check this order'],
  cost: ['What does a batch cost?', 'Review production costs', 'Save production costs'],
  advance: ['What did you receive?', 'Review actual receipt', 'Confirm advance received'],
}

export default function Forms({ state, advisor }) {
  const [errors, setErrors] = useState({})
  const { page, product, proposal, profile } = state
  const kind = page.replace('Review', '')
  const editing = kind === page
  const values = state[kind]
  const [title, review, submit] = labels[kind]
  const { unit } = product
  function set(change) {
    setErrors({})
    advisor.input({ [kind]: { ...values, ...change } })
  }
  function field(name, label, hint, type, min) {
    return <Field {...{ name, label, hint, errors, set, type, min }} value={values[name]} />
  }
  function next(event) {
    event.preventDefault()
    const validate = { cost: profileErrors, order: orderErrors, advance: receiptErrors }[kind]
    const issues = validate(values)
    const first = Object.keys(issues)[0]
    if (first) {
      setErrors(issues)
      event.currentTarget.elements.namedItem(first)?.focus()
      return
    }
    advisor.input({ page: kind + 'Review' })
  }
  const back = kind === 'cost' ? state.returnTo : kind === 'advance' ? 'result' : 'welcome'
  return <section className="advisor-card advisor-open">
    <p className="text-sm font-bold text-action">{product.name} · {unit}</p>
    <h1 className="text-2xl font-extrabold sm:text-3xl">{editing ? title : review}</h1>
    {kind === 'order' && proposal && <div className="rounded-2xl bg-highlight p-4 text-sm">
      <strong>Check what I understood.</strong> Confirm the product and correct any details before checking.
      <p>{[proposal.product_name, proposal.unit, proposal.date_reference, proposal.evidence].filter(Boolean).join(' · ')}</p>
      {proposal.unresolved?.map((note, i) => <p key={i}>{note}</p>)}
    </div>}
    {editing ? <form onSubmit={next} noValidate className="grid grid-cols-1 gap-4">
      {kind === 'order' && <>
        {field('quantity', 'How many ' + unit + ' did the customer ask for?', 'Use up to three decimal places.')}
        {field('unit_selling_price', 'Selling price per unit (₹)', 'Enter the price of one unit, not the total.')}
        {field('deadline', 'When is delivery due?', 'Through the end of the day in India.', 'date', activityDates()[0])}
        <button type="button" className="advisor-link justify-self-start" onClick={advisor.openCosts}>
          {profile ? 'Edit production costs' : 'Set up production costs first'}</button>
      </>}
      {kind === 'cost' && <>
        <p>A batch is what you make in one go. For example, include the ingredients and packaging used for the entire batch.</p>
        {field('batch_quantity', 'How many ' + unit + ' in one batch?')}
        {field('batch_material_cost', 'Total material cost for the batch (₹)', 'Leave out labour, delivery and overheads.')}
        <Choice checked={values.cost_estimated} change={value => set({ cost_estimated: value })}>This batch cost is an estimate</Choice>
        <Choice checked={values.daily_capacity === null}
          change={unknown => set({ daily_capacity: unknown ? null : profile?.daily_capacity ?? '', capacity_estimated: false })}>
          I don’t know my daily capacity yet</Choice>
        {values.daily_capacity !== null && <>
          {field('daily_capacity', 'How many ' + unit + ' can you make per day?', 'Capacity must be positive. Zero capacity cannot be saved.')}
          <Choice checked={values.capacity_estimated} change={value => set({ capacity_estimated: value })}>My daily capacity is an estimate</Choice>
        </>}
      </>}
      {kind === 'advance' && <>
        <p>Only record money you have already received. A request or a promise to pay does not change your cash.</p>
        <p>Already recorded for this order · <strong>{formatDecimal(state.result.inputs.advances_received, true)}</strong></p>
        {field('amount', 'Actual amount received (₹)')}
        {field('when', 'Receipt date and time in India', 'Leave blank to use the time of confirmation.', 'datetime-local')}
      </>}
      <div className="flex flex-wrap gap-3">
        <Button type="submit">{review}<ArrowRight size={18} aria-hidden="true" /></Button>
        <Button variant="secondary" onClick={() => advisor.input({ page: back })}>Back</Button>
      </div>
    </form> : <>
      {kind === 'order' && <>
        <Terms product={product} order={values} />
        <p>This creates a new pending order. It does not reserve stock, accept an order or change your cash.</p>
        {state.checkUnknown && <Choice checked={false} change={() => advisor.input({ checkUnknown: false })}>
          I understand the previous request may have created an order. Allow a separate new check.</Choice>}
      </>}
      {kind === 'cost' && <>
        <dl className="space-y-3 rounded-2xl bg-canvas p-4">
          <div><dt>Batch size</dt><dd>{formatDecimal(values.batch_quantity)} {unit}</dd></div>
          <div><dt>Batch materials</dt><dd>{formatDecimal(values.batch_material_cost, true)} · {values.cost_estimated ? 'Estimated' : 'Reported'}</dd></div>
          <div><dt>Daily capacity</dt><dd>{values.daily_capacity === null ? 'Unknown' :
            formatDecimal(values.daily_capacity) + ' ' + unit + (values.capacity_estimated ? ' · Estimated' : ' · Reported')}</dd></div>
        </dl>
        <p>Saving replaces the current cost settings for this product. No expense will be recorded.</p>
        {(!profile || (profile.daily_capacity != null && values.daily_capacity == null)) &&
          <p className="rounded-2xl bg-highlight p-4">{!profile ? 'Existing settings can only be read from a checked order or a saved profile in this session. ' : ''}
            {values.daily_capacity === null && 'Saving unknown capacity will clear any earlier daily capacity.'}</p>}
      </>}
      {kind === 'advance' && <>
        <p className="text-3xl font-bold">{formatDecimal(values.amount, true)}</p>
        <p>{values.when ? values.when.replace('T', ' ') + ' IST' : 'At confirmation time'}</p>
        <Terms product={product} order={state.result.inputs.terms} />
        <Choice checked={state.received} change={received => advisor.input({ received })}>
          I received this money for this order and haven’t already recorded it.</Choice>
        {errors.when && <p role="alert">{errors.when}</p>}
      </>}
      <div className="flex flex-wrap gap-3">
        <Button disabled={Boolean(kind === 'advance' ? !state.received : kind === 'order' && state.checkUnknown)}
          onClick={{ order: advisor.check, cost: advisor.saveProfile, advance: advisor.advance }[kind]}>
          <Check aria-hidden="true" size={18} />{submit}
        </Button>
        <Button variant="secondary" onClick={() => advisor.input({ page: kind, received: false })}><Pencil size={16} aria-hidden="true" />Edit details</Button>
      </div>
    </>}
  </section>
}
