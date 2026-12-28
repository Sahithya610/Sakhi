import { motion, useReducedMotion } from 'motion/react'
import { Boxes, CalendarDays, CircleCheck, HandCoins, Package, RefreshCw, Signpost, Wallet } from 'lucide-react'
import Button from '../../components/ui/Button'
import { formatDecimal } from '../business/format'
import { Choice, Terms } from './Forms'
import { canAccept } from './rules'

const advice = {
  feasible: 'This order looks possible',
  conditional: 'Possible, with conditions',
  infeasible: 'This order doesn’t fit the current plan',
  unknown: 'We need more information',
}

function Reading({ label, reading, unit, alert }) {
  const unknown = reading?.state === 'unknown' || reading?.value == null
  return <div>
    <dt>{label}</dt>
    <dd className={`text-xl ${alert ? 'text-action' : ''} ${reading?.value?.length > 10 ? 'advisor-long' : ''}`}>
      {unknown ? 'Unknown' : formatDecimal(reading.value, !unit)}
      {!unknown && unit && <span className="text-base"> {unit}</span>}
    </dd>
    {!unknown && <span className="text-xs font-medium capitalize">{reading.state}</span>}
  </div>
}

// Floating point is used only for decorative proportions. Labels always use
// the exact decimal strings from the decision.
function Meter({ value, total, color }) {
  const reduced = useReducedMotion()
  if (value == null || total == null || !(Number(total) > 0)) return null
  const ratio = Math.max(0, Math.min(1, Number(value) / Number(total)))
  return <div aria-hidden="true" className="advisor-meter overflow-hidden rounded-full">
    <motion.div initial={reduced ? false : { scaleX: 0 }} animate={{ scaleX: ratio }}
      style={{ originX: 0 }} transition={{ duration: reduced ? 0 : 0.55 }} className={'h-full rounded-full ' + color} />
  </div>
}

function Stock({ result, unit }) {
  const available = result.available_stock?.value
  const count = Number(result.requested_quantity)
  const symbols = /^(jars?|pieces?|boxes|box|units?|bottles?)$/i.test(unit) &&
    available != null && result.additional_production_required?.value != null &&
    Number.isInteger(count) && count > 0 && count <= 48 && Number.isInteger(Number(available))
  return <section className="advisor-card advisor-rise">
    <h2><Boxes aria-hidden="true" />Stock readiness</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label="Available stock" reading={result.available_stock} unit={unit} />
      <Reading label="Still to make" reading={result.additional_production_required} unit={unit} />
    </dl>
    {symbols ? <div className="advisor-symbols" aria-hidden="true">
      {Array.from({ length: count }, (_, i) =>
        <Package key={i} style={{ animationDelay: i * 9 + 'ms' }}
          className={`advisor-unit size-6 rounded-md p-1 sm:size-7 ${i < Number(available) ? 'bg-support' : 'bg-accent text-action'}`} />)}
    </div> : <Meter value={available} total={result.requested_quantity} color="bg-ink" />}
    <p className="text-sm">For this order · {formatDecimal(result.requested_quantity)} {unit} requested.
      {available != null && ' Green shows stock ready to use. Peach shows what’s left to make.'}</p>
    {Number(result.committed_quantity) > 0 && <p>Already committed · {formatDecimal(result.committed_quantity)} {unit}</p>}
  </section>
}

function Funding({ result }) {
  const gap = result.cash_shortfall?.value
  const cost = result.estimated_material_cost?.value
  const reserve = result.reserved_material_funding
  const cash = result.available_cash?.value
  const total = cost == null || reserve == null ? null : Number(cost) + Number(reserve)
  return <section className="advisor-card advisor-rise" style={{ animationDelay: '90ms' }}>
    <h2><Wallet aria-hidden="true" />Production funding</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label="Available cash" reading={result.available_cash} />
      <Reading label="Material cost" reading={result.estimated_material_cost} />
      {Number(reserve) > 0 && <div><dt>Earlier orders · reserved</dt><dd>{formatDecimal(reserve, true)}</dd></div>}
    </dl>
    <Meter value={cash} total={total} color="bg-ink" />
    <dl className={`rounded-2xl p-4 ${gap == null || Number(gap) > 0 ? 'bg-highlight' : 'bg-support'}`}>
      <Reading label="Funding shortfall" reading={result.cash_shortfall} alert={Number(gap) > 0} />
    </dl>
    <p className="text-sm">Material costs are for planning. No expense has been recorded.</p>
  </section>
}

