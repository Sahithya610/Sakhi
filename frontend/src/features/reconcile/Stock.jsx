import { useTranslation } from '../../i18n/language'
import { motion, useReducedMotion } from 'motion/react'
import { PackageOpen } from 'lucide-react'
import Button from '../../components/ui/Button'
import { formatDecimal } from '../business/format'
import { Feedback } from '../business/Snapshot'
import { direction, magnitude, progress, validCount } from './rules'

function Bar({ ratio, tone }) {
  const reduced = useReducedMotion()
  return <div className="stock-track mt-3 overflow-hidden rounded-full bg-ink/10" aria-hidden="true">
    <motion.div className={'h-full origin-left rounded-full ' + tone}
      initial={reduced ? false : { scaleX: 0 }} animate={{ scaleX: ratio }} style={{ originX: 0 }}
      transition={{ duration: reduced ? 0 : 0.4 }} />
  </div>
}

export function Comparison({ recorded, actual, unit, proposed }) {
  const t = useTranslation()
  // Approximate proportions are only used for the decorative bars.
  const max = Math.max(Number(recorded) || 0, Number(actual) || 0, 0.001)
  return <div className="stock-comparison grid grid-cols-2 gap-3">
    {['Recorded', proposed ? 'Proposed stock' : 'Actual'].map((label, index) => {
      const value = index ? actual : recorded
      return <div key={label} className={`rounded-2xl p-3 sm:p-5 ${index ? 'bg-accent' : 'bg-support'}`}>
        <p className="text-sm font-semibold">{t(label)}</p>
        <p className="mt-1 font-heading text-xl font-extrabold sm:text-2xl">
          {value === '' ? '—' : formatDecimal(value)} <span className="text-base">{value && unit}</span>
        </p>
        {value != null && <Bar ratio={Number(value) / max} tone={index ? 'bg-action' : 'bg-ink'} />}
      </div>
    })}
  </div>
}

export function Count({ state, check, balances }) {
  const t = useTranslation()
  const { product, count, intent } = state
  const reading = balances.data?.recorded_inventory
  const valid = validCount(count)
  return <>
    <section className="flex items-center gap-3 rounded-panel bg-accent p-5 sm:gap-8 sm:p-8">
      <div>
        <p className="text-xs font-bold tracking-widest text-action">{t("LET’S GET THINGS IN ORDER")}</p>
        <h1 className="mt-2 text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">{t("Does everything add up?")}</h1>
        <p className="mt-3 max-w-lg">{t("Let’s check your stock together and make sure your business records match reality.")}</p>
      </div>
      <span className="stock-box ml-auto shrink-0 rounded-full bg-canvas/75 p-3 sm:p-6">
        <PackageOpen aria-hidden="true" className="size-8 sm:size-16" strokeWidth={1.5} />
      </span>
    </section>
    {product && <form className="grid grid-cols-1 gap-4 rounded-panel border border-ink/10 bg-white p-5 shadow-panel sm:p-7"
      onSubmit={event => { event.preventDefault(); check.observe(true) }}>
      <h2 className="text-xl">{product.name}</h2>
      {!reading ? <Feedback request={balances} label={t("recorded stock")} /> : <>
        <Comparison recorded={reading.value} actual={valid ? count : ''} unit={product.unit} />
        <p className="text-sm">{t(reading.state === 'estimated' && 'Recorded stock is estimated. ')}
          {t(reading.state === 'unknown' ? 'Recorded stock is unknown. The server will check your count against recorded movements.'
            : 'Comparison preview · We’ll check the difference when you submit your count.')}</p>
        <label className="font-bold">{t('How many {unit} do you actually have?', { unit: product.unit })}
          <input inputMode="decimal" type="text" value={count} disabled={Boolean(intent)} placeholder={t("Enter your count")}
            aria-invalid={Boolean(count && !valid)} aria-describedby="stock-help"
            onChange={e => check.input({ count: e.target.value })}
            className="mt-2 block min-h-14 w-full rounded-2xl border border-ink/30 bg-canvas px-4 text-lg" />
        </label>
        <p id="stock-help" className={count && !valid ? 'text-action' : 'text-sm'}>{t("Enter zero or more, with up to 15 whole digits and 3 decimal places.")}</p>
        <Button type="submit" className="sm:justify-self-start" disabled={!valid}>{t(intent ? 'Retry same count' : 'Check my stock')}</Button>
      </>}
    </form>}
    {!product && !state.busy && <Button onClick={check.start}>{t("Retry product check")}</Button>}
  </>
}

export function Difference({ state }) {
  const t = useTranslation()
  const { review, product } = state
  const gap = review.discrepancy.value
  const status = progress(review)
  const confirmed = review.confirmation_status === 'confirmed'
  const done = confirmed ? magnitude(review.explained_discrepancy.value) : '0'
  const left = confirmed ? magnitude(review.unresolved_discrepancy.value) : magnitude(gap)
  const match = direction(gap) === 'matching'
  const complete = confirmed && status === 'complete' && !state.dirty && !state.recover && !state.stale &&
    state.items.length === review.draft_ids.length
  return <section className={`rounded-panel p-5 sm:p-6 ${complete ? 'bg-support' : 'bg-highlight'}`}>
    <h2 className="text-xl">{match ? t('Your stock matches') :
      formatDecimal(magnitude(gap)) + ' ' + product.unit + ' ' + t(direction(gap))}</h2>
    <p className="mt-1">{product.name} {t("· Recorded")} {formatDecimal(review.expected_stock.value)} {t("· Actual")} {formatDecimal(review.observation.quantity)} {product.unit}</p>
    {!match && <div role="status" className="mt-4">
      {status === 'inconsistent' || status === 'unknown' ? <strong>{t("Inconsistent difference. Refresh this check.")}</strong> : <>
        <p className="font-bold">{formatDecimal(done)} {t("of")} {formatDecimal(magnitude(gap))} {product.unit} {t("explained ·")} {formatDecimal(left)} {t("remaining")}</p>
        <Bar ratio={Number(done) / Number(magnitude(gap))} tone={complete ? 'bg-ink' : 'bg-action'} />
        {!confirmed && <p className="mt-2 text-sm">
          {t('Proposed for review: {quantity} {unit}. Only confirmed changes count.', {
            quantity: formatDecimal(magnitude(review.explained_discrepancy.value)), unit: product.unit,
          })}
        </p>}
      </>}
    </div>}
  </section>
}
