import { useCallback, useState, useSyncExternalStore } from 'react'
import { Package, RefreshCw, PackagePlus, Hammer, ShoppingBag, ClipboardCheck } from 'lucide-react'
import Button from '../components/ui/Button'
import { Feedback } from '../features/business/Snapshot'
import { dateLabel, formatDecimal } from '../features/business/format'
import { useRead } from '../features/business/useRead'
import { validCount } from '../features/reconcile/rules'
import { actions, movementNames, pageSize, readStock } from '../features/stock/entry'
import Entry from '../features/stock/MovementForm'
import QuantityInput from '../features/stock/QuantityInput'
import { useTranslation } from '../i18n/language'

const panel = 'grid min-w-0 content-start gap-4 rounded-panel bg-white p-5 shadow-panel sm:p-6'
const signed = value => (value.startsWith('-') || /^0(\.0+)?$/.test(value) ? '' : '+') + formatDecimal(value)

export function Checks({ report, check, navigate, locale, reload, countRequest, onReview }) {
  const t = useTranslation()
  const state = useSyncExternalStore(check.subscribe, check.snapshot, check.snapshot)
  const current = state.review?.confirmation_status === 'pending' && state.review.id
  const product = { id: report.product_id, name: report.name, unit: report.unit, is_active: true }
  const open = () => onReview ? onReview() : navigate('Stock', 'review')
  const [ordered, setOrdered] = useState(false)
  const [suggested, setSuggested] = useState(() =>
    !report.pending.length && countRequest?.productId === report.product_id && validCount(countRequest.quantity)
      ? countRequest.quantity : '')
  const count = (state.step === 4 ? '' : state.count) || suggested
  return <section className={panel}>
    <h2 className="text-xl">{t('Correct stock')}</h2>
    {state.error && <p role="alert" className="text-action">{t(state.error)}</p>}
    {report.pending.map(review => <div key={review.id} className="grid gap-2 rounded-2xl bg-highlight p-4">
      <h3>{t('Pending stock check')} · {dateLabel(review.observation.observed_at, report.timezone, locale)}</h3>
      <p>{t('Recorded')} {formatDecimal(review.expected_stock.value)} · {t('Actual')} {formatDecimal(review.observation.quantity)} {report.unit}</p>
      <strong>{t('Difference')} {signed(review.discrepancy.value)} {report.unit}</strong>
      <p>{t('Unresolved')} {signed(review.unresolved_discrepancy.value)} {report.unit}</p>
      <Button disabled={Boolean(state.busy || state.intent || (current && current !== review.id) || (!current && count))}
        onClick={async () => {
          if (!current) await check.resume(review, product)
          else await check.refresh()
          open()
        }}>{t('Review corrections')}</Button>
    </div>)}
    {(current && !report.pending.some(item => item.id === current) || report.pending.length > 0 && (state.intent || (!current && count))) &&
      <Button onClick={open}>{t('Correct stock')}</Button>}
    {!current && !report.pending.length && <form className="grid gap-3" onSubmit={async e => {
      e.preventDefault()
      check.another()
      check.input({ product, count })
      setSuggested('')
      await check.observe(true, report.needs_order_check && ordered ? report.total : undefined)
      if (check.snapshot().review) open()
      else if (!check.snapshot().intent) reload()
    }}>
      <QuantityInput label={t('How many {unit} do you actually have?', { unit: report.unit })}
        product={product} value={count} disabled={Boolean(state.intent || state.busy)}
        onChange={value => { setSuggested(''); check.another(); check.input({ count: value }) }} />
      {report.needs_order_check && !state.intent && <label className="flex min-h-12 items-center gap-3">
        <input type="checkbox" className="size-6 shrink-0" checked={ordered} onChange={e => setOrdered(e.target.checked)} />
        {t('I counted after all the activities recorded for today.')}
      </label>}
      <p className="text-sm">{t('Nothing will change until you confirm these corrections.')}</p>
      {count && !validCount(count) && <p>{t('Enter zero or more, with up to 15 whole digits and 3 decimal places.')}</p>}
      <Button type="submit" disabled={!validCount(count) || Boolean(state.busy) || (report.needs_order_check && !ordered && !state.intent)}>{t(state.intent ? 'Retry same count' : 'Check my stock')}</Button>
    </form>}
  </section>
}

export function StockOverview({ report, locale }) {
  const t = useTranslation()
  const { unit, timezone, latest_count: latest } = report
  const metrics = [
    ['Recorded stock', report.recorded.value, 'bg-support'],
    ['Produced today', report.produced, 'bg-highlight'],
    ['Sold today', report.sold, 'bg-accent'],
    ['Latest physical count', latest?.quantity, 'bg-white'],
  ]
  return <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4">
    {metrics.map(([label, value, tone], index) => <div key={label} className={'balance-card rounded-panel p-4 ' + tone}>
      <dt>{t(label)}</dt>
      <dd className="mt-1 text-xl font-bold">{value == null ? '—' : formatDecimal(value) + ' ' + unit}</dd>
      {index === 3 && latest && <dd className="text-sm">{dateLabel(latest.observed_at, timezone, locale)}</dd>}
    </div>)}
  </dl>
}

