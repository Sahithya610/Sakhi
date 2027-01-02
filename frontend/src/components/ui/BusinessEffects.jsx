import { useTranslation } from '../../i18n/language'
import { settlement } from '../../features/understand/payments'
import { Banknote, Clock, PackageMinus, PackagePlus, HandCoins } from 'lucide-react'

function Tile({ icon: Icon, label, value, color }) {
  const t = useTranslation()
  return (
    <div className={`rounded-2xl p-3 ${color}`}>
      <div className="flex items-start gap-2 text-sm">
        <Icon size={18} className="shrink-0" aria-hidden="true" />
        {t(label)}
      </div>
      <p className="mt-1 font-heading text-lg font-bold">{value}</p>
    </div>
  )
}

export default function BusinessEffects({ fields, products, reveal }) {
  const t = useTranslation()
  const { amount, quantity, event_type: type } = fields
  const payment = settlement(fields)
  const increase = ['stock_received', 'opening_stock', 'production'].includes(type)
  const decrease = ['gift', 'damage', 'cash_sale', 'credit_sale'].includes(type)
  const unit = products.find(item => item.id === fields.product_id)?.unit

  return (
    <section data-reveal={reveal} className="border-t border-ink/10 pt-4">
      <h3>{t("If you confirm")}</h3>
      <div className="mt-3 grid gap-2 sm:grid-cols-[repeat(auto-fit,minmax(10rem,1fr))]">
        {(increase || decrease) && quantity != null && unit && (
          <Tile icon={increase ? PackagePlus : PackageMinus} color={increase ? 'bg-support' : 'bg-accent'}
            label={t(increase ? 'Stock increase' : 'Stock reduction')} value={quantity + ' ' + unit} />
        )}
        {amount != null && ['cash_sale', 'credit_repayment', 'expense'].includes(type) &&
          <Tile icon={Banknote} color={type === 'expense' ? 'bg-accent' : 'bg-support'}
            label={t(type === 'expense' ? 'Cash paid' : 'Cash received')} value={'₹' + amount} />}
        {payment?.partial && <Tile icon={Banknote} color="bg-support" label={t('Cash received')} value={'₹' + fields.received} />}
        {amount != null && type === 'credit_sale' &&
          <Tile icon={Clock} color="bg-highlight" label={t("Udhaar increase")} value={'₹' + (payment?.due ?? amount)} />}
        {amount != null && type === 'credit_repayment' &&
          <Tile icon={HandCoins} color="bg-highlight" label={t("Udhaar reduction")} value={'₹' + amount} />}
      </div>
    </section>
  )
}
