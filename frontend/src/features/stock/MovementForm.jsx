import { useEffect, useSyncExternalStore } from 'react'
import Button from '../../components/ui/Button'
import { useTranslation } from '../../i18n/language'
import { formatDecimal } from '../business/format'
import QuantityInput from './QuantityInput'
import { zero } from '../reconcile/rules'
import { actions, validMovement } from './entry'

const panel = 'grid min-w-0 content-start gap-4 rounded-panel bg-white p-5 shadow-panel sm:p-6'

export default function Entry({ stock, report, reload, onboarding = false }) {
  const t = useTranslation()
  const state = useSyncExternalStore(stock.subscribe, stock.snapshot, stock.snapshot)
  const { kind, quantity, busy, intent, uncertain } = state
  useEffect(() => {
    if (!busy && !uncertain) return
    const warn = event => { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy, uncertain])
  const increase = ['opening_stock', 'stock_received', 'production'].includes(kind)
  return <section className={panel}>
    {(!onboarding || intent) && <h2 className="text-xl">{t(intent ? 'Review' : actions[kind])}</h2>}
    {state.saved && <p role="status" className="rounded-xl bg-support p-3">{t('Your business records have been updated.')}</p>}
    {state.error && <p role="alert" className="text-action">{t(state.error)}</p>}
    {intent ? <>
      <p>{t(actions[kind])} · {report.name}</p>
      <strong className="text-2xl">{increase ? '+' : '−'}{formatDecimal(quantity)} {report.unit}</strong>
      <p>{t('No cash movement')}</p>
      <Button disabled={busy || intent.product_id !== report.product_id} onClick={async () => {
        if (await stock.confirm(report.product_id)) reload()
      }}>{t(busy ? 'Confirming…' : uncertain ? 'Try again' : 'Confirm & record')}</Button>
      {!uncertain && <Button disabled={busy} variant="secondary" onClick={() => stock.edit(kind, quantity)}>{t('Edit')}</Button>}
    </> : <>
      {kind && <form className="grid gap-3" onSubmit={e => { e.preventDefault(); stock.review(report.product_id) }}>
        <QuantityInput product={report} value={quantity} onChange={value => stock.edit(kind, value)}
          label={onboarding ? t('How many products do you currently have ready to sell?')
            : t('Quantity ({unit})', { unit: report.unit })} />
        {quantity && !(onboarding && zero(quantity)) && !validMovement(kind, quantity) && <p>{t('Use a positive quantity with up to three decimal places.')}</p>}
        {!(onboarding && zero(quantity)) && <Button type="submit" disabled={!validMovement(kind, quantity)}>{t('Review')}</Button>}
      </form>}
    </>}
  </section>
}
