import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { FileDown } from 'lucide-react'
import Logo from '../../components/ui/Logo'
import { useTranslation } from '../../i18n/language'
import { categories, dateLabel, formatDecimal } from './format'
import './businessPrint.css'

export function BusinessRecord({ report }) {
  const t = useTranslation()
  const { confirmed_activity: totals, current, start_date, end_date, products } = report
  const date = value => dateLabel(value, report.timezone, t.locale)
  const period = start_date || end_date
    ? [start_date ? date(start_date) : t('Beginning'), t('to'), end_date ? date(end_date) : t('Latest')].join(' ')
    : t('All dates')

  function reading(item, unit) {
    if (item?.state === 'unknown' || item?.value == null) return t('Unknown')
    const number = formatDecimal(item.value, !unit)
    if (number === 'Unknown') return t(number)
    return [number, unit, item.state === 'estimated' && t('Estimated')].filter(Boolean).join(' ')
  }

  return <article className="business-record" lang={t.locale}>
    <header><Logo /><strong>{t('Business records')}</strong></header>
    <h1>{report.business_name}</h1>
    <section>
      <h2>{t('Confirmed activity')}</h2>
      <p>{period}</p>
      <dl>
        {Object.entries(categories).map(([key, label]) => (
          <div key={key}><dt>{t(label)}</dt><dd>{t(formatDecimal(totals[key], true))}</dd></div>
        ))}
        <div><dt>{t('Orders accepted')}</dt><dd>{totals.orders_accepted ?? t('Unknown')}</dd></div>
        {products.map(product => <div key={product.product_id}>
          <dt>{t('Made ·')} {product.name}</dt>
          <dd>{product.period_production == null ? t('Unknown') : formatDecimal(product.period_production) + ' ' + product.unit}</dd>
        </div>)}
      </dl>
    </section>
    <section>
      <h2>{t('Current balances')}</h2>
      <p>{t('When this record was prepared')}</p>
      <dl>
        <div><dt>{t('Cash in hand')}</dt><dd>{reading(current?.available_cash)}</dd></div>
        <div><dt>{t('Udhaar')}</dt><dd>{reading(current?.outstanding_receivables)}</dd></div>
        {products.map(product => <div key={product.product_id}>
          <dt>{t('Stock available')} · {product.name}</dt>
          <dd>{reading(product.current_recorded_inventory, product.unit)}</dd>
        </div>)}
      </dl>
    </section>
    <footer>
      <strong>{t(report.designation)}</strong>
      <p>{t('Based on entries confirmed by the business owner. Entries may be incomplete.')}</p>
      <p>{t('Generated')} {date(report.generated_at)} · {report.timezone}</p>
    </footer>
  </article>
}

export default function BusinessPrint({ report, dirty, disabled }) {
  const t = useTranslation()
  const sheet = useRef(null)
  const [status, setStatus] = useState('idle')
  const printing = status === 'loading'
  const ready = !dirty && !disabled

  useEffect(() => {
    if (!printing || !ready) return
    let cancelled = false
    async function save() {
      try {
        const record = sheet.current.firstElementChild
        const { captureRecord, downloadRecord } = await import('./recordPdf')
        if (cancelled) return
        await record.querySelector('img').decode()
        await document.fonts.ready
        if (cancelled) return
        const pdf = await captureRecord(record)
        if (cancelled || !record.isConnected) return
        downloadRecord(pdf, report)
        setStatus('success')
      } catch {
        if (!cancelled) setStatus('failed')
      }
    }
    save()
    return () => { cancelled = true }
  }, [printing, report, t.locale, ready])

  return <div className="my-4">
    <button type="button" disabled={!ready || printing} aria-describedby="print-help"
      className="inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-full border border-action px-4 py-2 font-bold text-action hover:bg-accent disabled:cursor-wait disabled:opacity-60"
      onClick={() => setStatus('loading')}>
      <FileDown size={18} aria-hidden="true" className="shrink-0" />
      {t(status === 'failed' ? 'Try again' : 'Save business record as PDF')}
    </button>
    <p id="print-help" role="status" className="mt-2 text-sm">
      {dirty && t('Apply your dates first.')}
      {printing && t('Preparing your PDF…')}
      {status === 'success' && t('PDF download started.')}
      {status === 'failed' && t('Couldn’t prepare your PDF. Please try again.')}
    </p>
    {printing && ready && createPortal(
      <div aria-hidden="true" ref={sheet} className="business-sheet"><BusinessRecord report={report} /></div>, document.body)}
  </div>
}
