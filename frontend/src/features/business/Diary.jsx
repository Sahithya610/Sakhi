import { useTranslation } from '../../i18n/language'
import { useCallback, useState } from 'react'
import {
  ArrowDownLeft, ArrowRight, ArrowUpRight, BookOpen, ClipboardCheck, Gift,
  HandCoins, Package, PackageMinus, PackagePlus, Undo2, Wallet,
} from 'lucide-react'
import { dateLabel, describe, formatDecimal, periodFigures } from './format'
import { Feedback } from './Snapshot'
import { useRead } from './useRead'
import BusinessPrint from './BusinessPrint'

const icons = {
  stock_received: PackagePlus, stock_adjustment: Package, opening_stock: Package, production: PackagePlus, cash_sale: ArrowDownLeft,
  credit_sale: HandCoins, expense: ArrowUpRight, credit_repayment: Wallet,
  gift: Gift, damage: PackageMinus, advance: ArrowDownLeft,
  order_acceptance: ClipboardCheck, reversal: Undo2,
}
const action = 'min-h-12 cursor-pointer rounded-full px-3 font-bold text-action hover:bg-accent disabled:cursor-default disabled:opacity-50 motion-safe:transition motion-safe:enabled:active:scale-95'

function Entry({ event, report }) {
  const t = useTranslation()
  const { title, lines, product } = describe(event, report.products, t)
  const Icon = icons[event.event_type]
  const receipt = report.immediate_receipts?.find(item => item.related_event_id === event.id)
  const outgoing = ['expense', 'damage', 'gift'].includes(event.event_type)
  const tone = outgoing ? 'bg-accent' : ['credit_sale', 'order_acceptance', 'reversal'].includes(event.event_type)
    ? 'bg-highlight' : 'bg-support'
  return (
    <li className="diary-entry grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1 rounded-xl py-4 hover:bg-canvas motion-safe:transition-colors sm:grid-cols-[auto_minmax(0,1fr)_minmax(0,40%)]">
      <Icon aria-hidden="true" className={`size-10 rounded-full p-2.5 ${tone}`} />
      <div>
        <p className="font-bold">{t(title)}{product && ' · ' + product}</p>
        <time className="text-sm text-ink/80" dateTime={event.occurred_at}>{dateLabel(event.occurred_at, report.timezone, t.locale)}</time>
        {receipt && <details className="mt-2 text-sm">
          <summary className="cursor-pointer font-bold text-action">{t('Linked entries')}</summary>
          <p>{t('Sale entry')} · {event.id}</p>
          <p>{t('Received at sale')} · {receipt.id}</p>
        </details>}
      </div>
      <div className="col-start-2 text-sm font-bold tabular-nums sm:col-start-3 sm:text-right sm:text-base">
        {lines.map((line, index) => <p key={line} className={index ? 'font-normal' : outgoing ? 'text-action' : ''}>{t(line)}</p>)}
      </div>
    </li>
  )
}

function Totals({ report }) {
  const t = useTranslation()
  const { confirmed_activity: totals, start_date: start, end_date: end } = report
  const current = report.current?.outstanding_receivables
  return (
    <section className="my-5 rounded-2xl bg-support/50 p-4 sm:p-6">
      <h3 className="font-bold">{t("Period totals ·")} {start || end ? (start || t('Beginning')) + ' ' + t('to') + ' ' + (end || t('Latest')) : t('All dates')}</h3>
      <dl className="mt-3 grid gap-4 sm:grid-cols-3">
        {periodFigures(report).map(([label, value]) => (
          <div key={label}><dt className="text-sm">{t(label)}</dt><dd className="font-bold">{t(formatDecimal(value, true))}</dd></div>
        ))}
        <div><dt className="text-sm">{t("Orders accepted")}</dt><dd className="font-bold">{totals.orders_accepted}</dd></div>
        {report.products.map(item => (
          <div key={item.product_id}><dt className="text-sm">{t("Made ·")} {item.name}</dt>
            <dd className="font-bold">{t(formatDecimal(item.period_production))} {item.unit}</dd></div>
        ))}
      </dl>
      {current && <p className="mt-4 border-t border-ink/10 pt-3">{t('Current Udhaar across all sales')} · <strong>{t(formatDecimal(current.value, true))}</strong></p>}
    </section>
  )
}