function Recommendation({ result }) {
  const { feasibility_status: status, alternatives, conditions } = result
  return <section className={`advisor-card advisor-rise ${status === 'feasible' ? 'bg-support' : 'bg-highlight'}`}
    style={{ animationDelay: '180ms' }}>
    <h2><Signpost aria-hidden="true" />{advice[status]}</h2>
    {conditions.length > 0 && <ul className="space-y-2">
      {conditions.map((condition, i) => <li className="flex gap-2" key={i}>
        <span className="mt-2 size-2 shrink-0 rounded-full bg-action" />{condition}</li>)}
    </ul>}
    {alternatives.length > 0 && <details>
      <summary className="cursor-pointer py-3 font-bold text-action">Options to consider</summary>
      <ul className="advisor-open ml-5 list-disc space-y-2">{alternatives.map((item, i) => <li key={i}>{item}</li>)}</ul>
    </details>}
    {result.suggested_advance != null && <p>Suggested advance · {formatDecimal(result.suggested_advance, true)}. Asking a customer for money does not mean it has arrived.</p>}
  </section>
}

export function Decision({ state, advisor }) {
  const { result, accepted, product, page, stale, refreshFailed } = state
  const final = page === 'accept'
  const profile = result.inputs.profile
  const capacity = profile?.daily_capacity
  return <>
    <div>
      <p className="text-sm font-bold text-action">{product.name} · {accepted ? 'Accepted order' : 'Pending order'}</p>
      <h1 className="mt-1 text-2xl font-extrabold sm:text-3xl">{final ? 'Review before accepting' : 'Here’s how this order looks'}</h1>
    </div>
    <section className="advisor-card">
      <Terms order={result.inputs.terms} product={product} />
      <p><strong>Projected revenue · {formatDecimal(result.projected_revenue, true)}</strong> before costs. This is not cash received.</p>
      <p className="text-sm">Outstanding Udhaar · {formatDecimal(result.outstanding_receivables, true)}. Excluded from available cash.</p>
      <p className="text-sm">Advances received on this order · {formatDecimal(result.inputs.advances_received, true)}</p>
    </section>
    <div key={state.revision} className="advisor-readings grid grid-cols-1 gap-4">
      <Stock result={result} unit={product.unit} />
      <Funding result={result} />
    </div>
    <section className="advisor-card">
      <h2><CalendarDays aria-hidden="true" />Production schedule</h2>
      <dl className="grid gap-3 sm:grid-cols-3">
        <div><dt>Production days</dt><dd>{result.production_days ?? 'Unknown'}</dd></div>
        <div><dt>Daily capacity</dt><dd>{capacity == null ? 'Unknown' : formatDecimal(capacity) + ' ' + product.unit}
          {capacity && profile.capacity_estimated && ' · Estimated'}</dd></div>
        <div><dt>Time and capacity</dt><dd className="capitalize">{result.capacity_assessment}</dd></div>
      </dl>
      {profile ? <p className="text-sm">Batch · {formatDecimal(profile.batch_quantity)} {product.unit} for {formatDecimal(profile.batch_material_cost, true)}
        {profile.cost_estimated && ' · Estimated'}</p> : <p>Batch costs haven’t been supplied.</p>}
    </section>
    <Recommendation key={'advice' + state.revision} result={result} />
    {final ? <>
      <p>Accepting commits you to this order. No money is received and no materials are purchased.</p>
      {result.feasibility_status === 'conditional' && <Choice checked={state.acknowledged}
        change={acknowledged => advisor.input({ acknowledged })}>I understand the conditions above and choose to accept this order.</Choice>}
      <Button disabled={!canAccept(result, state.acknowledged) || stale || refreshFailed} onClick={advisor.accept}>
        <CircleCheck size={19} aria-hidden="true" />Confirm acceptance
      </Button>
      <Button variant="secondary" onClick={() => advisor.input({ page: 'result', acknowledged: false })}>Back to decision</Button>
    </> : <>
      {refreshFailed && <p role="alert" className="font-bold text-action">These readings may be out of date. Reassess before continuing.</p>}
      {stale && <p className="rounded-2xl bg-highlight p-4">The original decision has changed. Review the details and make a fresh pending order check before accepting.</p>}
      <div className="flex flex-wrap gap-3">
        {accepted ? <Button disabled={refreshFailed} onClick={advisor.openAdvance}><HandCoins size={19} aria-hidden="true" />Record actual advance</Button>
          : canAccept(result, true) && !stale && !refreshFailed &&
            <Button onClick={() => advisor.input({ page: 'accept', acknowledged: false })}>Review acceptance</Button>}
        <Button variant="secondary" onClick={advisor.reassess}><RefreshCw size={17} aria-hidden="true" />Reassess same order</Button>
        <Button variant="secondary" onClick={advisor.openCosts}>Update costs & capacity</Button>
        {!accepted && <button className="advisor-link" onClick={advisor.revise}>Edit for a new check</button>}
        <button className="advisor-link" onClick={() => advisor.input({ page: 'welcome' })}>Back to Decide</button>
      </div>
    </>}
  </>
}
