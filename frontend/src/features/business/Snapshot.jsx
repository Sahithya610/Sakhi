import { useTranslation } from '../../i18n/language'
import { ArrowUpRight, HandCoins, Package, Wallet } from 'lucide-react'
import { formatDecimal } from './format'
import { useRead } from './useRead'

export function Feedback({ request, label }) {
  const t = useTranslation()
  if (request.failed) return (
    <div role="alert" className="rounded-2xl bg-accent px-5 py-2">
      {t("We couldn’t load")} {t(label)}{t(". Check your connection.")}{' '}
      <button onClick={request.retry} className="min-h-12 cursor-pointer font-bold text-action underline">{t("Try again")}</button>
    </div>
  )
  if (request.loading) return (
    <div role="status" className="loading-panel rounded-panel bg-ink/5 p-6">{t("Loading")} {t(label)}…</div>
  )
}

function Metric({ icon: Icon, title, reading, color, unit, children }) {
  const t = useTranslation()
  const unknown = reading?.state === 'unknown' || reading?.value == null
  return (
    <article className={`balance-card rounded-panel p-4 xl:p-6 ${color}`}>
      <h3 className={`flex flex-wrap items-center gap-2 font-bold ${Icon !== Wallet ? 'min-[380px]:max-md:flex-col min-[380px]:max-md:items-start' : ''}`}>
        <Icon className="size-9 shrink-0 rounded-full bg-white/60 p-2" aria-hidden="true" />{t(title)}
      </h3>
      <p className="mt-4 font-heading text-2xl font-extrabold tracking-tight tabular-nums xl:text-3xl">
        {t(unknown ? 'Unknown' : formatDecimal(reading.value, !unit))}
        {!unknown && unit && <span className="text-base tracking-normal"> {unit}</span>}
      </p>
      <p className="mt-1 text-sm">{children}</p>
      {unknown ? <p className="mt-2 text-sm font-semibold">{t("More information needed.")}</p>
        : reading.state === 'estimated' && <p className="mt-2 text-sm font-semibold">{t("Estimated · Still to be confirmed")}</p>}
    </article>
  )
}

export function Snapshot({ product, request }) {
  const t = useTranslation()
  const summary = request.data
  if (!summary || !product || summary.product_id !== product.id) {
    // Reserve the three metric rows (two on larger phones, one on desktop)
    // so the diary doesn't jump down when the summary arrives.
    const feedback = <Feedback request={request} label="balances" />
    return request.loading ? (
      <div className="min-h-[30rem] min-[380px]:min-h-[25rem] md:min-h-[11rem]">
        {feedback}
      </div>
    ) : feedback
  }
  const cash = summary.available_cash
  const negative = cash?.state !== 'unknown' && /^-.*[1-9]/.test(cash?.value)
  return (
    <section aria-label={t("Current balances")} className="grid gap-3 [overflow-wrap:anywhere] min-[380px]:grid-cols-2 md:grid-cols-3 xl:gap-5">
      <Metric icon={Wallet} title={t("Cash in hand")} reading={summary.available_cash}
        color="bg-support min-[380px]:col-span-2 md:col-span-1">
        {negative ? t('Recorded spending exceeds available cash. Check your opening cash and recent entries.')
          : t('Money available for your business.')}
      </Metric>
      <Metric icon={Package} title={t("Stock available")} reading={summary.recorded_inventory}
        unit={product.unit} color="bg-accent">{product.name}</Metric>
      <Metric icon={HandCoins} title={t("Udhaar")} reading={summary.outstanding_receivables}
        color="bg-highlight">{t("Money owed to you.")}</Metric>
    </section>
  )
}

export function HomeOverview({ business, navigate }) {
  const t = useTranslation()
  const setup = useRead(business?.setup)
  const product = setup.data?.product
  const balances = useRead(product && business.summary)
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3">
        <h2 className="text-2xl tracking-tight">{t("Business overview")}</h2>
        <button onClick={() => navigate('My Business')} className="flex min-h-12 cursor-pointer items-center gap-1 font-bold text-action hover:underline">
          {t("My Business")} <ArrowUpRight size={18} aria-hidden="true" />
        </button>
      </div>
      {product ? <Snapshot product={product} request={balances} />
        : setup.loading || setup.failed ? <Feedback request={setup} label={t("business details")} />
        : <p className="rounded-panel border border-ink/15 bg-white/60 p-6">
          {t("Open My Business to get started and see your cash, stock and Udhaar here.")}
        </p>}
    </section>
  )
}