export function Entries({ report, all, changePage }) {
  const t = useTranslation()
  const { offset, events, total_events: total } = report
  const end = offset + events.length
  return (
    <>
      {all && <Totals report={report} />}
      {total ? <ul className="divide-y divide-ink/10">
        {events.map(event => <Entry key={event.id} event={event} report={report} />)}
      </ul> : <p className="py-6">{t(report.start_date || report.end_date ? 'No entries in this period.'
        : 'Your diary is ready. Activities will appear here once you confirm them.')}</p>}
      {!total && !report.start_date && !report.end_date && (
        <p className="pb-4 text-sm">{t('Registering a product starts its stock at zero. If you already have stock, record and confirm your opening quantity in Understand before your first sale.')}</p>
      )}
      {all && (offset > 0 || end < total) &&
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink/10 py-2">
          <button className={action} disabled={end >= total} onClick={() => changePage(Math.min(total, end + 10))}>{t("Newer")}</button>
          <span role="status">{total - end + 1}–{total - offset} {t("of")} {total}</span>
          <button className={action} disabled={!offset} onClick={() => changePage(offset)}>{t("Older")}</button>
        </div>}
      <footer className="mt-3 border-t border-ink/10 pt-4 text-sm text-ink/80">
        <p className="font-semibold">{t(report.designation)}</p>
        <p>{t("Based on entries confirmed by the business owner. Entries may be incomplete.")}</p>
        <p className="mt-1">{t("Generated")} {dateLabel(report.generated_at, report.timezone, t.locale)} · {report.timezone}</p>
      </footer>
    </>
  )
}

export default function Diary({ id, version, all, toggle, readRecords }) {
  const t = useTranslation()
  const [query, setQuery] = useState({})
  const [invalid, setInvalid] = useState(false)
  const [dirty, setDirty] = useState(false)
  const load = useCallback(signal => readRecords(id, { ...query, size: all ? 10 : 5 }, signal), [id, query, all, readRecords])
  const records = useRead(load, version)
  const report = records.data
  function filter(event) {
    event.preventDefault()
    const { start, end } = Object.fromEntries(new FormData(event.currentTarget))
    const reversed = Boolean(start && end && start > end)
    setInvalid(reversed)
    setDirty(reversed)
    if (!reversed) setQuery({ start, end })
  }

  return (
    <section className="rounded-panel border border-ink/10 bg-white p-4 shadow-panel sm:p-7">
      <h2 className="flex items-center gap-3 text-xl tracking-tight sm:text-2xl">
        <BookOpen aria-hidden="true" className="shrink-0 text-action" />{t(all ? 'Business records' : 'Your business diary')}
      </h2>
      {all && <form onSubmit={filter} onChange={() => setDirty(true)} className="my-4 flex flex-wrap items-end gap-3">
        {['start', 'end'].map(name => <label key={name} className="min-w-0 flex-[1_1_10rem] text-sm font-bold">
          {t(name === 'start' ? 'From' : 'To')}
          <input className="mt-1 block min-h-12 w-full min-w-0 rounded-xl border border-ink/30 px-2 font-normal" type="date" name={name} />
        </label>)}
        <button className="min-h-12 cursor-pointer rounded-full bg-action px-6 font-bold text-white hover:bg-ink">{t("Apply dates")}</button>
        <button type="reset" className={action} onClick={() => { setInvalid(false); setDirty(false); setQuery({}) }}>{t("All dates")}</button>
        {invalid && <p role="alert" className="w-full text-action">{t("Choose an end date on or after the start date.")}</p>}
      </form>}
      {all && report && <BusinessPrint key={[report.generated_at, t.locale, dirty, records.loading].join(':')} report={report} dirty={dirty}
        disabled={records.loading || records.failed || invalid} />}
      {report && records.loading && <p role="status" className="mt-3 text-sm">{t("Refreshing diary…")}</p>}
      {report ? <Entries report={report} all={all} changePage={before => {
        setQuery({ ...query, before, total: report.total_events })
      }} /> : <Feedback request={records} label={t("diary entries")} />}
      {!all && <button onClick={toggle} className={`mt-3 flex items-center gap-2 ${action}`}>
        {t("View all business records")} <ArrowRight size={18} aria-hidden="true" />
      </button>}
    </section>
  )
}
