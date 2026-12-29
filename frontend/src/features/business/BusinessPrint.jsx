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
  const [printing, setPrinting] = useState(false)
  const [failed, setFailed] = useState(false)
  const ready = !dirty && !disabled

  useEffect(() => {
    if (!printing || !ready) return
    let cancelled = false
    function finish() { setPrinting(false) }
    async function print() {
      try {
        const page = sheet.current
        if (!page) return
        // Measure the mounted report with its final fonts, including Indic scripts.
        await page.querySelector('img').decode()
        await document.fonts.ready
        if (cancelled || !page.isConnected) return
        const record = page.firstElementChild
        record.style.zoom = Math.min(1, page.clientHeight / record.scrollHeight)
        window.print()
      } catch {
        if (!cancelled) {
          setFailed(true)
          finish()
        }
      }
    }
    window.addEventListener('afterprint', finish)
    print()
    return () => {
      cancelled = true
      window.removeEventListener('afterprint', finish)
    }
  }, [printing, report, t.locale, ready])

  return <div className="my-4">
    <button type="button" disabled={!ready || printing} aria-describedby="print-help"
      className="inline-flex min-h-12 cursor-pointer items-center gap-2 rounded-full border border-action px-4 py-2 font-bold text-action hover:bg-accent disabled:cursor-wait disabled:opacity-60"
      onClick={() => { setFailed(false); setPrinting(true) }}>
      <FileDown size={18} aria-hidden="true" className="shrink-0" />
      {t('Save business record as PDF')}
    </button>
    <p id="print-help" role="status" className="mt-2 text-sm">
      {t(dirty ? 'Apply your dates first.' : 'Choose “Save as PDF”, select A4, then choose Save.')}
    </p>
    {failed && <p role="alert">{t('Couldn’t open printing. Please try again.')}</p>}
    {printing && ready && createPortal(
      <div ref={sheet} className="business-sheet"><BusinessRecord report={report} /></div>, document.body)}
  </div>
}
