import { useTranslation } from '../../i18n/language'
import { decisionText } from '../../i18n/translate'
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
  const t = useTranslation()
  const unknown = reading?.state === 'unknown' || reading?.value == null
  return <div>
    <dt>{t(label)}</dt>
    <dd className={`text-xl ${alert ? 'text-action' : ''} ${reading?.value?.length > 10 ? 'advisor-long' : ''}`}>
      {t(unknown ? 'Unknown' : formatDecimal(reading.value, !unit))}
      {!unknown && unit && <span className="text-base"> {unit}</span>}
    </dd>
    {!unknown && <span className="text-xs font-medium capitalize">{t(reading.state)}</span>}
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
  const t = useTranslation()
  const available = result.available_stock?.value
  const count = Number(result.requested_quantity)
  const symbols = /^(jars?|pieces?|boxes|box|units?|bottles?)$/i.test(unit) &&
    available != null && result.additional_production_required?.value != null &&
    Number.isInteger(count) && count > 0 && count <= 48 && Number.isInteger(Number(available))
  return <section className="advisor-card advisor-rise">
    <h2><Boxes aria-hidden="true" />{t("Stock readiness")}</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label={t("Available stock")} reading={result.available_stock} unit={unit} />
      <Reading label={t("Still to make")} reading={result.additional_production_required} unit={unit} />
    </dl>
    {symbols ? <div className="advisor-symbols" aria-hidden="true">
      {Array.from({ length: count }, (_, i) =>
        <Package key={i} style={{ animationDelay: i * 9 + 'ms' }}
          className={`advisor-unit size-6 rounded-md p-1 sm:size-7 ${i < Number(available) ? 'bg-support' : 'bg-accent text-action'}`} />)}
    </div> : <Meter value={available} total={result.requested_quantity} color="bg-ink" />}
    <p className="text-sm">{t("For this order ·")} {formatDecimal(result.requested_quantity)} {unit} {t("requested.")}
      {available != null && t(' Green shows stock ready to use. Peach shows what’s left to make.')}</p>
    {Number(result.committed_quantity) > 0 && <p>{t("Already committed ·")} {formatDecimal(result.committed_quantity)} {unit}</p>}
  </section>
}

function Funding({ result }) {
  const t = useTranslation()
  const gap = result.cash_shortfall?.value
  const cost = result.estimated_material_cost?.value
  const reserve = result.reserved_material_funding
  const cash = result.available_cash?.value
  const total = cost == null || reserve == null ? null : Number(cost) + Number(reserve)
  return <section className="advisor-card advisor-rise" style={{ animationDelay: '90ms' }}>
    <h2><Wallet aria-hidden="true" />{t("Production funding")}</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label={t("Available cash")} reading={result.available_cash} />
      <Reading label={t("Material cost")} reading={result.estimated_material_cost} />
      {Number(reserve) > 0 && <div><dt>{t("Earlier orders · reserved")}</dt><dd>{formatDecimal(reserve, true)}</dd></div>}
    </dl>
    <Meter value={cash} total={total} color="bg-ink" />
    <dl className={`funding-result rounded-2xl p-4 ${gap == null || Number(gap) > 0 ? 'bg-highlight' : 'bg-support'}`}>
      <Reading label={t("Funding shortfall")} reading={result.cash_shortfall} alert={Number(gap) > 0} />
    </dl>
    <p className="text-sm">{t("Material costs are for planning. No expense has been recorded.")}</p>
  </section>
}

function Recommendation({ result }) {
  const t = useTranslation()
  const { feasibility_status: status, alternatives, conditions } = result
  return <section className={`advisor-card advisor-rise ${status === 'feasible' ? 'bg-support' : 'bg-highlight'}`}
    style={{ animationDelay: '180ms' }}>
    <h2><Signpost aria-hidden="true" />{t(advice[status])}</h2>
    {conditions.length > 0 && <ul className="advisor-conditions space-y-2">
      {conditions.map((condition, i) => <li className="flex gap-2" key={i}>
        <span className="mt-2 size-2 shrink-0 rounded-full bg-action" />{decisionText(t, condition)}</li>)}
    </ul>}
    {alternatives.length > 0 && <details>
      <summary className="cursor-pointer py-3 font-bold text-action">{t("Options to consider")}</summary>
      <ul className="advisor-open ml-5 list-disc space-y-2">{alternatives.map((item, i) => <li key={i}>{decisionText(t, item)}</li>)}</ul>
    </details>}
    {result.suggested_advance != null && <p>{t("Suggested advance ·")} {formatDecimal(result.suggested_advance, true)}{t(". Asking a customer for money does not mean it has arrived.")}</p>}
  </section>
}

