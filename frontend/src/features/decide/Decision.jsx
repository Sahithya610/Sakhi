import { useTranslation } from '../../i18n/language'
import { decisionText } from '../../i18n/translate'
import { motion, useReducedMotion } from 'motion/react'
import { Boxes, CalendarDays, CircleCheck, HandCoins, Package, RefreshCw, Signpost, Wallet } from 'lucide-react'
import Button from '../../components/ui/Button'
import { dateLabel, formatDecimal } from '../business/format'
import { useCallback } from 'react'
import { useRead } from '../business/useRead'
import { readStock } from '../stock/entry'
import { Feedback } from '../business/Snapshot'
import { Choice, Terms } from './Forms'
import { canAccept, sameDecimal } from './rules'
import SpeakerControl from '../../components/ui/SpeakerControl'
import useSpeech from '../../hooks/useSpeech'
import { guidance } from './guidance'

function Reading({ label, reading, unit, alert, provisional }) {
  const t = useTranslation()
  const unknown = reading?.state === 'unknown' || reading?.value == null
  return <div>
    <dt>{t(label)}</dt>
    <dd className={`text-xl ${alert ? 'text-action' : ''} ${reading?.value?.length > 10 ? 'advisor-long' : ''}`}>
      {t(unknown ? 'Unknown' : formatDecimal(reading.value, !unit))}
      {!unknown && unit && <span className="text-base"> {unit}</span>}
    </dd>
    {!unknown && !provisional && <span className="text-xs font-medium capitalize">{t(reading.state)}</span>}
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

function Stock({ result, unit, provisional }) {
  const t = useTranslation()
  const available = result.available_stock?.value
  const count = Number(result.requested_quantity)
  const symbols = /^(jars?|pieces?|boxes|box|units?|bottles?)$/i.test(unit) &&
    available != null && result.additional_production_required?.value != null &&
    Number.isInteger(count) && count > 0 && count <= 48 && Number.isInteger(Number(available))
  return <section className="advisor-card advisor-rise">
    <h2><Boxes aria-hidden="true" />{t("Stock readiness")}</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label={t("Available stock")} reading={result.available_stock} unit={unit} provisional={provisional} />
      <Reading label={t("Still to make")} reading={result.additional_production_required} unit={unit} provisional={provisional} />
    </dl>
    {provisional ? null : symbols ? <div className="advisor-symbols" aria-hidden="true">
      {Array.from({ length: count }, (_, i) =>
        <Package key={i} style={{ animationDelay: i * 9 + 'ms' }}
          className={`advisor-unit size-6 rounded-md p-1 sm:size-7 ${i < Number(available) ? 'bg-support' : 'bg-accent text-action'}`} />)}
    </div> : <Meter value={available} total={result.requested_quantity} color="bg-ink" />}
    <p className="text-sm">{t("For this order ·")} {formatDecimal(result.requested_quantity)} {unit} {t("requested.")}
      {!provisional && available != null && t(' Green shows stock ready to use. Peach shows what’s left to make.')}</p>
    {Number(result.committed_quantity) > 0 && <p>{t("Already committed ·")} {formatDecimal(result.committed_quantity)} {unit}</p>}
  </section>
}

function Funding({ result, provisional }) {
  const t = useTranslation()
  const gap = result.cash_shortfall?.state === 'unknown' ? null : result.cash_shortfall?.value
  const cost = result.estimated_material_cost?.value
  const reserve = result.reserved_material_funding
  const cash = result.available_cash?.value
  const total = cost == null || reserve == null ? null : Number(cost) + Number(reserve)
  return <section className="advisor-card advisor-rise" style={{ animationDelay: '90ms' }}>
    <h2><Wallet aria-hidden="true" />{t("Production funding")}</h2>
    <dl className="advisor-values grid grid-cols-2 gap-3">
      <Reading label={t("Available cash")} reading={result.available_cash} />
      <Reading label={t("Estimated materials for this order")} reading={result.estimated_material_cost} provisional={provisional} />
      {Number(reserve) > 0 && <div><dt>{t("Earlier orders · reserved")}</dt><dd>{formatDecimal(reserve, true)}</dd></div>}
    </dl>
    {!provisional && <Meter value={cash} total={total} color="bg-ink" />}
    <dl className={`funding-result rounded-2xl p-4 ${provisional || gap == null || Number(gap) > 0 ? 'bg-highlight' : 'bg-support'}`}>
      <Reading label={t("Funding shortfall")} reading={result.cash_shortfall} provisional={provisional} alert={Number(gap) > 0} />
    </dl>
    <p className="text-sm">{t("This estimate covers materials for new production only. No expense has been recorded.")}</p>
  </section>
}

function SpokenAdvice({ text }) {
  const t = useTranslation()
  const speech = useSpeech(t.locale)
  return <SpeakerControl id="decision" speech={speech} text={text} />
}

function Actions({ state, advisor, primary, main = false }) {
  const t = useTranslation()
  const { result, accepted, stale, refreshFailed } = state
  const show = name => (name === primary) === main
  const variant = main ? 'primary' : 'secondary'
  return <div className="flex flex-wrap gap-3">
    {show('accept') && !accepted && canAccept(result, true) && !stale && !refreshFailed && !state.needsRecount &&
      <Button variant={variant} onClick={() => advisor.input({ page: 'accept', acknowledged: false })}>{t("Review acceptance")}</Button>}
    {show('stock') && state.canStock && <Button variant={variant} onClick={advisor.openStock}>{t('Correct stock')}</Button>}
    {show('cash') && state.canCash && !refreshFailed && result.reason_codes?.includes('unknown_cash') &&
      result.available_cash?.value == null && <Button variant={variant} onClick={advisor.openCash}>{t('Review opening cash')}</Button>}
    {show('refresh') && <Button variant={variant} onClick={advisor.reassess}>
      <RefreshCw size={17} aria-hidden="true" />{t("Reassess same order")}
    </Button>}
    {show('costs') && !refreshFailed && <Button variant={variant} onClick={() => advisor.openCosts(main)}>{t("Update costs & capacity")}</Button>}
    {show('revise') && !accepted && <Button variant={variant} onClick={advisor.revise}>{t("Edit for a new check")}</Button>}
    {!main && accepted && <Button variant="secondary" disabled={refreshFailed} onClick={advisor.openAdvance}>
      <HandCoins size={19} aria-hidden="true" />{t("Record advance only after payment")}
    </Button>}
    {!main && <button className="advisor-link" onClick={() => advisor.input({ page: 'welcome' })}>{t("Back to Decide")}</button>}
  </div>
}

function Recommendation({ state, advisor, advice, demo, final }) {
  const t = useTranslation()
  const { result, refreshFailed, stale } = state
  const { title, why, step, action, options } = advice
  const reasons = final ? result.conditions.map(item => decisionText(t, item)) : why
  const current = !refreshFailed && (!stale || state.reassessed)
  return <section className={`advisor-card advisor-rise ${current && !advice.provisional && result.feasibility_status === 'feasible' ? 'bg-support' : 'bg-highlight'}`}>
    {final ? <h2><Signpost aria-hidden="true" />{title}</h2> :
      <h1 className="flex items-start gap-3 text-2xl font-extrabold sm:text-3xl">
        <Signpost aria-hidden="true" className="mt-1 shrink-0" />{current ? title : t('Check this order again')}
      </h1>}
    {current && reasons.length > 0 && <ul className="advisor-conditions space-y-2">
      {reasons.map((item, i) => <li className="flex gap-2" key={i}>
        <span className="mt-2 size-2 shrink-0 rounded-full bg-action" />{item}</li>)}
    </ul>}
    {!final && <>
      <div className="rounded-2xl bg-canvas p-4">
        <p className="text-sm font-bold text-action">{t('Next step')}</p>
        <p className="font-bold" role={current ? undefined : 'alert'}>{step}</p>
        {action && <div className="mt-3"><Actions state={state} advisor={advisor} primary={action} main /></div>}
      </div>
      {current && !demo && !state.busy &&
        <SpokenAdvice text={[title, ...why, step].join(' ')} />}
    </>}
    {current && options.length > 0 && <details>
      <summary className="cursor-pointer py-3 font-bold text-action">{t("Options to consider")}</summary>
      <ul className="advisor-open ml-5 list-disc space-y-2">
        {options.map((item, i) => <li key={i}>{item}</li>)}
      </ul>
    </details>}
  </section>
}

export function Decision({ state: current, advisor, demo, business, check }) {
  const t = useTranslation()
  const load = useCallback(signal => readStock(business, 0, signal), [business])
  const request = useRead(check && !demo ? load : null, current.revision)
  const report = !request.loading && !request.failed && request.data
  const different = report && (!sameDecimal(report.recorded.value, current.result.inputs.inventory) ||
    (!current.result.inputs.unresolved_stock && report.pending.some(item => !sameDecimal(item.discrepancy.value, '0'))))
  const state = { ...current, canStock: Boolean(check && !demo), canCash: Boolean(business?.openingCash && !demo),
    refreshFailed: current.refreshFailed || Boolean(different) }
  const { result, accepted, product, page, stale, refreshFailed } = state
  const final = page === 'accept'
  const profile = result.inputs.profile
  const capacity = profile?.daily_capacity
  const advice = guidance(state, t)
  return <>
    <div>
      <p className="text-sm font-bold text-action">{t(accepted ? 'Accepted order' : 'Pending order')} · {formatDecimal(result.requested_quantity)} {product.unit}</p>
      {final && <h1 className="mt-1 text-2xl font-extrabold sm:text-3xl">{t('Review before accepting')}</h1>}
    </div>
    <Recommendation key={state.revision} state={state} advisor={advisor} advice={advice} demo={demo} final={final} />
    {stale && state.reassessed && !refreshFailed && <p className="rounded-xl bg-highlight p-3">
      {t('The original decision has changed. Review the details and make a fresh pending order check before accepting.')}
    </p>}
    {state.canStock && (request.loading || request.failed) && <Feedback request={request} label="recorded stock" />}
    {report && <section className="advisor-card">
      <p>{t('Recorded stock')} · <strong>{formatDecimal(report.recorded.value)} {product.unit}</strong></p>
      {report.latest_count && <p>{t('Latest physical count')} · {formatDecimal(report.latest_count.quantity)} {product.unit}
        {' · '}{dateLabel(report.latest_count.observed_at, report.timezone, t.locale)}</p>}
      {report.pending.map(item => <p key={item.id}>{t('Pending stock check')} · {t('Difference')} {formatDecimal(item.discrepancy.value)} {product.unit}
        {item.stale && ' · ' + t('Stock changed. Please count again.')}</p>)}
    </section>}
    <section className="advisor-card">
      {final && <Terms order={result.inputs.terms} product={product} />}
      <dl className="grid gap-3 sm:grid-cols-2">
        <div><dt>{t('Expected sales before costs')}</dt><dd className="text-xl">{t(formatDecimal(result.projected_revenue, true))}</dd></div>
        <div><dt>{t('Advance already received')}</dt><dd className="text-xl">{t(formatDecimal(result.inputs.advances_received, true))}</dd></div>
      </dl>
      <p className="text-sm">{t('Only money you have received counts as cash.')}</p>
    </section>
    <details className="advisor-card" key={page} open={final}>
      <summary className="cursor-pointer py-3 font-bold text-action">{t('Order details and calculations')}</summary>
      <div className="advisor-open grid gap-4">
        {advice.provisional && <p className="rounded-xl bg-highlight p-3 font-bold">{t('Provisional figures. Check the current information before relying on these estimates.')}</p>}
        <div key={'readings' + state.revision} className="advisor-readings grid grid-cols-1 gap-4">
          <Stock result={result} unit={product.unit} provisional={advice.provisional} />
          <Funding result={result} provisional={advice.provisional} />
        </div>
        {!final && <Terms order={result.inputs.terms} product={product} />}
        <p>{t("Outstanding Udhaar ·")} {t(formatDecimal(result.outstanding_receivables, true))}{t(". Excluded from available cash.")}</p>
        <h2><CalendarDays aria-hidden="true" />{t("Production schedule")}</h2>
        <dl className="grid gap-3 sm:grid-cols-3">
          <div><dt>{t("Production days")}</dt><dd>{t(result.production_days ?? 'Unknown')}</dd></div>
          <div><dt>{t("Daily capacity")}</dt><dd>{capacity == null ? t('Unknown') : formatDecimal(capacity) + ' ' + product.unit}
            {capacity && profile.capacity_estimated && t(' · Estimated')}</dd></div>
          <div><dt>{t("Time and capacity")}</dt><dd className="capitalize">{t(result.capacity_assessment)}</dd></div>
        </dl>
        {profile ? <p className="text-sm">{t("Batch ·")} {formatDecimal(profile.batch_quantity)} {product.unit} {t("for")} {formatDecimal(profile.batch_material_cost, true)}
          {profile.cost_estimated && t(' · Estimated')}</p> : <p>{t("Batch costs haven’t been supplied.")}</p>}
      </div>
    </details>
    {final ? <>
      <p>{t("Accepting commits you to this order. No money is received and no materials are purchased.")}</p>
      {result.feasibility_status === 'conditional' && <Choice checked={state.acknowledged}
        change={acknowledged => advisor.input({ acknowledged })}>{t("I understand the conditions above and choose to accept this order.")}</Choice>}
      <Button disabled={!canAccept(result, state.acknowledged) || stale || refreshFailed || state.needsRecount} onClick={advisor.accept}>
        <CircleCheck size={19} aria-hidden="true" />{t("Confirm acceptance")}
      </Button>
      <Button variant="secondary" onClick={() => advisor.input({ page: 'result', acknowledged: false })}>{t("Back to decision")}</Button>
    </> : <Actions state={state} advisor={advisor} primary={advice.action} />}
  </>
}
