import { useTranslation } from '../i18n/language'
import { useRef, useState } from 'react'
import { ArrowLeft, RefreshCw } from 'lucide-react'
import Diary from '../features/business/Diary'
import { Feedback, Snapshot } from '../features/business/Snapshot'
import { useRead } from '../features/business/useRead'

export default function MyBusiness({ business }) {
  const t = useTranslation()
  const [version, refresh] = useState(0)
  const [all, setAll] = useState(false)
  const heading = useRef(null)
  const setup = useRead(business.setup, version)
  const product = setup.data?.product
  const balances = useRead(product && business.summary, version)
  const busy = setup.loading || balances.loading

  function toggle() {
    setAll(value => !value)
    heading.current.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }

  return (
    <div className="grid min-w-0 grid-cols-1 gap-5 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <h1 ref={heading} tabIndex={-1} className="text-2xl tracking-tight outline-none sm:text-3xl">{t("My Business")}</h1>
        <button disabled={busy} onClick={() => {
          business.clear()
          refresh(n => n + 1)
        }} className="flex min-h-12 cursor-pointer items-center gap-2 rounded-full px-3 font-bold text-action hover:bg-accent disabled:cursor-wait motion-safe:transition motion-safe:enabled:active:scale-95">
          <RefreshCw aria-hidden="true" size={18} className={busy ? 'motion-safe:animate-spin' : ''} />
          <span role="status">{t(busy ? 'Refreshing…' : 'Refresh')}</span>
        </button>
      </div>
      {!setup.data ? <Feedback request={setup} label={t("business details")} /> : !product ?
        <p role="alert">{t("Return Home and open My Business again to finish setup.")}</p> : <>
        {all ? <div>
          <button onClick={toggle} className="flex min-h-12 cursor-pointer items-center gap-2 font-bold text-action hover:underline">
            <ArrowLeft aria-hidden="true" size={18} />{t("Back to overview")}
          </button>
          <h2 className="text-xl">{setup.data.business.name}</h2>
        </div> : <>
          <section className="rounded-panel bg-accent p-6 sm:px-8 sm:py-7">
            <p className="text-xs font-bold tracking-widest text-action">{t("YOUR LITTLE BUSINESS, GROWING EVERY DAY")}</p>
            <h2 className="mt-2 text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">{setup.data.business.name}</h2>
            <p className="mt-2">{t("Here’s how your business is doing.")}</p>
          </section>
          <Snapshot product={product} request={balances} />
        </>}
        <Diary key={String(all)} id={setup.data.business.id} readRecords={business.readRecords}
          version={version} all={all} toggle={toggle} />
      </>}
    </div>
  )
}
