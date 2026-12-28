import { useEffect, useState, useSyncExternalStore } from 'react'
import AppLayout from '../components/layout/AppLayout'
import Decide from '../pages/Decide'
import { createAdvisor } from '../features/decide/advisor'
import { orderDemo, sampleCost, sampleTerms } from './orderDemo'

function Example({ reset, unknown }) {
  const [locale, setLocale] = useState('en-IN')
  const [notice, setNotice] = useState('')
  const [{ business, advisor }] = useState(() => {
    const demo = orderDemo({ delay: 400, unknown })
    return { business: demo.business, advisor: createAdvisor(demo.business, demo.api) }
  })
  const { busy, page, result } = useSyncExternalStore(advisor.subscribe, advisor.snapshot)
  useEffect(() => advisor.clear, [advisor])
  return <AppLayout page="Decide" locale={locale} onLocaleChange={setLocale}
    navigate={() => setNotice('This preview is limited to Decide. Use the controls below to explore the example.')}>
    <aside className="mx-auto mb-4 flex max-w-4xl flex-wrap items-center justify-between gap-x-4 rounded-2xl bg-highlight px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-56">
        <strong>Development preview · Lakshmi Pickles</strong>
        <p>Illustrative starting figures · 12 jars · {unknown ? 'Unknown cash' : '₹1,490 cash'} · ₹300 Udhaar</p>
        <p>{page === 'accepted' || page === 'advance' ? 'Try a simulated receipt of ₹200.' :
          !result && 'The example fills in costs and order details for your review.'}</p>
        <span role="status">{notice}</span>
      </div>
      <div className="flex flex-wrap items-center gap-x-3">
        {page === 'welcome' && !result && <>
          <button disabled={Boolean(busy)} className="min-h-12 cursor-pointer font-bold text-action underline"
            onClick={() => advisor.input({ page: 'cost', cost: { ...sampleCost }, order: sampleTerms(), returnTo: 'order', proposal: null })}>
            Try 40-jar example
          </button>
          <button className="min-h-12 cursor-pointer font-bold text-action" onClick={() => reset(!unknown)}>
            {unknown ? 'Use known cash' : 'Try unknown cash'}
          </button>
        </>}
        <button className="min-h-12 cursor-pointer font-bold text-action" onClick={() => reset(false)}>Reset preview</button>
      </div>
    </aside>
    <Decide business={business} advisor={advisor} locale={locale} demo />
  </AppLayout>
}

export default function DecidePreview() {
  const [scenario, setScenario] = useState({ version: 0, unknown: false })
  return <Example key={scenario.version} unknown={scenario.unknown}
    reset={unknown => setScenario({ version: scenario.version + 1, unknown })} />
}
