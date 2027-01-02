import { useState, useSyncExternalStore } from 'react'
import Button from '../../components/ui/Button'
import { useTranslation } from '../../i18n/language'
import Entry from '../stock/MovementForm'
import { createStockEntry } from '../stock/entry'
import { zero } from '../reconcile/rules'

export default function ReadyStock({ product, business, finish }) {
  const t = useTranslation()
  const [stock] = useState(() => {
    const entry = createStockEntry(business)
    entry.edit('opening_stock', '')
    return entry
  })
  const state = useSyncExternalStore(stock.subscribe, stock.snapshot, stock.snapshot)
  return <section className="grid gap-4 text-left">
    <h1 className="text-2xl">{t('Your business is ready!')}</h1>
    <p>{product.name} · {product.unit}</p>
    <Entry stock={stock} report={{ ...product, product_id: product.id }} reload={finish} onboarding />
    {!state.uncertain && <Button variant="secondary" disabled={state.busy} onClick={finish}>
      {t(zero(state.quantity) ? 'Continue' : 'Skip for now')}
    </Button>}
  </section>
}