export function Decision({ state, advisor }) {
  const t = useTranslation()
  const { result, accepted, product, page, stale, refreshFailed } = state
  const final = page === 'accept'
  const profile = result.inputs.profile
  const capacity = profile?.daily_capacity
  return <>
    <div>
      <p className="text-sm font-bold text-action">{product.name} · {t(accepted ? 'Accepted order' : 'Pending order')}</p>
      <h1 className="mt-1 text-2xl font-extrabold sm:text-3xl">{t(final ? 'Review before accepting' : 'Here’s how this order looks')}</h1>
    </div>
    <section className="advisor-card">
      <Terms order={result.inputs.terms} product={product} />
      <p><strong>{t("Projected revenue ·")} {formatDecimal(result.projected_revenue, true)}</strong> {t("before costs. This is not cash received.")}</p>
      <p className="text-sm">{t("Outstanding Udhaar ·")} {formatDecimal(result.outstanding_receivables, true)}{t(". Excluded from available cash.")}</p>
      <p className="text-sm">{t("Advances received on this order ·")} {formatDecimal(result.inputs.advances_received, true)}</p>
    </section>
    <div key={state.revision} className="advisor-readings grid grid-cols-1 gap-4">
      <Stock result={result} unit={product.unit} />
      <Funding result={result} />
    </div>
    <section className="advisor-card">
      <h2><CalendarDays aria-hidden="true" />{t("Production schedule")}</h2>
      <dl className="grid gap-3 sm:grid-cols-3">
        <div><dt>{t("Production days")}</dt><dd>{t(result.production_days ?? 'Unknown')}</dd></div>
        <div><dt>{t("Daily capacity")}</dt><dd>{capacity == null ? t('Unknown') : formatDecimal(capacity) + ' ' + product.unit}
          {capacity && profile.capacity_estimated && t(' · Estimated')}</dd></div>
        <div><dt>{t("Time and capacity")}</dt><dd className="capitalize">{t(result.capacity_assessment)}</dd></div>
      </dl>
      {profile ? <p className="text-sm">{t("Batch ·")} {formatDecimal(profile.batch_quantity)} {product.unit} {t("for")} {formatDecimal(profile.batch_material_cost, true)}
        {profile.cost_estimated && t(' · Estimated')}</p> : <p>{t("Batch costs haven’t been supplied.")}</p>}
    </section>
    <Recommendation key={'advice' + state.revision} result={result} />
    {final ? <>
      <p>{t("Accepting commits you to this order. No money is received and no materials are purchased.")}</p>
      {result.feasibility_status === 'conditional' && <Choice checked={state.acknowledged}
        change={acknowledged => advisor.input({ acknowledged })}>{t("I understand the conditions above and choose to accept this order.")}</Choice>}
      <Button disabled={!canAccept(result, state.acknowledged) || stale || refreshFailed} onClick={advisor.accept}>
        <CircleCheck size={19} aria-hidden="true" />{t("Confirm acceptance")}
      </Button>
      <Button variant="secondary" onClick={() => advisor.input({ page: 'result', acknowledged: false })}>{t("Back to decision")}</Button>
    </> : <>
      {refreshFailed && <p role="alert" className="font-bold text-action">{t("These readings may be out of date. Reassess before continuing.")}</p>}
      {stale && <p className="rounded-2xl bg-highlight p-4">{t("The original decision has changed. Review the details and make a fresh pending order check before accepting.")}</p>}
      <div className="flex flex-wrap gap-3">
        {accepted ? <Button disabled={refreshFailed} onClick={advisor.openAdvance}><HandCoins size={19} aria-hidden="true" />{t("Record actual advance")}</Button>
          : canAccept(result, true) && !stale && !refreshFailed &&
            <Button onClick={() => advisor.input({ page: 'accept', acknowledged: false })}>{t("Review acceptance")}</Button>}
        <Button variant="secondary" onClick={advisor.reassess}><RefreshCw size={17} aria-hidden="true" />{t("Reassess same order")}</Button>
        <Button variant="secondary" onClick={advisor.openCosts}>{t("Update costs & capacity")}</Button>
        {!accepted && <button className="advisor-link" onClick={advisor.revise}>{t("Edit for a new check")}</button>}
        <button className="advisor-link" onClick={() => advisor.input({ page: 'welcome' })}>{t("Back to Decide")}</button>
      </div>
    </>}
  </>
}