export function History({ report, locale, page }) {
  const t = useTranslation()
  const { offset, total, history, unit, timezone } = report
  return <section className={panel}>
    <h2 className="text-xl">{t('Stock movements')}</h2>
    {!history.length && <p>{t('No stock movements yet.')}</p>}
    <ol className="divide-y divide-ink/10">
      {history.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
        <div>
          <strong>{row.reverses_id && t('Earlier entry reversed') + ' · '}
            {t(row.partial ? 'Partially paid' : movementNames[row.kind])}</strong>
          {row.reconciliation_id && <span> · {t('Stock correction')}</span>}
          {row.reversed && <span> · {t('Reversed')}</span>}
          <p className="text-sm">{dateLabel(row.occurred_at, timezone, locale)}</p>
        </div>
        <span className={'rounded-xl px-3 py-2 font-bold ' + (row.change.startsWith('-') ? 'bg-accent' : 'bg-support')}>
          {signed(row.change)} {unit}
        </span>
      </li>)}
    </ol>
    {(offset > 0 || total > pageSize) && <div className="flex flex-wrap justify-between gap-2">
      <Button variant="secondary" disabled={!offset} onClick={() => page(Math.max(0, offset - pageSize))}>{t('Newer')}</Button>
      <Button variant="secondary" disabled={offset + history.length >= total} onClick={() => page(offset + pageSize)}>{t('Older')}</Button>
    </div>}
  </section>
}

export function StockActions({ select }) {
  const t = useTranslation()
  return <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {[
      ['add', 'Add stock', PackagePlus, 'bg-support'],
      ['production', 'Made products', Hammer, 'bg-highlight'],
      ['sale', 'Record sale', ShoppingBag, 'bg-accent'],
      ['count', 'Correct stock', ClipboardCheck, 'bg-white'],
    ].map(([id, label, Icon, tone]) => <button key={id} type="button" onClick={() => select(id)}
      className={'flex min-h-28 cursor-pointer flex-col items-start justify-center gap-3 rounded-panel border border-ink/10 p-5 text-left text-lg font-bold hover:shadow-panel ' + tone}>
      <Icon aria-hidden="true" size={26} />{t(label)}
    </button>)}
  </div>
}

export default function Stock({ countRequest, business, stock, check, navigate, locale }) {
  const t = useTranslation()
  const entry = useSyncExternalStore(stock.subscribe, stock.snapshot, stock.snapshot)
  const reconciliation = useSyncExternalStore(check.subscribe, check.snapshot, check.snapshot)
  const [action, setAction] = useState((countRequest && !entry.kind) || reconciliation.intent ? 'count' : '')
  const [offset, page] = useState(0)
  const load = useCallback(signal => readStock(business, offset, signal), [business, offset])
  const request = useRead(load)
  const report = request.data
  const reload = () => offset ? page(0) : request.retry()
  if (request.loading || request.failed || !report) return <Feedback request={request} label={t('recorded stock')} />
  function select(id) {
    if (!id && action === 'count' && !reconciliation.review && !reconciliation.intent) check.input({ count: '', error: '' })
    if (id === 'sale') return navigate('Understand', 'sale')
    if (id === 'add' && report.total > 0) id = 'stock_received'
    stock.edit(actions[id] ? id : '', '')
    setAction(id)
  }
  const counting = action === 'count' || Boolean(reconciliation.intent)
  return <div className="grid min-w-0 grid-cols-1 gap-5 [overflow-wrap:anywhere]">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="flex items-center gap-3 text-3xl"><Package aria-hidden="true" />{t('Stock')}</h1>
        <p className="mt-1 text-xl font-semibold">{report.name} · {dateLabel(report.today, report.timezone, locale)}</p>
      </div>
      <Button variant="secondary" disabled={Boolean(entry.busy || reconciliation.busy)} onClick={() => { business.invalidate(); reload() }}>
        <RefreshCw size={18} aria-hidden="true" />{t('Refresh')}
      </Button>
    </header>
    <StockOverview report={report} locale={locale} />
    {!report.total && <p>{t('No stock recorded yet. Add what you already have when you’re ready.')}</p>}
    {entry.saved && <p role="status" className="rounded-xl bg-support p-3">{t('Your business records have been updated.')}</p>}
    <fieldset className="grid min-w-0 gap-4" disabled={Boolean(entry.busy || reconciliation.busy)}>
      {!entry.intent && !entry.kind && !action && <>
        <StockActions select={select} />
        <div className="flex flex-wrap gap-3">
          {['gift', 'damage'].map(kind => <Button key={kind} variant="secondary" onClick={() => select(kind)}>
            {t(actions[kind])}
          </Button>)}
        </div>
      </>}
      {action === 'add' && !entry.kind && <section className={panel}>
        <h2 className="text-xl">{t('Add stock')}</h2>
        {['opening_stock', 'stock_received'].map(kind => <Button key={kind} variant="secondary"
          onClick={() => select(kind)}>{t(actions[kind])}</Button>)}
      </section>}
      {entry.kind === 'stock_received' && <p>{t('Enter only the extra products, not your total stock.')}</p>}
      {entry.kind && <Entry key={entry.kind} stock={stock} report={report} reload={() => { setAction(''); reload() }} />}
      {(counting || (!entry.kind && report.pending.length > 0)) &&
        <Checks countRequest={countRequest} report={report} check={check} navigate={navigate} locale={locale} reload={reload} />}
      {(entry.kind || action) && !entry.uncertain && !reconciliation.intent &&
        <Button variant="secondary" onClick={() => select('')}>{t('Cancel')}</Button>}
    </fieldset>
    <History report={report} locale={locale} page={page} />
  </div>
}
